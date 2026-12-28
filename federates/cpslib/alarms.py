"""Operator alarms, from what the control center itself knows (never from the true grid state).

Severity follows the usual SCADA order: critical, high, medium, low. An alarm is a period: it is
raised when its condition appears and clears after the condition has been gone for HOLD seconds, so
a single quiet frame does not split it."""
import json, os, re

from .detectors import MEANING, from_row

HOLD = 0.35
SEVERITY = ("critical", "high", "medium", "low")
CRITICAL_MARGIN = 0.03          # pu beyond the limit


def from_sets(sets, vmin, vmax):
    """sets: [{t, alarm, removed, obs, complete, max_v, max_bus, min_v, min_bus}] in time order.
    Missing keys are skipped, so older runs give the alarms their data allows."""
    active, done = {}, []

    def see(key, t, severity, text, value=None):
        a = active.get(key)
        if a is None:
            a = active[key] = {"id": f"{key}@{t:.3f}", "kind": key.split(":")[0], "severity": severity, "text": text,
                               "t": round(t, 3), "last": t, "value": value}
        a["last"] = t
        if SEVERITY.index(severity) < SEVERITY.index(a["severity"]):
            a.update(severity=severity, text=text)
        if value is not None and abs(value - 1) > abs((a["value"] if a["value"] is not None else 1) - 1):
            a["value"] = value

    for s in sets:
        t = float(s["t"])
        for key in [k for k, a in active.items() if t - a["last"] > HOLD]:
            a = active.pop(key)
            done.append(dict(a, end=round(a["last"], 3)))
        if s.get("obs_final", s.get("obs", 1)):
            for v, bus, side in ((s.get("max_v"), s.get("max_bus"), 1), (s.get("min_v"), s.get("min_bus"), -1)):
                if v is None:
                    continue
                over = v - vmax if side > 0 else vmin - v
                if over > 0:
                    see(f"{'over' if side > 0 else 'under'}voltage:{bus}", t, "critical" if over > CRITICAL_MARGIN else "high",
                        f"{'High' if side > 0 else 'Low'} voltage at bus {bus}", round(v, 4))
        else:
            see("unobservable", t, "high", "Grid not fully observable: estimates incomplete, control on hold")
        if s.get("alarm"):
            pmus = ", ".join(map(str, s.get("removed") or []))
            see("bad_data", t, "high", "Bad data in the PMU measurements" + (f"; PMU {pmus} removed" if pmus else ""))
        for check, (score, bus) in (s.get("checks") or {}).items():
            if score > 1:
                see(check, t, "high", MEANING[check] + (f" (first at bus {bus})" if bus else ""))
        if s.get("complete", 1) < 1:
            see("missing", t, "medium" if s["complete"] < 0.8 else "low", "PMU frames missing or late")
    done += [dict(a, end=None) for a in active.values()]
    for a in done:
        a.pop("last")
    return sorted(done, key=lambda a: (a["t"], SEVERITY.index(a["severity"])))


def sets_from_log(rows, checks=()):
    """Rows of cc_log.csv and cc_checks.csv -> the sets that from_sets needs."""
    found = {r["t"]: from_row(r) for r in checks}
    return [{"checks": found.get(r["t"]), "t": float(r["t"]), "alarm": int(r["first_alarm"]), "removed": r["removed_pmus"].split(),
             "obs": int(r["observable"]), "complete": int(r["pmus_received"]) / max(int(r["pmus_expected"]), 1),
             "max_v": float(r["max_v_est"]), "max_bus": int(r["max_v_bus"]),
             "min_v": float(r["min_v_est"]), "min_bus": int(r["min_v_bus"])} for r in rows]


def unacknowledged_commands(rows):
    return [{"id": f"command:{r['id']}@{float(r['t']):.3f}", "kind": "command", "severity": "medium", "value": None,
             "text": f"No acknowledgement from generator {r['gen_bus']} for command {r['id']}",
             "t": round(float(r["t"]), 3), "end": round(float(r["t"]), 3)} for r in rows if r["event"] == "unacknowledged"]


# ---- acknowledgement by the operator, kept in the run folder
def _path(run_dir):
    return os.path.join(run_dir, "alarm_acks.json")


def acks(run_dir):
    try:
        with open(_path(run_dir)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def acknowledge(run_dir, ids, now):
    known = acks(run_dir)
    for i in ids:
        if re.match(r"^[a-z_]+(:[A-Za-z0-9:_-]+)?@[0-9.]+$", i):
            known.setdefault(i, now)
    with open(_path(run_dir) + ".tmp", "w") as fh:
        json.dump(known, fh)
    os.replace(_path(run_dir) + ".tmp", _path(run_dir))
    return known
