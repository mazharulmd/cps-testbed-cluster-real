#!/usr/bin/env python3
"""CPS testbed web application: configure, queue and inspect co-simulation experiments.

Runs one experiment at a time (federates share one HELICS broker) through
federates/run_experiment.py and serves the results as JSON for the browser UI.

Environment:
  CPS_WEB_USER / CPS_WEB_PASSWORD  HTTP basic auth (login disabled if no password is set)
  CPS_LISTEN                       address the services listen on; only used for the warning below
  CPS_RESULTS                      results directory (default <repo>/results/runs)

Start: uvicorn app:app --host 127.0.0.1 --port 8080   (from this directory)
"""
import atexit, csv, functools, importlib.util, io, json, os, queue, re, secrets, shutil, signal, subprocess, sys, threading, time, zipfile
from typing import List, Literal, Optional, Union

import base64
import numpy as np
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field, model_validator

import catalog
import health
import scenario as scen
import studies

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
FED = os.path.join(ROOT, "federates")
CASES = os.environ.get("CPS_CASES", os.path.join(ROOT, "cases"))
RESULTS = os.environ.get("CPS_RESULTS", os.path.join(ROOT, "results", "runs"))
os.makedirs(RESULTS, exist_ok=True)
sys.path.insert(0, FED)
from cpslib.network import Network  # noqa: E402
from cpslib.placement import optimal_placement  # noqa: E402
from cpslib import alarms, cluster, detectors, dynamics, grids, layout, provenance, response, timeline  # noqa: E402
from cpslib import profile as voltage_profile  # noqa: E402
from pmu import registry as pmu_registry, sources as pmu_sources  # noqa: E402

# install/configure.py writes the cluster layout; the dashboard's cluster settings go through it
_spec = importlib.util.spec_from_file_location("configure", os.path.join(ROOT, "install", "configure.py"))
configure = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(configure)

app = FastAPI(title="CPS Testbed")
security = HTTPBasic(auto_error=False)
USER = os.environ.get("CPS_WEB_USER", "admin")
PASSWORD = os.environ.get("CPS_WEB_PASSWORD", "")
if health.access_warning():
    print("[API] WARNING: " + health.access_warning(), file=sys.stderr, flush=True)


def auth(creds: Optional[HTTPBasicCredentials] = Depends(security)):
    if not PASSWORD:
        return
    ok = creds and secrets.compare_digest(creds.username, USER) and secrets.compare_digest(creds.password, PASSWORD)
    if not ok:
        raise HTTPException(401, "Login required", headers={"WWW-Authenticate": "Basic"})


# ------------------------------------------------------------------ experiment queue
EVENT = (r"^(none|avr:\d+:[0-9.]+:[0-9.]+|load:\d+:-?[0-9.]+:[0-9.]+|"
         r"fault:\d+:[0-9.]+:[0-9.]+|line:\d+:\d+:[0-9.]+|gen:\d+:[0-9.]+)$")


class RunRequest(BaseModel):
    case: str = Field("14", pattern=r"^[A-Za-z0-9_-]{1,48}$")   # 14..300, ieee14..ieee300 or an uploaded grid id
    name: str = Field("web", pattern=r"^[A-Za-z0-9_-]{1,40}$")
    duration: float = Field(10, ge=1, le=120)
    mode: str = Field("qss", pattern=r"^(qss|dynamic)$")
    grid_step: Optional[float] = Field(None, ge=0.005, le=5)    # default 0.5 s (qss) or one PMU frame (dynamic)
    rate: float = Field(30, ge=1, le=120)
    solver: str = Field("gridpack", pattern=r"^(gridpack|builtin)$")
    placement: int = Field(1, ge=1, le=2)
    latency: float = Field(10, ge=0.1, le=2000)
    latency_spread: float = Field(0.5, ge=0, le=0.95)
    jitter: float = Field(2, ge=0, le=500)
    loss: float = Field(0, ge=0, le=0.9)
    pdc_wait: float = Field(20, ge=1, le=2000)
    network: Literal["private", "shared"] = "private"      # private links, or regional routers and one backbone
    regions: int = Field(4, ge=1, le=50)                    # shared
    backbone_mbps: float = Field(20, gt=0, le=10000)        # shared
    attack: scen.AttackType = "none"
    target: Optional[int] = Field(None, ge=1, le=99999)
    fake: Optional[float] = Field(None, ge=0.5, le=1.5)
    attack_start: float = Field(3, ge=0, le=60)
    attack_end: float = Field(8, ge=0, le=60)
    attack_delay: float = Field(100, ge=0, le=5000)
    record_s: Optional[float] = Field(None, gt=0)
    ramp_s: float = Field(0, ge=0)
    attack_vset: float = Field(1.12, ge=0.8, le=1.2)
    flood_mbps: float = Field(50, gt=0, le=500)          # dos-flood
    attack_line: Optional[List[int]] = Field(None, min_length=2, max_length=2)      # status-fake
    attack_status: Literal["open", "closed"] = "open"                      # status-fake
    load_switch: float = Field(0, ge=0, le=60)                # load-alter: on for this long, off for this long
    load_buses: Optional[List[int]] = Field(None, min_length=1, max_length=5000)      # load-alter; null = every load
    load_pct: float = Field(30, ge=-90, le=500)               # load-alter
    sensor_noise: float = Field(0.01, gt=0, le=0.5)                # sensor-noise
    sensor_bias: float = Field(0.02, ge=-0.5, le=0.5)              # sensor-bias
    drop_burst: float = Field(0.5, gt=0, le=60)               # drop: bursts
    drop_period: float = Field(0, ge=0, le=60)                # drop: bursts
    drop_rate: float = Field(1, gt=0, le=1)                # drop
    attack_pmus: Optional[List[int]] = Field(None, min_length=1, max_length=1000)     # PMU attacks: these PMUs, not the target's
    attack_drift: float = Field(0, ge=-360, le=360)           # gps-spoof
    attack_angle: float = Field(5, ge=-180, le=180)             # gps-spoof
    bdd: str = Field("on", pattern=r"^(on|off)$")
    control: str = Field("on", pattern=r"^(on|off)$")
    vmin: float = Field(0.94, ge=0.5, le=1.0)
    vmax: float = Field(1.08, ge=1.0, le=1.5)
    event: str = Field("none", pattern=EVENT)
    also_event: List[str] = Field([], max_length=20)         # further events, same format as event
    also_attack: List[scen.Attack] = Field([], max_length=20)
    seed: int = Field(1, ge=1, le=10**6)
    mpi_np: Optional[int] = Field(None, ge=1, le=1024)     # default: the cluster's default MPI ranks
    noise_mag: float = Field(0.001, ge=0, le=0.05)
    noise_ang: float = Field(0.001, ge=0, le=0.05)
    se_sigma: Optional[float] = Field(None, gt=0, allow_inf_nan=False)
    telemetry_s: float = Field(2.0, gt=0, allow_inf_nan=False)
    ack_timeout_s: Optional[float] = Field(None, gt=0, allow_inf_nan=False)

    dyn_step: float = Field(0.005, ge=0.0005, le=0.01)          # dynamic: integration step (s)
    inertia: float = Field(1, ge=0.1, le=5)                     # dynamic: factors on the machine data, see scenario.Dynamics
    damping: float = Field(0, ge=0, le=50)
    avr_gain: float = Field(1, ge=0.1, le=3)
    governors: str = Field("on", pattern=r"^(on|off)$")
    qlim: bool = True
    realtime: bool = False      # run at the speed of the clock

    @model_validator(mode="after")
    def _attack(self):
        attack = scen.Attack(type=self.attack, target=self.target, fake=self.fake,
                            start=self.attack_start, end=self.attack_end, delay_ms=self.attack_delay,
                            record_s=self.record_s, ramp_s=self.ramp_s, vset=self.attack_vset,
                            flood_mbps=self.flood_mbps,
                            line=self.attack_line,
                            status=self.attack_status,
                            switch_s=self.load_switch,
                            load_buses=self.load_buses,
                            load_pct=self.load_pct,
                            noise=self.sensor_noise,
                            bias=self.sensor_bias,
                            burst_s=self.drop_burst,
                            period_s=self.drop_period,
                            drop_rate=self.drop_rate,
                            pmus=self.attack_pmus,
                            drift_deg_s=self.attack_drift,
                            angle_deg=self.attack_angle)
        self.record_s = attack.record_s
        for text in self.also_event:
            if text == "none" or not re.match(EVENT, text):
                raise ValueError(f"bad event '{text}'")
        return self

    def argv(self):
        a = []
        for k, v in self.model_dump().items():
            if k == "qlim":
                if not v:
                    a.append("--no-qlim")
                continue
            if k == "realtime":
                a += ["--realtime"] if v else []
                continue
            if k == "also_event":
                for text in v:
                    a += ["--also-event", text]
                continue
            if k == "also_attack":
                for attack in self.also_attack:
                    if attack.type != "none":
                        a += ["--also-attack", attack.model_dump_json(exclude_none=True)]
                continue
            if isinstance(v, list):
                v = ",".join(map(str, v))
            if v is None or k == "case":
                continue
            a += [f"--{k.replace('_', '-')}", str(v)]
        c = self.case[4:] if self.case.startswith("ieee") else self.case
        if c in grids.BUILTIN:
            return ["--case", c] + a
        return ["--case", self.case, "--grid", grids.grid_dir(self.case)] + a


jobs = {}           # job id -> dict
job_queue = queue.Queue()
lock = threading.Lock()


CLUSTER = cluster.load()


# MPI slots in use: a run starts only when its GridPACK ranks fit, because MPI ranks
# busy-wait and an oversubscribed node slows every experiment on it many times over
slot_cv = threading.Condition()
slots = {"total": cluster.mpi_slots(CLUSTER), "used": 0}


def ranks_of(job):
    r = job["request"]
    return min(r["mpi_np"], slots["total"]) if r["solver"] == "gridpack" else 1


def worker(slot):
    """One of max_parallel_jobs workers; each owns a HELICS port range so runs can overlap.
    Workers above the current max_parallel_jobs (lowered on the dashboard) stay idle."""
    port = CLUSTER["helics_port_base"] + 100 * (slot + 1)
    while True:
        if slot >= int(CLUSTER["max_parallel_jobs"]):
            time.sleep(1)
            continue
        try:
            jid = job_queue.get(timeout=1)
        except queue.Empty:
            continue
        job = jobs.get(jid)
        if job is None or job["status"] != "queued":        # cancelled while it waited
            continue
        need = ranks_of(job)
        with slot_cv:
            while slots["used"] + need > slots["total"] and job["status"] == "queued":
                job["waiting"] = f"for {need} MPI slots"
                slot_cv.wait()
            slots["used"] += need
            job.pop("waiting", None)
        try:
            if job["status"] == "queued":
                run_job(job, jid, slot, port)
        except Exception as e:          # e.g. a full disk; the worker must go on
            job.update(status="failed", finished=time.time(), error=str(e))
        finally:
            with slot_cv:
                slots["used"] -= need
                slot_cv.notify_all()
            job_changed(job)


def run_job(job, jid, slot, port):
    job.update(status="running", started=time.time(), worker=slot)
    job_changed(job)
    log_path = os.path.join(RESULTS, f".job_{jid}.log")
    with open(log_path, "w") as log:
        p = subprocess.Popen([sys.executable, os.path.join(FED, "run_experiment.py")] + job["argv"] +
                             ["--helics-port", str(port), "--out", RESULTS],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             text=True, cwd=FED, start_new_session=True)
        processes[jid] = p
        if job.get("cancel"):
            stop_process(jid)
        for line in p.stdout:
            log.write(line); log.flush()
            m = re.match(r"\[RUN\] (\S+):", line)
            if m:
                job["run_id"] = m.group(1)
                job_changed(job)
        code = p.wait()
    processes.pop(jid, None)
    if job.get("run_id"):
        d = os.path.join(RESULTS, job["run_id"])
        if os.path.isdir(d):
            with open(os.path.join(d, "request.json"), "w") as fh:
                json.dump(job["request"], fh, indent=1)
    ok = code == 0 and job.get("run_id") and os.path.exists(os.path.join(RESULTS, job["run_id"], "summary.json"))
    job.update(status="done" if ok else "cancelled" if job.get("cancel") else "failed", finished=time.time(), log=log_path)


processes = {}      # job id -> the running experiment (its own process group)


def stop_process(jid):
    """Stop an experiment with everything it started: first politely (MPI cleans up), then hard."""
    p = processes.get(jid)
    if p is None:
        return

    def send(sig):
        try:
            os.killpg(p.pid, sig)
        except ProcessLookupError:
            pass

    def end():
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        send(signal.SIGKILL)
        run_id = jobs[jid].get("run_id")
        if run_id:
            for host in {n["host"] for n in CLUSTER["nodes"]}:
                cluster.kill_remote(host, os.path.join(RESULTS, run_id))
    send(signal.SIGTERM)
    threading.Thread(target=end, daemon=True).start()


# ---- the queue survives a restart of the API
health._cpu()        # first reading, to measure the use from now on
VERSION = provenance.code_version()
QUEUE_FILE = os.path.join(RESULTS, ".queue.json")
STUDIES = os.path.join(RESULTS, ".studies")
file_lock = threading.Lock()


def write_json(path, data):
    with open(path + ".tmp", "w") as fh:
        json.dump(data, fh)
    os.replace(path + ".tmp", path)


def job_changed(job=None):
    """Write the queue to disk (all open jobs and the last 100 finished ones); note the job in its study."""
    with file_lock:
        items = sorted(list(jobs.values()), key=lambda j: j["submitted"])
        ended = [j["id"] for j in items if j["status"] not in ("queued", "running")]
        for jid in ended[:-100]:
            jobs.pop(jid, None)
            try:
                os.remove(os.path.join(RESULTS, f".job_{jid}.log"))
            except OSError:
                pass
        keep = [{k: v for k, v in j.items() if k not in ("argv", "log")} for j in items if j["id"] in jobs]
        write_json(QUEUE_FILE, keep)
        if job and job.get("study"):
            path = os.path.join(STUDIES, job["study"] + ".json")
            try:
                study = json.load(open(path))
            except (OSError, ValueError):
                return
            for c in study["cells"]:
                if c["job"] == job["id"]:
                    c.update(status=job["status"], run_id=job.get("run_id"))
            write_json(path, study)


def restore_queue():
    try:
        saved = json.load(open(QUEUE_FILE))
    except (OSError, ValueError):
        return
    for job in saved:
        try:
            job["argv"] = RunRequest(**job["request"]).argv()
        except ValueError:
            continue                    # its options changed in a newer version
        if job["status"] == "running":  # its processes stopped with the API
            job.update(status="failed", finished=time.time(), error="the experiment API restarted during this run; run it again")
        jobs[job["id"]] = job
        if job["status"] == "queued":
            job.pop("waiting", None)
            job_queue.put(job["id"])
        else:
            job_changed(job)


restore_queue()
_workers = []


def ensure_workers():
    while len(_workers) < max(1, int(CLUSTER["max_parallel_jobs"])):
        t = threading.Thread(target=worker, args=(len(_workers),), daemon=True)
        _workers.append(t)
        t.start()


ensure_workers()


# ------------------------------------------------------------------ helpers
def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        return list(csv.DictReader(fh))


def run_dir(run_id, need="summary.json"):
    if not re.match(r"^[0-9]{8}_[0-9]{6}_[A-Za-z0-9_-]+$", run_id):
        raise HTTPException(400, "bad run id")
    d = os.path.join(RESULTS, run_id)
    if not os.path.exists(os.path.join(d, need)):       # a running experiment has a meta.json but no summary yet
        raise HTTPException(404, "run not found")
    return d


def peaks(rows, name, limit=600):
    """Like thin, but keeps the largest value of every stretch so that short alarms stay visible."""
    step = max(1, len(rows) // limit)
    return [max(range(i, min(i + step, len(rows))), key=lambda k: float(rows[k][name])) for i in range(0, len(rows), step)]


def thin(n, limit=600):
    return list(range(0, n, max(1, n // limit)))


# ------------------------------------------------------------------ API
@app.get("/", include_in_schema=False)
def index(_=Depends(auth)):
    return FileResponse(os.path.join(HERE, "index.html"))


_case_cache = {}


@app.get("/api/cases")
def cases(_=Depends(auth)):
    if not _case_cache:
        for c in ("14", "30", "39", "57", "118", "300"):
            topo = json.load(open(os.path.join(CASES, f"ieee{c}", "topology.json")))
            net = Network(topo)
            V, _, _ = net.solve_pf()
            _case_cache[c] = {
                "case": c, "buses": net.n, "branches": len(net.branches),
                "gens": sorted({g["bus"] for g in topo["gens"] if g["status"]}),
                "bus_ids": net.bus_ids,
                "pmus_min": len(optimal_placement(net, 1)[0]),
                "max_v_bus": net.bus_ids[int(np.argmax(np.abs(V)))], "max_v": round(float(np.abs(V).max()), 4)}
    return list(_case_cache.values())


def check_run(req):
    """Refuse what this grid or cluster cannot run (422); fills in the number of ranks. Returns the grid's name."""
    if req.attack_end <= req.attack_start and req.attack != "none":
        raise HTTPException(422, "attack end must be after attack start")
    try:
        info = grids.get_info(req.case)
    except grids.GridError as e:
        raise HTTPException(422, str(e))
    label = info["name"]
    buses, gens = set(info["bus_ids"]), set(info["gens"])
    for attack, target in [(req.attack, req.target)] + [(a.type, a.target) for a in req.also_attack]:
        if target is not None and target not in buses:
            raise HTTPException(422, f"target bus {target} is not in {label} "
                                     f"(buses {min(buses)}-{max(buses)})")
        if (attack.startswith(("cmd-", "fb-")) or attack == "coordinated") and target is not None and target not in gens:
            raise HTTPException(422, f"attack '{attack}' needs a generator bus; target {target} is not a generator bus in {label}")
    for event in [e for e in [req.event] + req.also_event if e != "none"]:
        kind, bus = event.split(":")[:2]
        bus = int(bus)
        if kind == "avr" and bus not in gens:
            shown = sorted(gens)
            more = f" ... ({len(shown)} in all)" if len(shown) > 40 else ""
            raise HTTPException(422, f"bus {bus} is not a generator bus in {label}; "
                                     f"generator buses: {', '.join(map(str, shown[:40]))}{more}")
        if kind in ("load", "fault") and bus not in buses:
            raise HTTPException(422, f"bus {bus} is not in {label}")
        if kind == "gen" and bus not in gens:
            raise HTTPException(422, f"bus {bus} is not a generator bus in {label}")
        if kind == "line":
            to = int(event.split(":")[2])
            lines = {tuple(sorted(l)) for l in grids.lines(req.case)}
            if tuple(sorted((bus, to))) not in lines:
                raise HTTPException(422, f"there is no line {bus}-{to} in {label}")
    slots = cluster.mpi_slots(CLUSTER)
    if req.mpi_np is None:
        req.mpi_np = min(int(CLUSTER["mpi"].get("default_np", 1)), slots)
    if req.solver == "gridpack" and req.mpi_np > slots:
        raise HTTPException(422, f"{req.mpi_np} MPI ranks requested; the cluster has {slots} MPI slots")
    return label


def queue_run(req: RunRequest, source=None, study=None):
    """Validate a run against its grid and the cluster, then queue it."""
    label = check_run(req)
    with lock:
        jid = secrets.token_hex(4)
        jobs[jid] = {"id": jid, "status": "queued", "request": req.model_dump(), "argv": req.argv(),
                     "grid": label, "source": source, "submitted": time.time(), **({"study": study} if study else {})}
    job_changed()
    job_queue.put(jid)
    return jobs[jid]


@app.post("/api/runs")
def submit(req: RunRequest, _=Depends(auth)):
    return queue_run(req)


class Upload(BaseModel):
    filename: str = Field(..., max_length=200)
    content: str = Field(..., max_length=40_000_000)
    encoding: str = Field("text", pattern=r"^(text|base64)$")

    def data(self):
        return base64.b64decode(self.content) if self.encoding == "base64" else self.content.encode()


def _requests_from(filename, data):
    """(scenarios, run requests) of a scenario file, all of them checked."""
    try:
        items = scen.parse(data.decode("utf-8", errors="replace"))
    except ValueError as e:
        raise HTTPException(422, f"{filename}: {e}")
    reqs = []
    for sc in items:
        try:
            reqs.append(RunRequest(**sc.run_args()))
        except Exception as e:
            raise HTTPException(422, f"{filename} ({sc.name}): {e}")
    # validate all before queueing any, so a bad entry does not leave half a batch queued
    for r in reqs:
        try:
            check_run(r)
        except HTTPException as e:
            raise HTTPException(422, f"{filename} ({r.name}): {e.detail}")
    return items, reqs


def _scenarios_from(filename, data):
    return [queue_run(r, source=filename) for r in _requests_from(filename, data)[1]]


@app.post("/api/scenarios")
def upload_scenario(up: Upload, _=Depends(auth)):
    """Queue the experiment(s) in an uploaded scenario file (YAML or JSON)."""
    return _scenarios_from(up.filename, up.data())


@app.post("/api/scenarios/check")
def check_scenario(up: Upload, _=Depends(auth)):
    """Check a scenario file without running it; returns its scenarios with the fields the file sets."""
    return {"scenarios": [i.model_dump(exclude_unset=True, exclude_none=True) for i in _requests_from(up.filename, up.data())[0]]}


@app.post("/api/scenarios/file")
async def upload_scenario_file(file: UploadFile = File(...), _=Depends(auth)):
    return _scenarios_from(file.filename, await file.read())


@app.get("/api/scenario-template", response_class=PlainTextResponse)
def scenario_template(_=Depends(auth)):
    return open(os.path.join(HERE, "scenario_template.yaml")).read()


def _save_grid(filename, data):
    try:
        info = grids.save_upload(filename, data)
    except grids.GridError as e:
        raise HTTPException(422, f"{filename}: {e}")
    return {k: v for k, v in info.items() if k != "bus_ids"}


@app.get("/api/grids")
def list_grids(_=Depends(auth)):
    return [{k: v for k, v in g.items() if k not in ("bus_ids", "gens")} | {"n_gens": len(g["gens"])}
            for g in grids.list_grids()]


@app.get("/api/grids/{grid_id}")
def grid_info(grid_id: str, _=Depends(auth)):
    try:
        return dict(grids.get_info(grid_id), lines=grids.lines(grid_id))
    except grids.GridError as e:
        raise HTTPException(404, str(e))


@app.get("/api/grids/{grid_id}/machines")
def grid_machines(grid_id: str, _=Depends(auth)):
    """Machine data a dynamic simulation of this grid uses."""
    try:
        d = grids.grid_dir(grid_id)
    except grids.GridError as e:
        raise HTTPException(404, str(e))
    with open(os.path.join(d, "topology.json")) as fh:
        topo = json.load(fh)
    _, machines, info = dynamics.machine_data(topo, d)
    power = {(b, i): g["pg"] for b, i, g in dynamics.gen_ids(topo)}
    return dict(info, machines=[{"bus": b, "id": i, "mw": power[(b, i)], "mva": m["mbase"], "h": m["h"], "d": m["d"],
                                 "models": m["models"], "typical": m["typical"]} for (b, i), m in machines.items()])


@app.post("/api/grids")
def upload_grid(up: Upload, _=Depends(auth)):
    """Register an uploaded grid (MATPOWER .m or testbed topology .json)."""
    return _save_grid(up.filename, up.data())


@app.post("/api/grids/file")
async def upload_grid_file(file: UploadFile = File(...), _=Depends(auth)):
    return _save_grid(file.filename, await file.read())


@app.delete("/api/grids/{grid_id}")
def delete_grid(grid_id: str, _=Depends(auth)):
    try:
        grids.delete(grid_id)
    except grids.GridError as e:
        raise HTTPException(422, str(e))
    return {"deleted": grid_id}


@app.get("/api/cluster")
def cluster_status(_=Depends(auth)):
    running = [j for j in jobs.values() if j["status"] == "running"]
    return {"nodes": cluster.status(CLUSTER), "mpi_slots": cluster.mpi_slots(CLUSTER), "mpi_slots_used": slots["used"],
            "default_np": CLUSTER["mpi"].get("default_np", 1), "max_parallel_jobs": CLUSTER["max_parallel_jobs"],
            "placement": CLUSTER["placement"], "running": len(running),
            "queued": sum(1 for j in jobs.values() if j["status"] == "queued")}


class NodeSetting(BaseModel):
    host: str = Field(..., pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,62}$")
    slots: int = Field(..., ge=1, le=1024)


class ClusterSettings(BaseModel):
    nodes: List[NodeSetting] = Field(default_factory=list, max_length=64)
    place_grid: str = Field("", pattern=r"^[A-Za-z0-9.-]{0,63}$")
    place_ns3: str = Field("", pattern=r"^[A-Za-z0-9.-]{0,63}$")
    place_cc: str = Field("", pattern=r"^[A-Za-z0-9.-]{0,63}$")
    default_np: int = Field(1, ge=1, le=1024)
    max_parallel_jobs: int = Field(1, ge=1, le=16)


@app.get("/api/cluster/settings")
def get_cluster_settings(_=Depends(auth)):
    s = configure.settings()
    s["head"] = CLUSTER["head"]
    s["cores_here"] = os.cpu_count()
    return s


@app.put("/api/cluster/settings")
def put_cluster_settings(new: ClusterSettings, _=Depends(auth)):
    """Change the cluster layout from the dashboard: MPI hosts and slots, where the federates
    run, default MPI ranks, experiments at a time. Applies to experiments started afterwards."""
    global CLUSTER
    hosts = [n.host for n in new.nodes]
    if len(set(hosts)) != len(hosts):
        raise HTTPException(422, "each node may be listed once")
    allowed = {"", CLUSTER["head"], "localhost"} | set(hosts)
    for role in ("place_grid", "place_ns3", "place_cc"):
        if getattr(new, role) not in allowed:
            raise HTTPException(422, f"{role.split('_')[1]}: '{getattr(new, role)}' is neither the head nor a listed node")
    total = sum(n.slots for n in new.nodes) if new.nodes else (os.cpu_count() or 1)
    if new.default_np > total:
        raise HTTPException(422, f"default MPI ranks ({new.default_np}) exceed the {total} MPI slots")
    data = new.model_dump()
    tmp = configure.SETTINGS + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, configure.SETTINGS)
    try:
        cfg, reach = configure.apply(data, wait=1)
    except Exception as e:
        raise HTTPException(500, f"settings saved, but the cluster files could not be written: {e}")
    CLUSTER = cluster.load()
    with slot_cv:
        slots["total"] = cluster.mpi_slots(CLUSTER)
        slot_cv.notify_all()
    ensure_workers()
    return {"saved": True, "mpi_slots": slots["total"], "reachable": reach,
            "unreachable": [h for h, ok in reach.items() if not ok]}


@app.delete("/api/cluster/settings")
def reset_cluster_settings(_=Depends(auth)):
    """Forget the dashboard's settings and go back to /etc/cps/cps.env (or the container's variables)."""
    global CLUSTER
    if os.path.exists(configure.SETTINGS):
        os.remove(configure.SETTINGS)
    configure.apply(wait=1)
    CLUSTER = cluster.load()
    with slot_cv:
        slots["total"] = cluster.mpi_slots(CLUSTER)
        slot_cv.notify_all()
    ensure_workers()
    return get_cluster_settings()


@app.get("/api/jobs")
def list_jobs(_=Depends(auth)):
    out = []
    ordered = sorted(list(jobs.values()), key=lambda x: -x["submitted"])
    waiting = [j for j in ordered if j["status"] in ("queued", "running")]
    for j in waiting[:100] + [j for j in ordered if j not in waiting][:20]:
        item = {k: v for k, v in j.items() if k not in ("argv", "log")}
        lp = j.get("log") or os.path.join(RESULTS, f".job_{j['id']}.log")
        if os.path.exists(lp):
            item["log_tail"] = open(lp).read()[-2000:]
        if j.get("error"):
            item["log_tail"] = item.get("log_tail", "") + "\n" + j["error"]
        out.append(item)
    return out


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str, _=Depends(auth)):
    """Take an experiment out of the queue, or stop it while it runs."""
    job = jobs.get(jid)
    if job is None:
        raise HTTPException(404, "no such experiment in the queue")
    if job["status"] == "queued":
        job.update(status="cancelled", cancel=True, finished=time.time())
        job_changed(job)
        with slot_cv:
            slot_cv.notify_all()
    elif job["status"] == "running":
        job["cancel"] = True
        stop_process(jid)
    else:
        raise HTTPException(409, f"the experiment is already {job['status']}")
    return {"id": jid, "status": job["status"]}


def running_runs():
    return {j.get("run_id") for j in jobs.values() if j["status"] == "running"}


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str, _=Depends(auth)):
    """Delete a finished run and all its files. This cannot be undone."""
    d = run_dir(run_id)
    if run_id in running_runs():
        raise HTTPException(409, "the experiment is still running; cancel it first")
    shutil.rmtree(d)
    return {"deleted": run_id}


@app.post("/api/runs/{run_id}/rerun")
def rerun(run_id: str, _=Depends(auth)):
    """Queue the same experiment again, with the same seed."""
    d = run_dir(run_id)
    path = os.path.join(d, "request.json")
    if os.path.exists(path):
        fields = json.load(open(path))
    else:       # started on the command line
        a = json.load(open(os.path.join(d, "meta.json")))["args"]
        fields = {k: v for k, v in a.items() if k in RunRequest.model_fields and k != "also_attack"}
        fields["case"] = a["case"] if a.get("grid") else f"ieee{a['case']}"
        if a.get("also_attack"):
            raise HTTPException(422, "a run with several attacks started on the command line cannot be repeated here")
    try:
        req = RunRequest(**fields)
    except ValueError as e:
        raise HTTPException(422, f"the options of this run are no longer valid: {e}")
    return queue_run(req, source=f"re-run of {run_id}")


class Labels(BaseModel):
    tags: List[str] = Field(default_factory=list, max_length=12)
    note: str = Field("", max_length=2000)

    @model_validator(mode="after")
    def _tags(self):
        self.tags = sorted({t.strip() for t in self.tags if t.strip()})
        if any(len(t) > 30 for t in self.tags):
            raise ValueError("a tag may have up to 30 characters")
        return self


def labels_of(d):
    try:
        return json.load(open(os.path.join(d, "labels.json")))
    except (OSError, ValueError):
        return {"tags": [], "note": ""}


@app.put("/api/runs/{run_id}/labels")
def set_labels(run_id: str, labels: Labels, _=Depends(auth)):
    d = run_dir(run_id)
    with open(os.path.join(d, "labels.json.tmp"), "w") as fh:
        json.dump(labels.model_dump(), fh)
    os.replace(os.path.join(d, "labels.json.tmp"), os.path.join(d, "labels.json"))
    return labels


_index = {}         # run id -> (file times, row of the list): a finished run is read once


def run_row(d):
    folder = os.path.join(RESULTS, d)
    try:
        stamp = os.path.getmtime(os.path.join(folder, "summary.json"))
    except OSError:
        return None                                 # still running, or not a run
    if d not in _index or _index[d][0] != stamp:
        s = json.load(open(os.path.join(folder, "summary.json")))
        meta = json.load(open(os.path.join(folder, "meta.json")))
        a = meta["args"]
        _index[d] = (stamp, {
            "id": d, "name": s["name"], "case": a["case"], "grid": s.get("case"), "attack": timeline.attack_label(meta),
            "mode": a.get("mode", "qss"), "loss": a["loss"], "mpi_np": a.get("mpi_np"),
            "gridpack_ms": (s.get("gridpack") or {}).get("solve_ms_mean"), "wall_s": s.get("wall_time_s"),
            "latency": a["latency"], "bdd": a["bdd"], "control": a["control"], "placement": a["placement"],
            "event": timeline.event_label(a), "violation_s": s["grid"]["true_violation_time_s"],
            "detection": s["attack"].get("detection_rate_pct"), "delivery": s["network"]["delivery_ratio"],
            "mb": round(health.folder_size(folder) / 1e6, 1)})
    return dict(_index[d][1], **labels_of(folder))


@app.get("/api/runs")
def list_runs(_=Depends(auth)):
    names = sorted((d for d in os.listdir(RESULTS) if not d.startswith(".")), reverse=True)
    for d in set(_index) - set(names):
        _index.pop(d, None)
    return [r for r in map(run_row, names) if r]


@app.get("/api/runs/{run_id}")
def get_run(run_id: str, _=Depends(auth)):
    d = run_dir(run_id)
    meta = json.load(open(os.path.join(d, "meta.json")))
    return {"id": run_id, "summary": json.load(open(os.path.join(d, "summary.json"))), "meta": meta,
            "commands": read_csv(os.path.join(d, "commands_applied.csv"))}


@app.get("/api/live")
def live(run: Optional[str] = None, bus: Optional[int] = None, _=Depends(auth)):
    """Live state of a running experiment, written by its observer federate (live.json).
    Without a running experiment, the final state of the most recent one."""
    active = [j["run_id"] for j in sorted(jobs.values(), key=lambda x: x["submitted"])
              if j["status"] == "running" and j.get("run_id")]
    pick = run if run in active else (active[0] if active else None)
    if pick is None:
        done = [d for d in sorted(os.listdir(RESULTS), reverse=True)
                if os.path.exists(os.path.join(RESULTS, d, "live.json"))]
        pick = run if run in done else (done[0] if done else None)
    if pick is None or not re.match(r"^[0-9]{8}_[0-9]{6}_[A-Za-z0-9_-]+$", pick):
        return {"active": active, "live": None}
    d = os.path.join(RESULTS, pick)
    if bus is not None:
        # the observer reads this file and switches the per-bus series (it keeps the whole history)
        with lock:
            path = os.path.join(d, "watch.json")
            try:
                watched = json.load(open(path)).get("buses", [])
            except (OSError, ValueError):
                watched = []
            if not watched or watched[-1] != bus:
                with open(path + ".tmp", "w") as fh:
                    json.dump({"bus": bus, "buses": [b for b in watched if b != bus][-19:] + [bus]}, fh)
                os.replace(path + ".tmp", path)
    try:
        state = json.load(open(os.path.join(d, "live.json")))
    except (OSError, ValueError):
        state = {"run_id": pick, "starting": True}
    mine = state.pop("buses", {})
    if bus is not None and str(bus) in mine:        # several users may watch different buses
        state.update(bus=bus, **mine[str(bus)])
    if state.get("done") and bus is not None and bus != state.get("bus") and \
            os.path.exists(os.path.join(d, "summary.json")):
        # the observer has finished; take the other bus from the saved results
        try:
            ser = series(pick, bus)
            state.update(bus=bus, truth=ser["truth"], estimate=ser["estimate"])
        except HTTPException:
            pass
    return {"active": active, "live": state}


@app.get("/api/runs/{run_id}/series")
def series(run_id: str, bus: Optional[int] = None, _=Depends(auth)):
    d = run_dir(run_id)
    meta = json.load(open(os.path.join(d, "meta.json")))
    truth = read_csv(os.path.join(d, "grid_truth.csv"))
    truth = [truth[i] for i in thin(len(truth))]
    est = read_csv(os.path.join(d, "cc_estimates.csv"))
    cc = read_csv(os.path.join(d, "cc_log.csv"))
    frames = read_csv(os.path.join(d, "frames.csv"))
    bus = bus or meta["target_bus"]
    col = f"v{bus}"
    if truth and col not in truth[0]:
        raise HTTPException(404, "bus not in this case")
    out = {"bus": bus, "mode": meta["args"].get("mode", "qss"), "vmax": meta["args"]["vmax"], "vmin": meta["args"]["vmin"],
           "attack_window": [meta["args"]["attack_start"], meta["args"]["attack_end"]] if meta["args"]["attack"] != "none" else None,
           "attack_windows": timeline.windows(meta),
           "truth": [[float(r["t"]), float(r[col])] for r in truth],
           "truth_max": [[float(r["t"]), max(float(v) for k, v in r.items() if k != "t")] for r in truth]}
    idx = thin(len(est))
    out["estimate"] = [[float(est[i]["t"]), float(est[i][col])] for i in idx]
    idx = thin(len(cc))
    out["chi2"] = [[float(cc[i]["t"]), float(cc[i]["first_J"]) if "first_J" in cc[i] else float(cc[i]["J"]),
                    float(cc[i].get("first_threshold") or cc[i]["threshold"]), int(cc[i]["first_alarm"])] for i in idx]
    checks = read_csv(os.path.join(run_dir(run_id), "cc_checks.csv"))
    out["checks"] = [{"id": n, "title": title, "points": [[float(checks[i]["t"]), float(checks[i][n])] for i in peaks(checks, n)]}
                     for n, title in detectors.NAMES.items()] if checks else []
    out["est_max"] = [[float(cc[i]["t"]), float(cc[i]["max_v_est"])] for i in idx]
    out["completeness"] = [[float(cc[i]["t"]), int(cc[i]["pmus_received"]) / max(int(cc[i]["pmus_expected"]), 1)] for i in idx]
    lat = [float(f["latency_ms"]) for f in frames if f["status"] == "delivered"]
    if lat:
        hist, edges = np.histogram(lat, bins=30)
        out["latency_hist"] = [[round(float((edges[i] + edges[i + 1]) / 2), 2), int(hist[i])] for i in range(len(hist))]
    per = {}
    for f in frames:
        b = f["bus"]; per.setdefault(b, [0, 0, 0])
        per[b][1] += 1
        if f["status"] == "delivered":
            per[b][0] += 1
        if f["attacked"] == "1":
            per[b][2] += 1
    out["pmus"] = [{"bus": int(b), "delivery": round(v[0] / v[1], 3), "attacked_frames": v[2]}
                   for b, v in sorted(per.items(), key=lambda x: int(x[0]))]
    # GridPACK per grid step: whole solve as seen by the grid federate, and the MPI solve alone
    out["gridpack"] = [[float(r["t"]), float(r["solve_ms"]) if r.get("solve_ms") else None,
                        float(r["gridpack_solve_ms"]) if r.get("gridpack_solve_ms") else None, r.get("solver")]
                       for r in read_csv(os.path.join(d, "grid_steps.csv"))]
    # dynamic simulation: system frequency and rotor angle spread per grid step
    dyn_path = os.path.join(d, "grid_dynamics.csv")
    if os.path.exists(dyn_path):
        dyn = read_csv(dyn_path)
        idx = thin(len(dyn))
        out["freq"] = [[float(dyn[i]["t"]), float(dyn[i]["f_coi_hz"]), float(dyn[i]["f_min_hz"]),
                        float(dyn[i]["f_max_hz"])] for i in idx]
        out["angle_spread"] = [[float(dyn[i]["t"]), float(dyn[i]["angle_spread_deg"])] for i in idx]
    return out


@app.get("/api/runs/{run_id}/dynamics")
def run_dynamics(run_id: str, _=Depends(auth)):
    """Dynamic runs: speed, rotor angle and power of the generators, the buses that move most, and
    whether the machines stay in step (see cpslib/response.py)."""
    d = run_dir(run_id)
    out = response.from_files(d, json.load(open(os.path.join(d, "meta.json"))))
    if out is None:
        raise HTTPException(404, "not a dynamic simulation")
    return out


@app.get("/api/runs/{run_id}/profile")
def profile(run_id: str, t: Optional[float] = None, _=Depends(auth)):
    """Voltage of every bus at one moment of a run (see cpslib/profile.py)."""
    try:
        return voltage_profile.at(run_dir(run_id), t)
    except LookupError as e:
        raise HTTPException(404, str(e))


# ------------------------------------------------------------------ what happened in a run
@app.get("/api/runs/{run_id}/timeline")
def run_timeline(run_id: str, _=Depends(auth)):
    """Events, attacks, first alarms, commands and recovery in order (see cpslib/timeline.py)."""
    d = run_dir(run_id)
    meta = json.load(open(os.path.join(d, "meta.json")))
    rows = {n: read_csv(os.path.join(d, n + ".csv")) for n in ("commands_applied", "cc_log", "grid_truth", "cc_commands", "cc_checks")}
    return {"duration": meta["args"]["duration"],
            "items": timeline.build(meta, rows["commands_applied"], rows["cc_log"], rows["grid_truth"], rows["cc_commands"], rows["cc_checks"])}


@app.get("/api/runs/{run_id}/alarms")
def run_alarms(run_id: str, _=Depends(auth)):
    """Operator alarms of a finished or running experiment, with their acknowledgements."""
    d = run_dir(run_id, "meta.json")
    try:
        live = json.load(open(os.path.join(d, "live.json")))
    except (OSError, ValueError):
        live = {}
    if os.path.exists(os.path.join(d, "summary.json")):
        a = json.load(open(os.path.join(d, "meta.json")))["args"]
        items = alarms.from_sets(alarms.sets_from_log(read_csv(os.path.join(d, "cc_log.csv")), read_csv(os.path.join(d, "cc_checks.csv"))), a["vmin"], a["vmax"])
        items += alarms.unacknowledged_commands(read_csv(os.path.join(d, "cc_commands.csv")))
        running = False
    else:
        items, running = live.get("operator_alarms", []), run_id in running_runs()
    known = alarms.acks(d)
    return {"run_id": run_id, "running": running, "t": live.get("t"),
            "alarms": [dict(x, acknowledged=known.get(x["id"])) for x in items]}


class AlarmIds(BaseModel):
    ids: List[str] = Field(..., min_length=1, max_length=500)


@app.post("/api/runs/{run_id}/alarms/ack")
def acknowledge_alarms(run_id: str, body: AlarmIds, _=Depends(auth)):
    return {"acknowledged": alarms.acknowledge(run_dir(run_id, "meta.json"), body.ids, round(time.time(), 1))}


# ------------------------------------------------------------------ grid drawing
@functools.lru_cache(maxsize=32)
def _drawing(path, mtime):
    topo = json.load(open(path))
    idx = {b["id"]: i for i, b in enumerate(topo["buses"])}
    lines = sorted({tuple(sorted((r["from"], r["to"]))) for r in topo["branches"] if r.get("status", 1)})
    xy = layout.bus_positions(len(idx), [(idx[a], idx[b]) for a, b in lines])
    gens = {g["bus"] for g in topo["gens"] if g["status"]}
    return {"buses": [{"id": b["id"], "x": round(float(x), 4), "y": round(float(y), 4), "gen": b["id"] in gens,
                       "load_mw": b["pd"]} for b, (x, y) in zip(topo["buses"], xy)],
            "lines": [list(l) for l in lines]}


@app.get("/api/grids/{grid_id}/drawing")
def grid_drawing(grid_id: str, _=Depends(auth)):
    """Coordinates for drawing a grid (the grid files have none; see cpslib/layout.py)."""
    try:
        path = os.path.join(grids.grid_dir(grid_id), "topology.json")
    except grids.GridError as e:
        raise HTTPException(404, str(e))
    return _drawing(path, os.path.getmtime(path))


def drawing_info(meta):
    """What the grid diagram marks besides the voltages."""
    a = meta["args"]
    events = [timeline.parse(e) for e in [a.get("event")] + a.get("also_event", [])]
    return {"grid": os.path.basename(a["grid"]) if a.get("grid") else f"ieee{a['case']}", "vmin": a["vmin"], "vmax": a["vmax"],
            "pmus": [p["bus"] for p in meta["pmus"]], "attacks": timeline.attacks(meta),
            "lines_out": [{"from": e["from"], "to": e["to"], "t": e["t"]} for e in events if e and e["type"] == "line_trip"]}


@app.get("/api/runs/{run_id}/setup")
def run_setup(run_id: str, _=Depends(auth)):
    return drawing_info(json.load(open(os.path.join(run_dir(run_id, "meta.json"), "meta.json"))))


@app.get("/api/runs/{run_id}/states")
def run_states(run_id: str, _=Depends(auth)):
    """Every bus voltage, true and estimated, at up to 200 moments of a run, for the grid diagram."""
    d = run_dir(run_id)
    meta = json.load(open(os.path.join(d, "meta.json")))
    a = meta["args"]
    truth, est, cc = (read_csv(os.path.join(d, n)) for n in ("grid_truth.csv", "cc_estimates.csv", "cc_log.csv"))
    if not truth or not est:
        raise HTTPException(404, "no voltages in this run")
    cols = [c for c in truth[0] if c != "t"]
    tt = np.array([float(r["t"]) for r in truth])
    keep = thin(len(est), 200)
    seen = []
    for i in keep:
        j = max(int(np.searchsorted(tt, float(est[i]["t"]) - 1e-4)) - 1, 0)     # the grid state the PMUs sampled
        c = cc[i] if len(cc) == len(est) else {}
        seen.append({"t": float(est[i]["t"]), "true": [round(float(truth[j][k]), 4) for k in cols],
                     "est": [round(float(est[i][k]), 4) for k in cols],
                     "alarm": int(c.get("first_alarm") or 0),
                     "removed": [int(b) for b in (c.get("removed_pmus") or "").split()]})
    return dict(drawing_info(meta), buses=[int(c[1:]) for c in cols], states=seen)


# ------------------------------------------------------------------ export
EXPORT = ("summary.json", "meta.json", "provenance.json", "request.json", "labels.json", "alarm_acks.json", "dynamics.json",
          "ns3_config.json", "ns3_summary.json")


@app.get("/api/runs/{run_id}/files")
def run_files(run_id: str, _=Depends(auth)):
    d = run_dir(run_id)
    return [{"name": f, "bytes": os.path.getsize(os.path.join(d, f))} for f in sorted(os.listdir(d))
            if f.endswith(".csv") or f in EXPORT]


@app.get("/api/runs/{run_id}/files/{name}")
def run_file(run_id: str, name: str, _=Depends(auth)):
    d = run_dir(run_id)
    if name not in {f["name"] for f in run_files(run_id)}:
        raise HTTPException(404, "no such file")
    return FileResponse(os.path.join(d, name), filename=f"{run_id}_{name}",
                        media_type="text/csv" if name.endswith(".csv") else "application/json")


@app.get("/api/runs/{run_id}/export.zip")
def run_zip(run_id: str, _=Depends(auth)):
    """All result tables of a run and what is needed to repeat it. Logs and local paths stay out."""
    d = run_dir(run_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in run_files(run_id):
            if f["name"] == "ns3_config.json" or f["name"] == "meta.json":
                data = json.load(open(os.path.join(d, f["name"])))
                data.pop("outdir", None)
                data.pop("helics_core_init", None)
                data.get("args", {}).pop("out", None)
                if data.get("args", {}).get("grid"):
                    data["args"]["grid"] = os.path.basename(data["args"]["grid"])
                z.writestr(f"{run_id}/{f['name']}", json.dumps(data, indent=1))
            else:
                z.write(os.path.join(d, f["name"]), f"{run_id}/{f['name']}")
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{run_id}.zip"'})


@app.get("/api/runs/{run_id}/report", response_class=HTMLResponse)
def run_report(run_id: str, _=Depends(auth)):
    """One printable page: set-up, results, timeline and charts (print it or save it as PDF)."""
    import report
    d = run_dir(run_id)
    return report.page(run_id, json.load(open(os.path.join(d, "meta.json"))), json.load(open(os.path.join(d, "summary.json"))),
                       run_timeline(run_id)["items"], series(run_id), labels_of(d),
                       json.load(open(os.path.join(d, "provenance.json"))) if os.path.exists(os.path.join(d, "provenance.json")) else None)


# ------------------------------------------------------------------ catalogue, studies, storage, health
@app.get("/api/catalog")
def get_catalog(_=Depends(auth)):
    """Attacks with their settings, and the ready-made scenarios."""
    return catalog.catalog()


class Study(BaseModel):
    """One scenario, run with several random seeds and, if wanted, several values of one setting."""
    name: str = Field("study", pattern=r"^[A-Za-z0-9_-]{1,30}$")
    scenario: dict
    seeds: int = Field(5, ge=1, le=50)
    setting: Optional[str] = Field(None, max_length=60)
    values: List[Union[float, str]] = Field(default_factory=list, max_length=20)


@app.post("/api/studies")
def start_study(study: Study, _=Depends(auth)):
    if study.setting and not studies.SETTING.match(study.setting):
        raise HTTPException(422, "the setting to vary looks like network.loss or attack.drift_deg_s")
    if bool(study.setting) != bool(study.values):
        raise HTTPException(422, "give a setting to vary together with its values")
    values = [int(v) if isinstance(v, float) and v == int(v) else v for v in study.values] or [None]
    if len(set(values)) != len(values):
        raise HTTPException(422, "a value is given twice")
    if len(values) * study.seeds > 200:
        raise HTTPException(422, "a study may have up to 200 runs")
    planned = []
    for v in values:
        for seed in range(1, study.seeds + 1):
            sc = studies.with_value(study.scenario, study.setting, v) if study.setting else dict(study.scenario)
            text = json.dumps(dict(sc, seed=seed, name=study.name))
            try:
                planned.append((v, seed, RunRequest(**scen.parse(text)[0].run_args())))
            except ValueError as e:
                raise HTTPException(422, f"{study.setting} = {v}: {e}" if study.setting else str(e))
    sid = time.strftime("%Y%m%d_%H%M%S_") + study.name
    os.makedirs(STUDIES, exist_ok=True)
    path = os.path.join(STUDIES, sid + ".json")
    if os.path.exists(path):
        raise HTTPException(409, "a study with this name was started a moment ago")
    with file_lock:                     # held so that a job that starts at once waits for the file
        cells = []
        write_json(path, {"id": sid, "cells": cells})
    for v, seed, req in planned:
        job = queue_run(req, source=f"study {study.name}", study=sid)
        cells.append({"value": v, "seed": seed, "job": job["id"], "status": "queued", "run_id": None})
    with file_lock:
        for c in cells:                 # some may have started or ended in the meantime
            if c["job"] in jobs:
                c.update(status=jobs[c["job"]]["status"], run_id=jobs[c["job"]].get("run_id"))
        write_json(path, {"id": sid, "name": study.name, "created": time.time(), "scenario": study.scenario, "seeds": study.seeds,
                          "setting": study.setting, "values": values, "cells": cells})
    return {"id": sid, "runs": len(cells)}


def study_path(sid):
    path = os.path.join(STUDIES, sid + ".json")
    if not re.match(r"^[0-9]{8}_[0-9]{6}_[A-Za-z0-9_-]+$", sid) or not os.path.exists(path):
        raise HTTPException(404, "study not found")
    return path


@app.get("/api/studies")
def list_studies(_=Depends(auth)):
    out = []
    for f in sorted(os.listdir(STUDIES), reverse=True) if os.path.isdir(STUDIES) else []:
        if f.endswith(".json"):
            s = json.load(open(os.path.join(STUDIES, f)))
            if "name" in s:
                out.append({k: s[k] for k in ("id", "name", "created", "setting", "values", "seeds")} |
                           {"runs": len(s["cells"]), "done": sum(c["status"] == "done" for c in s["cells"]),
                            "open": sum(c["status"] in ("queued", "running") for c in s["cells"])})
    return out


@app.get("/api/studies/{sid}")
def study_result(sid: str, _=Depends(auth)):
    return studies.result(json.load(open(study_path(sid))), RESULTS)


@app.post("/api/studies/{sid}/cancel")
def cancel_study(sid: str, _=Depends(auth)):
    """Cancel what still waits or runs."""
    study_path(sid)
    n = 0
    for j in [j for j in list(jobs.values()) if j.get("study") == sid and j["status"] in ("queued", "running")]:
        try:
            cancel_job(j["id"])
            n += 1
        except HTTPException:
            pass
    return {"cancelled": n}


@app.delete("/api/studies/{sid}")
def delete_study(sid: str, _=Depends(auth)):
    """Delete the study's table; its runs stay."""
    path = study_path(sid)
    if any(j.get("study") == sid and j["status"] in ("queued", "running") for j in list(jobs.values())):
        raise HTTPException(409, "the study is still running; cancel it first")
    os.remove(path)
    return {"deleted": sid}


@app.get("/api/health")
def get_health(_=Depends(auth)):
    rows = list_runs()
    return dict(health.health(RESULTS), runs={"count": len(rows), "mb": round(sum(r["mb"] for r in rows), 1)},
                version=VERSION)


class Cleanup(BaseModel):
    older_than_days: float = Field(..., ge=0, le=3650)
    delete: bool = False                # false = only say what would go


@app.post("/api/storage/cleanup")
def cleanup(c: Cleanup, _=Depends(auth)):
    """Old runs without tags and without a note. Nothing is ever deleted by itself."""
    limit, busy = time.time() - 86400 * c.older_than_days, running_runs()
    old = [r for r in list_runs() if not r["tags"] and not r["note"] and r["id"] not in busy
           and os.path.getmtime(os.path.join(RESULTS, r["id"], "summary.json")) < limit]
    if c.delete:
        for r in old:
            shutil.rmtree(run_dir(r["id"]))
    return {"runs": len(old), "mb": round(sum(r["mb"] for r in old), 1), "deleted": c.delete}


# ------------------------------------------------------------------ PMU monitor (federates/pmu, monitoring only)
PMU_DIR = os.path.join(RESULTS, ".pmu")
RECORDINGS = os.path.join(PMU_DIR, "recordings")
monitor_lock = threading.Lock()
monitor = {"procs": [], "source": None, "log": os.path.join(PMU_DIR, "monitor.log")}


class MonitorStart(BaseModel):
    source: Literal["simulated", "software", "recorded", "live"] = "simulated"
    grid: str = Field("ieee14", pattern=r"^[A-Za-z0-9_-]{1,48}$")
    registry: Optional[str] = Field(None, max_length=1_000_000)         # YAML; empty = the PMUs of the grid
    recording: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{1,80}\.jsonl\.gz$")
    speed: float = Field(1, ge=0, le=100)
    loop: bool = False
    record: bool = False


def monitor_running():
    return bool(monitor["procs"]) and monitor["procs"][-1].poll() is None


def stop_monitor():
    for p in reversed(monitor["procs"]):
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
    monitor["procs"] = []


atexit.register(stop_monitor)


def grid_registry(grid):
    try:
        with open(os.path.join(grids.grid_dir(grid), "topology.json")) as fh:
            return pmu_registry.for_grid(grid, json.load(fh))
    except grids.GridError as e:
        raise HTTPException(422, str(e))


@app.get("/api/monitor")
def monitor_state(pmu: Optional[int] = None, _=Depends(auth)):
    """The source running now, and what the monitor sees. The charts' data only for one PMU."""
    try:
        with open(os.path.join(PMU_DIR, "monitor.json")) as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = None
    if state:
        shown = pmu if pmu in {p["id"] for p in state["pmus"]} else state["pmus"][0]["id"]
        for p in state["pmus"]:
            if p["id"] != shown:
                p.pop("series")
        state["shown"] = shown
    log = ""
    if not monitor_running() and os.path.exists(monitor["log"]):
        with open(monitor["log"]) as fh:
            log = fh.read()[-1500:]
    return {"sources": pmu_sources.SOURCES, "running": monitor_running(), "source": monitor["source"], "state": state, "log": log}


@app.get("/api/monitor/registry", response_class=PlainTextResponse)
def monitor_registry(grid: str = "ieee14", _=Depends(auth)):
    """A registry for the PMUs of a grid, to start from."""
    return pmu_registry.dump(grid_registry(grid))


@app.post("/api/monitor/start")
def monitor_start(m: MonitorStart, _=Depends(auth)):
    if not pmu_sources.SOURCES[m.source]["available"]:
        raise HTTPException(409, f"{pmu_sources.SOURCES[m.source]['name']}: {pmu_sources.SOURCES[m.source]['text']}")
    os.makedirs(RECORDINGS, exist_ok=True)
    tool = lambda name: [sys.executable, os.path.join(FED, "pmu", name)]
    args, first = ["--source", m.source, "--out", PMU_DIR], None
    if m.source == "recorded":
        if not m.recording:
            raise HTTPException(422, "choose a recording")
        path = os.path.join(RECORDINGS, m.recording)
        if not os.path.exists(path):
            raise HTTPException(404, "no such recording")
        args += ["--file", path, "--speed", str(m.speed)] + (["--loop"] if m.loop else [])
    else:
        try:
            registry = pmu_registry.parse(m.registry) if (m.registry or "").strip() else grid_registry(m.grid)
            if not registry.grid:
                raise ValueError("this source computes its phasors from a grid; name one in the registry")
            grids.get_info(registry.grid)
            if m.source == "software":
                pmu_sources.C37118Client(registry)          # checks the addresses
        except (ValueError, grids.GridError, pmu_sources.NotConnected) as e:
            raise HTTPException(422, str(e))
        path = os.path.join(PMU_DIR, "registry.yaml")
        with open(path, "w") as fh:
            fh.write(pmu_registry.dump(registry))
        args += ["--registry", path]
        if m.source == "software":
            first = tool("software_pmu.py") + ["--registry", path]
        if m.record:
            args += ["--record", os.path.join(RECORDINGS, time.strftime("%Y%m%d_%H%M%S_") + f"{registry.grid}_{m.source}.jsonl.gz")]
    with monitor_lock:
        stop_monitor()
        try:
            os.remove(os.path.join(PMU_DIR, "monitor.json"))
        except FileNotFoundError:
            pass
        env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        with open(monitor["log"], "w") as log:
            for cmd in ([first] if first else []) + [tool("monitor.py") + args]:
                monitor["procs"].append(subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env))
        monitor["source"] = m.source
    return {"started": m.source}


@app.post("/api/monitor/stop")
def monitor_stop(_=Depends(auth)):
    with monitor_lock:
        stop_monitor()
    return {"running": False}


@app.get("/api/recordings")
def list_recordings(_=Depends(auth)):
    names = sorted((f for f in os.listdir(RECORDINGS) if f.endswith(".jsonl.gz")), reverse=True) if os.path.isdir(RECORDINGS) else []
    return [{"name": f, "mb": round(os.path.getsize(os.path.join(RECORDINGS, f)) / 1e6, 2)} for f in names]


def recording_path(name):
    if not re.match(r"^[A-Za-z0-9_-]{1,80}\.jsonl\.gz$", name) or not os.path.exists(os.path.join(RECORDINGS, name)):
        raise HTTPException(404, "no such recording")
    return os.path.join(RECORDINGS, name)


@app.get("/api/recordings/{name}")
def get_recording(name: str, _=Depends(auth)):
    return FileResponse(recording_path(name), filename=name, media_type="application/gzip")


@app.delete("/api/recordings/{name}")
def delete_recording(name: str, _=Depends(auth)):
    path = recording_path(name)
    if monitor_running():
        raise HTTPException(409, "stop the monitor first")
    os.remove(path)
    return {"deleted": name}
