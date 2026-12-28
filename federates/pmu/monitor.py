#!/usr/bin/env python3
"""Real-time PMU monitor (C6): aligns the frames of all PMUs by their time stamps, estimates the
grid state when the PMUs see all of it, runs the bad data test and the checks over time, and
writes what it finds to <out>/monitor.json five times a second.

It only monitors. It has no connection to any control and sends nothing but the protocol commands
that start and stop a PMU's data.

    python federates/pmu/monitor.py --source software --registry my-pmus.yaml --out /tmp/monitor"""
import argparse
import asyncio
import json
import os
import signal
import sys
import time
from collections import deque

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "pmu"
    import pmu  # noqa: F401

import numpy as np

from cpslib import alarms, detectors
from cpslib.estimation import StateEstimator
from cpslib.network import Network
from cpslib.pmu import PmuLayout

from . import sources
from .registry import for_grid, parse
from .sources import channel_map


PERSIST = 3       # sets in a row that must fail the bad data test


class Aligner:
    """The data concentrator: collects the frames of one moment, and passes the set on when it is
    complete or `wait` seconds after its first frame."""

    def __init__(self, pmus, rate, wait, release):
        self.expected, self.rate, self.wait, self.release = set(pmus), rate, wait, release
        self.sets, self.done, self.late = {}, -1, 0

    def add(self, frame, now):
        k = round(frame.t * self.rate)
        if k <= self.done:
            self.late += 1
            return False
        first, got = self.sets.setdefault(k, (now, {}))
        got[frame.pmu] = frame
        if len(got) == len(self.expected):
            self._pass(k)
        return True

    def tick(self, now):
        due = [k for k, (first, _) in self.sets.items() if now - first >= self.wait]
        if due:
            self._pass(max(due))

    def _pass(self, upto):
        """Sets leave in the order of their time."""
        for k in sorted(k for k in self.sets if k <= upto):
            _, got = self.sets.pop(k)
            self.done = k
            self.release(k / self.rate, got)


class Monitor:
    def __init__(self, registry, topology=None, wait=0.1, noise=0.001, vmin=0.94, vmax=1.08, window=60, name=""):
        self.r, self.name, self.vmin, self.vmax = registry, name, vmin, vmax
        self.align = Aligner([p.id for p in registry.pmus], registry.rate, wait, self._set)
        self.stat = {p.id: {"frames": 0, "missing": 0, "bad": 0, "last": None, "delay": None, "arrived": None} for p in registry.pmus}
        keep = max(1, registry.rate // 5)                       # five points a second for the charts
        self.keep, self.sets, self.complete = keep, 0, 0
        self.series = {p.id: deque(maxlen=window * 5 + 5) for p in registry.pmus}
        self.grid = deque(maxlen=window * 5 + 5)
        self.recent = deque(maxlen=registry.rate * 600)          # ten minutes of alarms
        self.notes, self.estimate, self.t0, self.started = deque(maxlen=30), None, None, time.time()
        self.se = self.checks = None
        self.over = 0
        if topology:
            net = Network(topology)
            self.layout = PmuLayout(net, [p.bus for p in registry.pmus])
            self.rows = {p.id: (k, channel_map(self.layout, k, p)) for k, p in enumerate(registry.pmus)}
            self.se = StateEstimator(self.layout, sigma=noise)
            self.checks = detectors.TimeChecks(self.layout, {g["bus"] for g in net.gens if g["status"]}, registry.rate)

    def note(self, text):
        self.notes.append({"t": round(time.time(), 1), "text": text})
        print("[MONITOR] " + text, flush=True)

    def deliver(self, frame):
        now, s = time.time(), self.stat.get(frame.pmu)
        if s is None:
            return
        s.update(delay=now - frame.t, arrived=now, last=frame)
        s["frames"] += 1
        s["bad"] += not frame.quality.usable
        self.align.add(frame, now)

    def _set(self, t, got):
        self.t0 = t if self.t0 is None else self.t0
        self.sets += 1
        self.complete += len(got) == len(self.stat)
        for i, s in self.stat.items():
            s["missing"] += i not in got
        good = {i: f for i, f in got.items() if f.quality.usable}
        entry = {"t": round(t - self.t0, 4), "complete": len(got) / len(self.stat), "alarm": 0, "removed": []}
        if self.se:
            entry.update(self._estimate(good))
        self.recent.append(entry)
        if self.sets % self.keep == 0:
            ref = next((f.phasors[v] for p in self.r.pmus if (f := good.get(p.id)) and (v := p.voltage()) in f.phasors), None)
            for p in self.r.pmus:
                f, v = good.get(p.id), p.voltage()
                u = f.phasors.get(v) if f else None
                turn = None if u is None or ref is None else round(float(np.degrees(np.angle(u / ref))), 3)
                self.series[p.id].append([entry["t"], None if u is None else round(abs(u), 5), turn, None if f is None or f.freq is None else round(f.freq, 5)])
            if self.se:
                self.grid.append([entry["t"], entry.get("J"), entry.get("thr"), entry.get("max_v"), entry.get("min_v"), round(entry["complete"], 3)])

    def _estimate(self, good):
        meas, frames = {}, {}
        for i, f in good.items():
            p, chans = self.rows[i]
            row = [[0.0, 0.0] for _ in self.layout.pmus[p]["channels"]]
            for name, c in chans.items():
                if name in f.phasors:
                    meas[(p, c)] = f.phasors[name]
                    row[c] = [f.phasors[name].real, f.phasors[name].imag]
            frames[p] = row
        r = self.se.estimate_with_bdd(meas)
        if r["first_observable"] and not r["observable"]:       # without the suspicious PMU too little is left
            r = dict(self.se.estimate(meas), **{k: r[k] for k in ("removed_pmus", "first_J", "first_alarm", "first_threshold", "first_observable")})
        found = self.checks.update(frames, {}, r["V"], r["observable"])
        if not r["observable"]:
            self.estimate = {"observable": False, "m": r["m"]}
            return {"obs": 0}
        # the test alone is wrong in 1 % of the sets, many times a minute; real bad data stays
        self.over = self.over + 1 if r["first_alarm"] else 0
        bad = self.over >= PERSIST
        vm, ids = np.abs(r["V"]), self.layout.net.bus_ids
        hi, lo = int(vm.argmax()), int(vm.argmin())
        out = {"obs": 1, "alarm": int(bad), "J": round(float(r["first_J"]), 2), "thr": round(float(r["first_threshold"]), 2),
               "removed": [self.layout.pmus[p]["bus"] for p in r["removed_pmus"]] if bad else [], "max_v": round(float(vm[hi]), 5), "max_bus": ids[hi],
               "min_v": round(float(vm[lo]), 5), "min_bus": ids[lo], "checks": {n: [round(s, 2), b] for n, (s, b) in found.items()}}
        self.estimate = dict(out, observable=True, m=r["m"], v=[round(float(x), 5) for x in vm], buses=ids)
        return out

    def state(self, done=False):
        now, pmus = time.time(), []
        for p in self.r.pmus:
            s, v = self.stat[p.id], p.voltage()
            f = s["last"]
            ok = bool(f) and (done or now - s["arrived"] < max(1.0, 5 / self.r.rate))
            pmus.append({"id": p.id, "name": p.name, "bus": p.bus, "address": p.address, "receiving": ok, "frames": s["frames"], "missing": s["missing"], "bad": s["bad"],
                         "delay_ms": None if s["delay"] is None else round(1000 * s["delay"], 1),
                         "valid": f.quality.valid if f else None, "synced": f.quality.synced if f else None,
                         "freq": f.freq if f else None, "rocof": f.rocof if f else None,
                         "v": round(abs(f.phasors[v]), 5) if f and v in f.phasors else None, "series": list(self.series[p.id])})
        found = alarms.from_sets([s for s in self.recent], self.vmin, self.vmax) if self.se else []
        for a in found:
            a["text"] = a["text"].replace(", control on hold", "").replace(" removed", " suspected")
        return {"name": self.name, "running": not done, "t": round(now, 2), "since": round(now - self.started, 1), "rate": self.r.rate, "nominal_hz": self.r.nominal_hz,
                "grid": self.r.grid, "vmin": self.vmin, "vmax": self.vmax, "sets": self.sets, "complete": self.complete, "late": self.align.late,
                "pmus": pmus, "estimate": self.estimate, "grid_series": list(self.grid), "alarms": found[-100:], "notes": list(self.notes)}


async def monitor(source, mon, out=None, recorder=None, duration=None):
    def deliver(frame):
        if recorder:
            recorder.add(frame)
        mon.deliver(frame)

    def write(done=False):
        if out:
            state = mon.state(done)
            state["recording"] = None if not recorder else {"file": os.path.basename(recorder.path), "frames": recorder.count}
            path = os.path.join(out, "monitor.json")
            with open(path + ".tmp", "w") as fh:
                json.dump(state, fh)
            os.replace(path + ".tmp", path)

    async def clock():
        n = 0
        while True:
            await asyncio.sleep(0.02)
            mon.align.tick(time.time())
            n += 1
            if n % 10 == 0:
                write()

    task, ticking = asyncio.create_task(source.run(deliver)), asyncio.create_task(clock())
    try:
        await asyncio.wait({task, ticking}, timeout=duration, return_when=asyncio.FIRST_COMPLETED)
        for x in (task, ticking):
            if x.done() and x.exception():
                raise x.exception()
    except asyncio.CancelledError:
        pass
    finally:
        for x in (task, ticking):
            x.cancel()
        await asyncio.gather(task, ticking, return_exceptions=True)
        mon.align.tick(float("inf"))
        write(True)
        if recorder:
            recorder.close()


def main():
    from cpslib import grids
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--source", choices=list(sources.SOURCES), default="simulated")
    a.add_argument("--registry", help="PMU registry (YAML); default: the PMUs of --grid")
    a.add_argument("--grid", default="ieee14", help="grid when no registry is given")
    a.add_argument("--file", help="recorded: the recording to play")
    a.add_argument("--speed", type=float, default=1.0, help="recorded: 1 = real time, 0 = as fast as possible")
    a.add_argument("--loop", action="store_true", help="recorded: start again at the end")
    a.add_argument("--wait", type=float, default=100, help="longest wait for the slowest PMU (ms)")
    a.add_argument("--duration", type=float, help="stop after so many seconds")
    a.add_argument("--record", help="write everything received to this file (.jsonl.gz)")
    a.add_argument("--out", help="folder for monitor.json")
    args = a.parse_args()
    if not sources.SOURCES[args.source]["available"]:
        a.exit(2, f"[MONITOR] {sources.SOURCES[args.source]['name']}: {sources.SOURCES[args.source]['text']}\n")
    topo = lambda grid: json.load(open(os.path.join(grids.grid_dir(grid), "topology.json")))
    try:
        if args.source == "recorded":
            if not args.file:
                a.error("--source recorded needs --file")
            source = sources.Recorded(args.file, args.speed, args.loop)
            registry = source.registry
        else:
            registry = parse(open(args.registry).read()) if args.registry else for_grid(args.grid, topo(args.grid))
        topology = topo(registry.grid) if registry.grid else None
        mon = Monitor(registry, topology, wait=args.wait / 1000, name=sources.SOURCES[args.source]["name"])
        if args.source == "simulated":
            if not topology:
                raise ValueError("the simulated source needs a registry with a grid")
            source = sources.Simulated(registry, topology)
        elif args.source == "software":
            source = sources.C37118Client(registry, mon.note)
    except (OSError, ValueError, grids.GridError, sources.NotConnected) as e:
        a.exit(2, f"[MONITOR] {e}\n")
    if args.out:
        os.makedirs(args.out, exist_ok=True)
    recorder = sources.Recorder(args.record, registry, note=args.source) if args.record else None

    async def run():
        loop, me = asyncio.get_running_loop(), asyncio.current_task()
        for s in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(s, me.cancel)
        await monitor(source, mon, args.out, recorder, args.duration)
    asyncio.run(run())
    print(f"[MONITOR] {mon.sets} sets, {mon.complete} complete, {mon.align.late} late frames", flush=True)


if __name__ == "__main__":
    main()
