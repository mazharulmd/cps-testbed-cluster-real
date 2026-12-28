"""Load of this machine and state of the testbed's services, from /proc and systemd (Linux)."""
import os
import shutil
import subprocess
import time

SERVICES = {"cps-api": "Experiment API", "cps-nodered": "Dashboard (Node-RED)"}
_last = {"t": 0.0, "busy": 0, "total": 0, "pct": None}


def _cpu():
    """CPU use in % since the previous call (at least half a second ago)."""
    with open("/proc/stat") as fh:
        v = [int(x) for x in fh.readline().split()[1:9]]
    total, busy, now = sum(v), sum(v) - v[3] - v[4], time.time()
    if now - _last["t"] >= 0.5:
        if _last["t"] and total > _last["total"]:
            _last["pct"] = round(100 * (busy - _last["busy"]) / (total - _last["total"]), 1)
        _last.update(t=now, busy=busy, total=total)
    return _last["pct"]


def _memory():
    with open("/proc/meminfo") as fh:
        m = {l.split(":")[0]: int(l.split()[1]) * 1024 for l in fh}
    return {"total": m["MemTotal"], "used": m["MemTotal"] - m["MemAvailable"]}


def _services():
    try:
        r = subprocess.run(["systemctl", "is-active", *SERVICES], capture_output=True, text=True, timeout=3)
        states = r.stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        states = []
    if len(states) != len(SERVICES):
        states = ["unknown"] * len(SERVICES)
    return [{"id": k, "name": n, "state": s} for (k, n), s in zip(SERVICES.items(), states)]


def access():
    """Who can reach the testbed. Not the address itself, and no login names."""
    listen = os.environ.get("CPS_LISTEN", "")
    return {"password": bool(os.environ.get("CPS_WEB_PASSWORD")), "editor_password": bool(os.environ.get("NODERED_ADMIN_HASH")),
            "local_only": None if not listen else listen == "localhost" or listen.startswith("127.") or listen == "::1"}


def access_warning(a=None):
    a = a or access()
    if a["password"] and a["editor_password"]:
        return None
    what = "No password is set" if not a["password"] and not a["editor_password"] else \
        "The experiment API has no password" if not a["password"] else "The dashboard and its editor have no password"
    who = {True: "every user of this server", False: "everyone on the network", None: "everyone who reaches the ports"}[a["local_only"]]
    return f"{what}: {who} can start and delete experiments. Set one with: sudo cps-passwd"


def health(results_dir):
    disk = shutil.disk_usage(results_dir)
    return {"cpu_pct": _cpu(), "cores": os.cpu_count(), "load": round(os.getloadavg()[0], 2), "memory": _memory(),
            "disk": {"total": disk.total, "used": disk.used, "free": disk.free}, "services": _services(), "access": dict(access(), warning=access_warning()), "t": round(time.time())}


def folder_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total
