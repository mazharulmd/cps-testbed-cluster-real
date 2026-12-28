"""PMU sources: C37.118 frames, registry, recordings, alignment and the monitor. Network only on 127.0.0.1."""
import asyncio
import json
import math
import re
import struct

import numpy as np
import pytest

from pmu import c37118, registry as reg, sources
from pmu.frame import Frame, Quality
from pmu.monitor import Aligner, Monitor
from pmu.software_pmu import serve


@pytest.fixture(scope="module")
def topology(repo_root):
    return json.loads((repo_root / "cases/ieee14/topology.json").read_text())


@pytest.fixture
def registry(topology):
    return reg.for_grid("ieee14", topology)


def config(integer=False, polar=False, hz=60):
    unit = 0.0003
    return c37118.Config(7, [c37118.Station("STATION A", 7, ["VA", "I1"], ["V", "I"], phasor_float=not integer, polar=polar,
                                            freq_float=not integer, units=[unit, unit], nominal_hz=hz)], 25 if hz == 50 else 30)


def test_checksum():
    assert c37118.crc(b"123456789") == c37118._crc(b"123456789") == 0x29B1        # the published check value


@pytest.mark.parametrize("integer", [False, True])
@pytest.mark.parametrize("polar", [False, True])
@pytest.mark.parametrize("hz", [50, 60])
def test_frames_survive_the_round_trip(integer, polar, hz):
    cfg = config(integer, polar, hz)
    back = c37118.parse_config(c37118.config_frame(cfg, 1700000000.0))
    assert back.rate == cfg.rate and back.stations[0].phasors == ["VA", "I1"] and back.stations[0].kinds == ["V", "I"]
    assert back.stations[0].nominal_hz == hz and back.stations[0].units == pytest.approx([0.0003, 0.0003])
    f = Frame(7, 1700000000.4, {"VA": 1.02 * np.exp(-2.1j), "I1": -0.4 + 0.3j}, hz - 0.03, 0.12, Quality(True, False, 1e-6))
    g, = c37118.parse_data(c37118.data_frame(cfg, [f]), back)
    assert g.t == pytest.approx(f.t, abs=1e-6) and g.pmu == 7
    for name in f.phasors:
        assert abs(g.phasors[name] - f.phasors[name]) < (4e-4 if integer else 1e-6)
    assert g.freq == pytest.approx(f.freq, abs=1e-3) and g.rocof == pytest.approx(0.12, abs=0.01)
    assert g.quality == f.quality and not g.quality.usable


def test_damaged_frames_are_refused():
    cfg = config()
    raw = c37118.data_frame(cfg, [Frame(7, 1.0, {"VA": 1 + 0j, "I1": 0j}, 60.0, 0.0)])
    for bad in (raw[:-1], raw[:20] + bytes([raw[20] ^ 1]) + raw[21:], b"\x00" + raw[1:], b"", raw + b"x"):
        with pytest.raises(c37118.FrameError):
            c37118.parse_data(bad, cfg)
    body = c37118.config_frame(cfg, 1.0)[14:-2]
    with pytest.raises(c37118.FrameError):                  # valid checksum, but cut short
        c37118.parse_config(c37118._wrap(c37118.CFG2, 7, 1.0, body[:40]))
    nan = c37118.data_frame(cfg, [Frame(7, 1.0, {"VA": complex(math.nan, 0), "I1": 0j}, 60.0, 0.0)])
    assert not c37118.parse_data(nan, cfg)[0].quality.valid


@pytest.mark.parametrize("fmt", [(False, False), (True, False), (True, True), (False, True)])
def test_agrees_with_an_independent_implementation(fmt, monkeypatch):
    """pypmu (package synchrophasor), if it is installed."""
    import collections, collections.abc
    monkeypatch.setattr(collections, "Sequence", collections.abc.Sequence, raising=False)     # it predates Python 3.10
    other = pytest.importorskip("synchrophasor.frame")
    is_float, is_polar = fmt
    unit = 0.0003
    theirs = other.ConfigFrame2(7, 1000000, 1, "STATION A", 7, (is_polar, is_float, True, is_float), 2, 0, 0, ["VA", "I1"],
                                [(30, "v"), (30, "i")], [], [], 60, 0, 30)
    cfg = c37118.parse_config(bytes(theirs.convert2bytes()))
    s = cfg.stations[0]
    assert (s.name, s.id, s.phasors, s.kinds, cfg.rate) == ("STATION A", 7, ["VA", "I1"], ["V", "I"], 30)
    assert (s.phasor_float, s.polar, s.freq_float) == (is_float, is_polar, is_float) and s.units == pytest.approx([unit, unit])
    mine = config(not is_float, is_polar)
    sent = Frame(7, 1700000000.5, {"VA": 1.02 * np.exp(0.7j), "I1": -0.4 + 0.3j}, 60.02 if not is_float else 0.02, 0.0)      # it reads float FREQ as a deviation, the standard as Hz
    read = other.CommonFrame.convert2frame(c37118.data_frame(mine, [sent]), other.CommonFrame.convert2frame(c37118.config_frame(mine, 1.0)))
    for (size, angle), name in zip(read.get_phasors(convert2polar=False), ("VA", "I1")):       # always polar
        if is_polar and not is_float:
            angle *= 1e-4 / unit                         # it scales integer angles like magnitudes
        assert abs(size * np.exp(1j * angle) - sent.phasors[name]) < 5e-4


def test_registry(registry, topology, repo_root):
    again = reg.parse(reg.dump(registry))
    assert again == registry
    assert reg.parse((repo_root / "config/pmus.example.yaml").read_text()) == registry


@pytest.mark.parametrize("change, message", [
    (lambda d: d["pmus"][1].update(id=d["pmus"][0]["id"]), "more than one"), (lambda d: d.update(rate=25), "not a rate for 60 Hz"),
    (lambda d: d["pmus"][0]["channels"][0].update(scale=0), "scale"), (lambda d: d["pmus"][0]["channels"][1].pop("to"), "far end"),
    (lambda d: d["pmus"][0].update(address="nowhere"), "address"), (lambda d: d.update(typo=1), "typo")])
def test_registry_mistakes(change, message, registry):
    import yaml
    d = yaml.safe_load(reg.dump(registry))
    change(d)
    with pytest.raises(ValueError, match=message):
        reg.parse(yaml.safe_dump(d))


def test_registry_channel_that_the_grid_does_not_have(registry, topology):
    registry.pmus[0].channels[1].to = 14
    with pytest.raises(ValueError, match="no .*line"):
        Monitor(registry, topology)


@pytest.mark.parametrize("host", ["192.168.1.50", "10.0.0.1", "0.0.0.0", "pmu.lab", "8.8.8.8"])
def test_only_this_computer(host, registry):
    registry.pmus[0].address = f"{host}:4712"
    with pytest.raises(sources.NotConnected):
        sources.C37118Client(registry)
    with pytest.raises(sources.NotConnected):
        asyncio.run(serve(registry, {}))
    assert not sources.SOURCES["live"]["available"]


def test_scaling(registry):
    p = registry.pmus[0]
    p.channels[0].scale = 1 / 132790.6
    f = p.scaled(Frame(p.id, 0.0, {"V2": 135446.4 + 0j, "other": 1j}))
    assert f.phasors == {"V2": pytest.approx(1.02, abs=1e-5)}


def test_alignment():
    out = []
    a = Aligner([1, 2], 10, 0.05, lambda t, got: out.append((round(t, 2), sorted(got))))
    a.add(Frame(1, 0.1, {}), 0.0); a.add(Frame(2, 0.1, {}), 0.01)
    a.add(Frame(1, 0.2, {}), 0.1); a.add(Frame(1, 0.3, {}), 0.12)
    a.add(Frame(2, 0.3, {}), 0.13)                       # completes 0.3; 0.2 has to go first
    assert out == [(0.1, [1, 2]), (0.2, [1]), (0.3, [1, 2])]
    assert not a.add(Frame(2, 0.2, {}), 0.14) and a.late == 1
    a.add(Frame(2, 0.4, {}), 0.2); a.tick(0.24); assert len(out) == 3
    a.tick(0.26); assert out[-1] == (0.4, [2])


def feed(mon, sim, seconds, change=lambda k, f: f):
    rate = mon.r.rate
    for k in range(int(seconds * rate)):
        for f in sim.frames_at(1000 + k / rate, k / rate):
            f = change(k, f)
            if f:
                mon.deliver(f)


def test_monitor_estimates_and_finds_a_stuck_pmu(registry, topology):
    mon, sim, kept = Monitor(registry, topology), sources.Simulated(registry, topology), {}
    def stuck(k, f):
        if f.pmu == 7 and k >= 90:
            return Frame(7, f.t, kept[7], f.freq, f.rocof)
        kept[f.pmu] = f.phasors
        return f
    feed(mon, sim, 4, stuck)
    s = mon.state(True)
    assert s["sets"] == s["complete"] == 120 and s["estimate"]["observable"]
    v, _, _ = mon.layout.net.solve_pf()
    assert np.abs(np.array(s["estimate"]["v"]) - np.abs(v)).max() < 0.02
    assert "repeated" in {a["kind"] for a in s["alarms"]}


def test_monitor_bad_data(registry, topology):
    """No alarm in a quiet minute; one, with the right PMU, when a voltage is 5 % too high."""
    mon = Monitor(registry, topology)
    feed(mon, sources.Simulated(registry, topology), 60)
    assert not [a for a in mon.state(True)["alarms"] if a["kind"] not in ("overvoltage", "undervoltage")]
    # the PMU at fault can be named only if every bus is seen twice (redundant placement)
    registry = reg.for_grid("ieee14", topology, placement=2)
    mon = Monitor(registry, topology)
    def high(k, f):
        if f.pmu == 7 and k >= 30:
            f.phasors["V7"] *= 1.05
        return f
    feed(mon, sources.Simulated(registry, topology), 2, high)
    a, = [a for a in mon.state(True)["alarms"] if a["kind"] == "bad_data"]
    assert "PMU 7" in a["text"] and a["t"] == pytest.approx(1 + 2 / 30, abs=0.01)


def test_monitor_does_not_use_frames_without_time(registry, topology):
    mon, sim = Monitor(registry, topology), sources.Simulated(registry, topology)
    def bad(k, f):
        f.quality = Quality(True, f.pmu != 2, 0.0)
        return f
    feed(mon, sim, 1, bad)
    s = mon.state(True)
    assert not s["estimate"]["observable"] and s["pmus"][0]["bad"] == 30


def test_recording(registry, topology, tmp_path):
    sim, path = sources.Simulated(registry, topology), str(tmp_path / "a.jsonl.gz")
    rec, sent = sources.Recorder(path, registry), []
    for k in range(20):
        for f in sim.frames_at(k / 30, k / 30):
            rec.add(f); sent.append(f)
    rec.close()
    got = []
    asyncio.run(sources.Recorded(path, speed=0).run(got.append))
    assert [f.to_json() for f in got] == [f.to_json() for f in sent] and sources.Recorded(path).registry == registry
    raw = open(path, "rb").read()
    open(path, "wb").write(raw[:-200])                   # the computer went off
    assert 0 < len(list(sources.read_recording(path)[1])) < len(sent)
    open(path, "wb").write(b"no recording")
    with pytest.raises(ValueError, match="not a PMU recording"):
        sources.read_recording(path)


@pytest.mark.parametrize("integer, polar", [(False, False), (True, True)])
def test_software_pmu_over_tcp(integer, polar, registry, topology):
    import socket
    held = [socket.socket() for _ in registry.pmus]
    for s, p in zip(held, registry.pmus):
        s.bind(("127.0.0.1", 0)); p.address = f"127.0.0.1:{s.getsockname()[1]}"
    for s in held:
        s.close()
    mon, notes = Monitor(registry, topology, noise=0.0011), []

    async def both():
        ready = asyncio.Event()
        server = asyncio.create_task(serve(registry, topology, integer, polar, ready=ready.set))
        await asyncio.wait_for(ready.wait(), 5)
        client = asyncio.create_task(sources.C37118Client(registry, notes.append).run(mon.deliver))
        await asyncio.sleep(1.5)
        for t in (client, server):
            t.cancel()
        await asyncio.gather(client, server, return_exceptions=True)
    asyncio.run(both())
    s = mon.state(True)
    assert sum("connected" in n for n in notes) == 4 and s["complete"] >= 25
    assert s["estimate"]["observable"] and s["estimate"]["J"] < 40 and abs(s["pmus"][0]["freq"] - 60) < 0.05


def test_monitor_api(tmp_path, monkeypatch, repo_root):
    pytest.importorskip("fastapi"); pytest.importorskip("httpx")
    import importlib, sys, time
    from fastapi.testclient import TestClient
    for name, value in (("CPS_RESULTS", tmp_path / "runs"), ("CPS_GRIDS", tmp_path / "grids"), ("CPS_SHARED", tmp_path)):
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("CPS_WEB_PASSWORD", raising=False); monkeypatch.delenv("CPS_CLUSTER_CONFIG", raising=False)
    sys.modules.pop("app", None)
    app = importlib.import_module("app")
    client = TestClient(app.app)
    try:
        assert client.post("/api/monitor/start", json={"source": "live"}).status_code == 409
        text = re.sub(r"127\.0\.0\.1", "192.168.0.9", client.get("/api/monitor/registry").text)
        r = client.post("/api/monitor/start", json={"source": "software", "registry": text})
        assert r.status_code == 422 and "not connected" in r.json()["detail"]
        assert client.post("/api/monitor/start", json={"source": "simulated", "record": True}).status_code == 200
        end = time.time() + 15
        while time.time() < end and ((client.get("/api/monitor").json()["state"] or {}).get("sets") or 0) < 20:
            time.sleep(0.2)
        s = client.get("/api/monitor?pmu=7").json()
        assert s["running"] and s["state"]["sets"] >= 20 and s["state"]["shown"] == 7
        assert [p["id"] for p in s["state"]["pmus"] if "series" in p] == [7]
        client.post("/api/monitor/stop")
        assert not client.get("/api/monitor").json()["running"]
        name = client.get("/api/recordings").json()[0]["name"]
        assert client.get(f"/api/recordings/{name}").status_code == 200
        assert client.get("/api/recordings/..%2F..%2Fx").status_code == 404
        assert client.delete(f"/api/recordings/{name}").status_code == 200
    finally:
        app.stop_monitor()
        sys.modules.pop("app", None)
