"""Checks over time, next to the chi-square test on single PMU sets.

The chi-square test asks whether the measurements of one moment agree with each other. A stealthy
attack, a replay of old frames or a slowly drifting GPS clock can pass it. Three further checks:

  power     The estimated voltages imply a power at every bus. At buses without a generator that
            is the load, which changes little from one moment to the next (and is zero at buses
            without one). A falsified voltage or angle implies a power that no load would take.
  repeated  Measurement noise never repeats: a PMU frame equal to an earlier one is a copy.
  breaker   A line reported open must carry no current.

The checks only report; they do not change the estimate or stop the control. A real sudden change
of load, or an outage no PMU reports, also raises the power check: it says that something is
wrong with the load picture, not that it must be an attack.
"""
from collections import deque

import numpy as np

NAMES = {"power": "Power at the buses", "repeated": "Repeated PMU frames", "breaker": "Breaker status and current"}
MEANING = {"power": "Implausible change of load: a real load change, or falsified measurements",
           "repeated": "PMU frames repeat earlier ones: replayed or frozen data",
           "breaker": "A line reported open carries current: false breaker status"}


def from_row(row):
    """A row of cc_checks.csv -> {check: [score, bus]}."""
    return {n: [float(row[n]), int(row[n + "_bus"]) if row[n + "_bus"] else None] for n in NAMES}


class TimeChecks:
    def __init__(self, layout, gen_buses, rate, *, learn_s=1.0, tolerance=0.2, floor=0.02, sigmas=6.0, hold=5, memory_s=60):
        self.L, self.net = layout, layout.net
        self.watch = np.array([i for i, b in enumerate(self.net.bus_ids) if b not in gen_buses], int)
        self.learn = max(10, int(round(learn_s * rate)))
        self.tolerance, self.floor, self.sigmas, self.hold = tolerance, floor, sigmas, hold
        self.samples = []
        self.ref = self.admittance = self.spread = None
        self.over = np.zeros(len(self.watch), int)      # consecutive sets above the limit, per bus
        self.seen = [deque(maxlen=int(memory_s * rate)) for _ in layout.pmus]
        self.known = [set() for _ in layout.pmus]
        self.rated = {}                                  # usual current per channel

    def _power(self, V, usable, open_branches):
        """Largest deviation relative to its limit, and the bus."""
        if not usable or np.abs(V).min() < 0.7:         # incomplete picture, or a fault: loads mean nothing
            self.over[:] = 0
            return 0.0, None
        I = self.net.Ybus @ V
        for br in open_branches:                         # reported by the breakers: no current there
            I[self.net.f[br]] -= (self.net.Yf[br] @ V)[0]
            I[self.net.t[br]] -= (self.net.Yt[br] @ V)[0]
        S = (V * np.conj(I))[self.watch]
        v2 = np.abs(V[self.watch]) ** 2
        if self.ref is None:
            self.samples.append(S)
            if len(self.samples) >= self.learn:
                z = np.array(self.samples)
                self.ref, self.admittance = z.mean(0), z.mean(0) / v2
                self.spread = np.sqrt((np.abs(z - self.ref) ** 2).mean(0))
                self.samples = []
            return 0.0, None
        # a load may keep its power or its admittance when the voltage changes
        off = np.minimum(np.abs(S - self.ref), np.abs(S - self.admittance * v2))
        limit = np.maximum(self.tolerance * np.abs(self.ref), self.floor) + self.sigmas * self.spread
        score = off / limit
        self.over = np.where(score > 1, self.over + 1, 0)
        lasting = np.where(self.over >= self.hold, score, np.minimum(score, 1.0))
        k = int(np.argmax(lasting)) if len(lasting) else 0
        return (float(lasting[k]), self.net.bus_ids[self.watch[k]]) if len(lasting) else (0.0, None)

    def _repeated(self, frames):
        """Number of PMUs whose frame was received before."""
        copies = []
        for p, ph in frames.items():
            key = hash(tuple(map(tuple, ph)))
            if key in self.known[p]:
                copies.append(p)
                continue
            q = self.seen[p]
            if len(q) == q.maxlen:
                self.known[p].discard(q[0])
            q.append(key); self.known[p].add(key)
        return float(2 * len(copies)), self.L.pmus[copies[0]]["bus"] if copies else None

    def _breaker(self, frames, status):
        """A current through a line that is reported open, relative to 5 % of its usual current. (The
        opposite, no current through a closed line, is normal after an outage; if the line really is
        open, the chi-square test finds it.)"""
        worst, where = 0.0, None
        for p, ph in frames.items():
            st = status.get(p)
            for c in range(1, len(ph)):
                size, usual = abs(complex(*ph[c])), self.rated.get((p, c))
                if usual is None:
                    self.rated[(p, c)] = size
                elif usual > 0.05 and st is not None and not st[c]:      # lines that hardly carry current say nothing
                    score = size / (0.05 * usual)
                    if score > worst:
                        worst, where = score, self.L.pmus[p]["bus"]
        return min(worst, 20.0), where

    def update(self, frames, status, V, observable):
        """frames {pmu index: [[re, im], ...]}, status {pmu index: [1|0 ...]} as received; V the estimate.
        Returns {check: (score, bus)}; a score above 1 is an alarm."""
        open_branches = {self.L.pmus[p]["channels"][c][1] for p, st in status.items() if st
                         for c, closed in enumerate(st) if not closed}
        return {"power": self._power(V, observable, open_branches), "repeated": self._repeated(frames),
                "breaker": self._breaker(frames, status)}


def summarize(rows, windows):
    """Per check: alarms inside and outside the attack windows. rows: cc_checks.csv."""
    inside = lambda t: any(a <= t < b for a, b in windows)
    out = {}
    for name in NAMES:
        hits = [(float(r["t"]), float(r[name]) > 1) for r in rows]
        first = {}
        for a, b in windows:
            first[a] = next((t for t, hit in hits if hit and a <= t < b), None)
        during, others = [h for t, h in hits if inside(t)], [h for t, h in hits if not inside(t)]
        starts = [round(t - a, 3) for a, t in first.items() if t is not None]
        out[name] = {"alarm_rate_pct": round(100 * float(np.mean(during)), 1) if during else None,
                     "time_to_detect_s": min(starts) if starts else None,
                     "other_alarms_pct": round(100 * float(np.mean(others)), 2) if others else 0.0}
    return out
