"""Experiment API on a made-up run folder; no simulation is started. Needs fastapi and httpx."""
import importlib
import io
import json
import sys
import time
import zipfile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient

RUN = "20260101_000000_demo"


@pytest.fixture
def api(tmp_path, monkeypatch, repo_root):
    runs = tmp_path / "runs"
    d = runs / RUN
    d.mkdir(parents=True)
    for name, value in (("CPS_RESULTS", runs), ("CPS_GRIDS", tmp_path / "grids"), ("CPS_SHARED", tmp_path)):
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("CPS_WEB_PASSWORD", raising=False)
    monkeypatch.delenv("CPS_CLUSTER_CONFIG", raising=False)
    sys.modules.pop("app", None)
    app = importlib.import_module("app")
    monkeypatch.setattr(app, "run_job", lambda *a: None)
    args = {"name": "demo", "case": "14", "grid": None, "duration": 2, "mode": "qss", "rate": 1, "loss": 0, "latency": 10, "bdd": "on",
            "control": "on", "placement": 1, "pdc_wait": 20, "seed": 1, "vmin": 0.94, "vmax": 1.08, "event": "avr:2:1.12:1",
            "attack": "none", "attack_start": 3, "attack_end": 8, "grid_step": 1, "out": "/home/someone/runs"}
    write = lambda n, x: (d / n).write_text(x if isinstance(x, str) else json.dumps(x))
    write("meta.json", {"args": args, "target_bus": 2, "pmus": [{"bus": 2}], "attacks": []})
    write("summary.json", {"name": "demo", "case": "IEEE 14-bus", "attack": {"type": "none"},
                           "grid": {"true_violation_time_s": 1, "commands_applied": 0},
                           "control_center": {"complete_sets_pct": 100, "observable_pct": 100, "false_alarm_rate_pct": 0,
                                              "se_mean_abs_err_pu": 1e-4, "sets_with_true_violation_not_seen": 0},
                           "network": {"delivery_ratio": 1}})
    write("grid_truth.csv", "t,v1,v2\n0,1,1\n1,1,1.12\n2,1,1.05\n")
    write("cc_estimates.csv", "t,v1,v2\n1,1,1\n2,1,1.12\n")
    write("cc_log.csv", "t,pmus_received,pmus_expected,observable,J,threshold,first_J,first_threshold,first_alarm,removed_pmus,"
                        "max_v_est,max_v_bus,min_v_est,min_v_bus\n1,1,1,1,1,9,1,9,0,,1.0,1,1.0,1\n2,1,1,1,1,9,1,9,0,,1.12,2,1.0,1\n")
    write("commands_applied.csv", "t_applied,gen_bus,vset,issued_t,delivered_t,reason,id\n1,2,1.12,,,event: AVR setpoint fault,\n")
    write("frames.csv", "k,bus,latency_ms,status,attacked\n1,2,10,delivered,0\n")
    write("grid_steps.csv", "t,solver,solve_ms,gridpack_solve_ms\n1,builtin,1,\n")
    write("grid.log", "a log")
    yield TestClient(app.app), app, d
    sys.modules.pop("app", None)


def test_views_of_a_run(api):
    client, _, _ = api
    get = lambda p: client.get(f"/api/runs/{RUN}/{p}").json()
    assert [i["kind"] for i in get("timeline")["items"]] == ["event", "violation", "recovery"]
    assert [(a["kind"], a["severity"]) for a in get("alarms")["alarms"]] == [("overvoltage", "critical")]
    states = get("states")
    assert states["states"][1]["true"] == [1, 1.12] and states["grid"] == "ieee14"
    drawing = client.get("/api/grids/ieee14/drawing").json()
    assert len(drawing["buses"]) == 14 and len(drawing["lines"]) == 20
    page = client.get(f"/api/runs/{RUN}/report")
    assert page.status_code == 200 and "AVR setpoint fault" in page.text and "<script" not in page.text


def test_acknowledging_an_alarm(api):
    client, _, _ = api
    ident = client.get(f"/api/runs/{RUN}/alarms").json()["alarms"][0]["id"]
    assert client.post(f"/api/runs/{RUN}/alarms/ack", json={"ids": [ident]}).status_code == 200
    assert client.get(f"/api/runs/{RUN}/alarms").json()["alarms"][0]["acknowledged"]


def test_export_has_the_data_but_no_local_paths(api):
    client, _, _ = api
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/runs/{RUN}/export.zip").content))
    names = {n.split("/")[1] for n in z.namelist()}
    assert {"summary.json", "meta.json", "grid_truth.csv"} <= names and "grid.log" not in names
    assert not any(b"/home/" in z.read(n) for n in z.namelist())
    assert client.get(f"/api/runs/{RUN}/files/grid_truth.csv").text.startswith("t,v1")
    assert client.get(f"/api/runs/{RUN}/files/grid.log").status_code == 404
    assert client.get(f"/api/runs/{RUN}/files/..%2F..%2Fx").status_code == 404


def test_labels_rerun_and_delete(api):
    client, app, d = api
    assert client.put(f"/api/runs/{RUN}/labels", json={"tags": ["paper", " paper ", "a"], "note": "x"}).json()["tags"] == ["a", "paper"]
    assert client.get("/api/runs").json()[0]["tags"] == ["a", "paper"]
    job = client.post(f"/api/runs/{RUN}/rerun").json()
    assert job["request"]["case"] == "ieee14" and job["request"]["event"] == "avr:2:1.12:1"
    app.jobs["x"] = {"id": "x", "status": "running", "run_id": RUN}
    assert client.delete(f"/api/runs/{RUN}").status_code == 409 and d.exists()
    app.jobs["x"]["status"] = "done"
    assert client.delete(f"/api/runs/{RUN}").status_code == 200 and not d.exists()
    assert client.delete("/api/runs/..").status_code in (400, 404, 405)


def test_cancel_a_queued_experiment(api):
    client, app, _ = api
    app.jobs["q"] = {"id": "q", "status": "queued", "submitted": 1, "request": {}}
    assert client.post("/api/jobs/q/cancel").json()["status"] == "cancelled"
    assert client.post("/api/jobs/q/cancel").status_code == 409
    assert client.post("/api/jobs/none/cancel").status_code == 404


def test_queue_survives_a_restart(api):
    client, app, d = api
    app.jobs.clear()
    body = {"case": "ieee14", "name": "later", "duration": 2}
    first = client.post("/api/runs", json=body).json()["id"]
    app.jobs[first].update(status="queued")
    app.jobs["r"] = dict(app.jobs[first], id="r", status="running", submitted=1)
    app.job_changed()
    app.jobs.clear()
    app.restore_queue()
    assert app.jobs[first]["status"] in ("queued", "running", "failed") and app.jobs[first]["argv"]
    assert app.jobs["r"]["status"] == "failed" and "restarted" in app.jobs["r"]["error"]


def test_study(api):
    client, app, d = api
    base = {"name": "s", "seeds": 3, "scenario": {"grid": "ieee14", "duration": 2}, "setting": "network.loss", "values": [0, 0.1]}
    r = client.post("/api/studies", json=base)
    assert r.status_code == 200 and r.json()["runs"] == 6
    sid = r.json()["id"]
    path = app.study_path(sid)
    for _ in range(200):                        # the (empty) jobs end in other threads, which note it in this file
        with app.file_lock:
            study = json.load(open(path))
        if not {c["status"] for c in study["cells"]} & {"queued", "running"}:
            break
        time.sleep(0.05)
    assert [c["seed"] for c in study["cells"]] == [1, 2, 3, 1, 2, 3]
    # two finished runs for the first value
    for c, violation in zip(study["cells"][:2], (1.0, 3.0)):
        run_id = f"20260101_00000{c['seed']}_s"
        folder = d.parent / run_id
        folder.mkdir()
        s = json.loads((d / "summary.json").read_text())
        s["grid"]["true_violation_time_s"] = violation
        (folder / "summary.json").write_text(json.dumps(s))
        c.update(run_id=run_id, status="done")
    with app.file_lock:
        app.write_json(path, study)
    rows = client.get(f"/api/studies/{sid}").json()["rows"]
    m = rows[0]["measures"]["violation_s"]
    assert m["mean"] == 2 and m["n"] == 2 and m["ci"] == pytest.approx(12.706, abs=0.01)      # t(1 degree of freedom) * sd / sqrt(2)
    assert rows[1]["measures"]["violation_s"]["mean"] is None


@pytest.mark.parametrize("change, message", [({"setting": "name", "values": ["x"]}, "setting"), ({"values": [2]}, "network.loss"),
                                             ({"seeds": 50, "values": [0, .1, .2, .3, .4]}, "200"), ({"values": []}, "together")])
def test_study_refuses(api, change, message):
    client, _, _ = api
    base = {"name": "s", "seeds": 2, "scenario": {"grid": "ieee14"}, "setting": "network.loss", "values": [0, 0.1]}
    r = client.post("/api/studies", json=dict(base, **change))
    assert r.status_code == 422 and message in r.json()["detail"]


def test_cleanup_keeps_labelled_runs(api):
    client, _, d = api
    assert client.post("/api/storage/cleanup", json={"older_than_days": 0}).json()["runs"] == 1 and d.exists()
    client.put(f"/api/runs/{RUN}/labels", json={"tags": ["keep"]})
    assert client.post("/api/storage/cleanup", json={"older_than_days": 0, "delete": True}).json()["runs"] == 0 and d.exists()
    client.put(f"/api/runs/{RUN}/labels", json={"tags": []})
    assert client.post("/api/storage/cleanup", json={"older_than_days": 0, "delete": True}).json()["runs"] == 1 and not d.exists()


def test_health(api):
    client, _, _ = api
    h = client.get("/api/health").json()
    assert h["memory"]["used"] < h["memory"]["total"] and h["runs"]["count"] == 1 and len(h["services"]) == 2


@pytest.mark.parametrize("env, words", [
    ({}, "everyone who reaches"), ({"CPS_LISTEN": "127.0.0.1"}, "every user of this server"), ({"CPS_LISTEN": "0.0.0.0"}, "everyone on the network"),
    ({"CPS_WEB_PASSWORD": "x" * 8}, "dashboard and its editor have no"), ({"CPS_WEB_PASSWORD": "x" * 8, "NODERED_ADMIN_HASH": "$2a"}, None)])
def test_warning_without_a_password(env, words, monkeypatch):
    import health
    for k in ("CPS_LISTEN", "CPS_WEB_PASSWORD", "NODERED_ADMIN_HASH"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    warning = health.access_warning()
    assert warning is None if words is None else words in warning
    assert "x" * 8 not in str(health.access()) + str(warning)


def test_services_listen_on_this_computer_by_default(repo_root):
    for name in ("cps-api", "cps-nodered"):
        unit = (repo_root / f"install/systemd/{name}.service").read_text()
        assert unit.index("Environment=CPS_LISTEN=127.0.0.1") < unit.index("EnvironmentFile=")       # the file wins
    assert "0.0.0.0" not in (repo_root / "install/systemd/cps-api.service").read_text()


def test_scenario_check_queues_nothing(api):
    client, app, _ = api
    check = lambda text: client.post("/api/scenarios/check", json={"filename": "f", "content": text})
    r = check("name: a\ngrid: ieee39\nmode: dynamic\nevent: {type: gen_trip, bus: 32, t: 2}\ndynamics: {inertia: 0.5}")
    assert r.status_code == 200 and r.json()["scenarios"][0]["dynamics"] == {"inertia": 0.5}
    assert "not a generator bus" in check("grid: ieee39\nmode: dynamic\nevent: {type: gen_trip, bus: 16, t: 2}").json()["detail"]
    assert check("grid: ieee39\ndynamics: {inertia: 0}").status_code == 422
    assert not app.jobs


def test_machine_data_and_dynamics_of_a_run(api):
    client, _, d = api
    m = client.get("/api/grids/ieee39/machines").json()
    assert len(m["machines"]) == 10 and not any(x["typical"] for x in m["machines"])
    assert all(x["typical"] for x in client.get("/api/grids/ieee118/machines").json()["machines"])
    assert client.get(f"/api/runs/{RUN}/dynamics").status_code == 404
    (d / "grid_dynamics.csv").write_text("t,f_g1_1,f_g2_1,angle_g1_1,angle_g2_1,p_g1_1,p_g2_1\n0,60,60,10,0,1,1\n1,59.9,59.9,12,0,1,1\n2,59.8,59.8,11,0,1,1\n")
    r = client.get(f"/api/runs/{RUN}/dynamics").json()
    assert [g["name"] for g in r["generators"]] == ["G1", "G2"] and r["measures"]["f_low"] == 59.8


def test_dashboard_has_guide_and_builder(repo_root):
    nodes = {n["id"]: n for n in json.loads((repo_root / "node-red/flows.json").read_text())}
    pages = sorted((n for n in nodes.values() if n["type"] == "ui-page"), key=lambda n: n["order"])
    assert len({p["order"] for p in pages}) == len(pages) and pages[0]["path"] == "/guide"
    bar = nodes["cps_brand_bar"]["format"]
    assert all(f"/dashboard{p['path']}'" in bar for p in pages)
