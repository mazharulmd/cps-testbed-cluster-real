"""Where PMU data can come from (C1, C2). Every source gives Frames in per unit:

    simulated  a power flow of the testbed's grid with load changes and measurement noise
    recorded   a recording made with the monitor (C5)
    software   a C37.118 stream from the software PMU on this computer (C4)
    live       the lab's PMUs: NOT CONNECTED. The adapter is the one of `software`, but it refuses
               every address that is not this computer until the lab decides otherwise.

A source has `registry`, and `async def run(deliver)` that calls deliver(frame) for each frame
until it is cancelled or the data end."""
import asyncio
import gzip
import ipaddress
import json
import time

import numpy as np

from . import c37118
from .frame import Frame, Quality
from .registry import Registry

SOURCES = {
    "simulated": {"name": "Simulated", "available": True, "text": "Phasors from a power flow of the grid, with load changes and noise."},
    "software": {"name": "Software PMU (C37.118)", "available": True, "text": "The same data as a real IEEE C37.118 stream over TCP on this computer."},
    "recorded": {"name": "Recorded", "available": True, "text": "Plays back a recording at its own speed, or faster."},
    "live": {"name": "Live lab PMU", "available": False, "text": "Not connected. Needs the lab's PMU addresses and a decision to connect them; monitoring only."},
}


class NotConnected(RuntimeError):
    pass


def only_this_computer(host):
    """Raise unless the address is a loopback address. Names are not looked up, except localhost."""
    try:
        ok = host == "localhost" or ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        ok = False
    if not ok:
        raise NotConnected(f"{host} is not this computer: live PMUs are not connected in this version")


async def sleep_until(end):
    await asyncio.sleep(max(0.0, end - time.time()))


class Simulated:
    """Steady state of a grid that follows slowly changing loads. The frequency wanders a little,
    so the angles turn like those of real PMUs."""

    def __init__(self, registry, topology, seed=1, noise=0.001, disturbance=None):
        from cpslib.network import Network
        from cpslib.pmu import PmuLayout
        self.registry, self.net = registry, Network(topology)
        self.layout = PmuLayout(self.net, [p.bus for p in registry.pmus])
        self.rng, self.noise, self.disturbance = np.random.default_rng(seed), noise, disturbance
        self.rows = [channel_map(self.layout, p, pmu) for p, pmu in enumerate(registry.pmus)]
        self.pd, self.qd = (np.array([b[k] for b in self.net.buses], float) for k in ("pd", "qd"))
        self.angle, self.V, self.f, self.last_solve = 0.0, None, float(registry.nominal_hz), None

    def frames_at(self, t, elapsed):
        """All PMUs' frames for one moment; elapsed = seconds since the start."""
        if self.V is None or elapsed - self.last_solve >= 0.5:
            level = 1 + 0.02 * np.sin(2 * np.pi * elapsed / 40)
            V, _, ok = self.net.solve_pf(self.pd * level, self.qd * level)
            self.V, self.last_solve = (V if ok else self.V), elapsed
        nominal = self.registry.nominal_hz
        f = nominal + 0.01 * np.sin(2 * np.pi * elapsed / 25)
        rocof = 0.01 * 2 * np.pi / 25 * np.cos(2 * np.pi * elapsed / 25)
        self.angle += 2 * np.pi * (f - nominal) / self.registry.rate
        z = self.layout.H @ (self.V * np.exp(1j * self.angle))
        g = self.rng.standard_normal((2, len(z)))
        z = z * (1 + self.noise * g[0]) * np.exp(1j * self.noise * g[1])
        out = []
        for p, pmu in enumerate(self.registry.pmus):
            ph = {name: complex(z[self.layout.row[(p, c)]]) for name, c in self.rows[p].items()}
            out.append(Frame(pmu.id, t, ph, f + 0.0005 * self.rng.standard_normal(), rocof, Quality()))
        return out

    async def run(self, deliver):
        rate = self.registry.rate
        k0 = int(np.ceil(time.time() * rate))
        k = k0
        while True:
            t = k / rate                    # frames at round times, as the standard wants
            await sleep_until(t)
            for f in self.frames_at(t, (k - k0) / rate):
                deliver(f)
            k = max(k + 1, int(np.floor(time.time() * rate)))      # after a stall go on with the present


def channel_map(layout, p, pmu):
    """{registry channel name: channel index of the grid model} for one PMU."""
    net, free = layout.net, {}
    for c, (kind, br, end) in enumerate(layout.pmus[p]["channels"]):
        far = None if kind == "V" else net.bus_ids[net.t[br] if end == "from" else net.f[br]]
        free.setdefault((kind, far), []).append(c)
    out = {}
    for ch in pmu.channels:
        if not free.get((ch.kind, ch.to)):
            raise ValueError(f"PMU {pmu.id}, channel {ch.name}: the grid has no "
                             + ("second voltage" if ch.kind == "V" else f"(further) line {pmu.bus}-{ch.to}"))
        out[ch.name] = free[(ch.kind, ch.to)].pop(0)
    return out


class C37118Client:
    """Receives C37.118 streams over TCP, one connection per PMU. It sends only the protocol's own
    commands: send your configuration, start and stop the data."""

    def __init__(self, registry, note=print):
        self.registry, self.note = registry, note
        for p in registry.pmus:
            if not p.address:
                raise ValueError(f"PMU {p.id} has no address")
            only_this_computer(p.address.rsplit(":", 1)[0])

    async def _pmu(self, pmu, deliver):
        host, port = pmu.address.rsplit(":", 1)
        host, wait = host.strip("[]"), 0.5
        while True:
            writer = None
            try:
                only_this_computer(host)
                reader, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port), limit=1 << 17), 5)
                writer.write(c37118.command(pmu.id, c37118.STOP, time.time()))
                writer.write(c37118.command(pmu.id, c37118.SEND_CFG2, time.time()))
                await writer.drain()
                cfg = None
                while cfg is None:
                    raw = await asyncio.wait_for(c37118.read_frame(reader), 5)
                    if raw[1] >> 4 & 7 == c37118.CFG2:
                        cfg = c37118.parse_config(raw)
                names = {n for s in cfg.stations if s.id == pmu.id for n in s.phasors}
                missing = [c.name for c in pmu.channels if c.name not in names]
                if missing:
                    self.note(f"PMU {pmu.id} does not send {', '.join(missing)}; it sends {', '.join(sorted(names)) or 'nothing with this ID'}")
                writer.write(c37118.command(pmu.id, c37118.START, time.time()))
                await writer.drain()
                self.note(f"PMU {pmu.id} connected: {len(names)} phasors, {cfg.rate:g} frames/s")
                wait = 0.5
                while True:
                    raw = await asyncio.wait_for(c37118.read_frame(reader), 5)
                    kind = raw[1] >> 4 & 7
                    if kind == c37118.CFG2:
                        cfg = c37118.parse_config(raw)
                    elif kind == c37118.DATA:
                        for f in c37118.parse_data(raw, cfg):
                            if f.pmu == pmu.id:
                                deliver(pmu.scaled(f))
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, c37118.FrameError) as e:
                self.note(f"PMU {pmu.id}: {str(e) or 'connection lost'}; next try in {wait:g} s")
            finally:
                if writer:
                    writer.close()
            await asyncio.sleep(wait)
            wait = min(wait * 2, 30)

    async def run(self, deliver):
        await asyncio.gather(*(self._pmu(p, deliver) for p in self.registry.pmus))


# ---- recordings: gzip text, one JSON object per line; the first line holds the registry (C5)
class Recorder:
    def __init__(self, path, registry, note=""):
        self.path, self.count, self.first, self.last = path, 0, None, None
        self.fh = gzip.open(path, "wt", compresslevel=4)
        self.fh.write(json.dumps({"format": "cps-pmu-1", "note": note, "registry": registry.model_dump(exclude_none=True)}) + "\n")

    def add(self, frame):
        self.fh.write(json.dumps(frame.to_json(), separators=(",", ":")) + "\n")
        self.first = frame.t if self.first is None else self.first
        self.last, self.count = frame.t, self.count + 1

    def close(self):
        self.fh.close()


def read_recording(path):
    """(registry, iterator of frames). A recording cut off by a crash gives the frames it has."""
    fh = gzip.open(path, "rt")
    try:
        head = json.loads(fh.readline())
        if head.get("format") != "cps-pmu-1":
            raise ValueError
        registry = Registry(**head["registry"])
    except (OSError, EOFError, ValueError, KeyError, AttributeError):
        fh.close()
        raise ValueError("this is not a PMU recording")

    def frames():
        with fh:
            try:
                for line in fh:
                    yield Frame.from_json(json.loads(line))
            except (EOFError, OSError, ValueError, KeyError):
                return
    return registry, frames()


class Recorded:
    """Playback in real time (speed 1), faster, or as fast as possible (speed 0). The time stamps
    are moved to the present so that delays can be measured as with a live source."""

    def __init__(self, path, speed=1.0, loop=False):
        self.path, self.speed, self.loop = path, speed, loop
        self.registry, frames = read_recording(path)
        frames.close()

    async def run(self, deliver):
        while True:
            start, first, n = time.time(), None, 0
            for f in read_recording(self.path)[1]:
                first = f.t if first is None else first
                if self.speed:
                    due = start + (f.t - first) / self.speed
                    if due > time.time() + 0.001:
                        await sleep_until(due)
                    f.t = start + (f.t - first) if self.speed == 1 else f.t
                elif n % 200 == 0:
                    await asyncio.sleep(0)
                n += 1
                deliver(f)
            if not self.loop or not n:
                return
