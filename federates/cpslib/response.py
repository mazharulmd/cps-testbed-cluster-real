"""The dynamic response of the grid: speed, rotor angle and power of the generators, the bus voltages
that move most, and whether the machines stay in step. Used for finished runs and the live view."""
import csv
import json
import os

import numpy as np

from . import timeline

MACHINES = 12       # curves in one chart; of more machines, those that move most
BUSES = 6
POINTS = 400
LIVE_POINTS = 200       # in the live view, renewed every second
OUT_OF_STEP = 180.0         # degrees from the centre of inertia


def _pick(n, k):
    """k of n rows, evenly, with the last one."""
    return np.arange(n) if n <= k else np.unique(np.linspace(0, n - 1, k).round().astype(int))


def _runs(mask, t):
    """Total time during which mask holds, for samples at t."""
    step = float(np.median(np.diff(t))) if len(t) > 1 else 0.0
    return round(float(mask.sum()) * step, 3)


def build(t, names, freq, angle, power, online, weights, vt, vm, buses, vmin, vmax, nominal=60.0, event_t=None, tripped=(), points=POINTS):
    """Arrays with one row per moment. angle: rotor angles in degrees; weights: stored energy of
    every machine, for the centre of inertia; vm: every bus voltage at the times vt."""
    t, freq, angle, power = np.asarray(t), np.asarray(freq), np.asarray(angle), np.asarray(power)
    on = np.asarray(online, bool)
    w = np.where(on, np.asarray(weights, float), 0.0)
    total = np.maximum(w.sum(1, keepdims=True), 1e-9)
    # angles against the centre of inertia: what counts for stability is how far machines are apart
    rel = angle - (angle * w).sum(1, keepdims=True) / total
    coi = (freq * w).sum(1) / total[:, 0]
    hide = lambda a: np.where(on, a, np.nan)
    rel, f, p = hide(rel), hide(freq), hide(power)
    with np.errstate(all="ignore"):
        swing = np.nan_to_num(np.nanmax(rel, 0) - np.nanmin(rel, 0)) if len(t) else np.zeros(len(names))
    chosen = sorted(np.argsort(-swing, kind="stable")[:MACHINES].tolist())
    for n in tripped:                       # the machine an event is about is always shown
        if n in names and names.index(n) not in chosen:
            chosen = sorted(chosen[:-1] + [names.index(n)])
    k = _pick(len(t), points)
    curve = lambda a, d: [[round(float(t[i]), 4), None if not np.isfinite(a[i]) else round(float(a[i]), d)] for i in k]
    vt, vm = np.asarray(vt), np.asarray(vm)
    kv = _pick(len(vt), points)
    moving = sorted(np.argsort(-(vm.max(0) - vm.min(0)), kind="stable")[:BUSES].tolist())
    far = np.nanmax(np.abs(rel), 1) if len(t) else np.zeros(0)
    lost = np.flatnonzero(far > OUT_OF_STEP)
    i_low, i_peak = int(np.argmin(coi)), int(np.argmax(far))
    low, high = np.unravel_index(int(vm.argmin()), vm.shape), np.unravel_index(int(vm.argmax()), vm.shape)
    outside = ((vm < vmin) | (vm > vmax)).any(1)
    last_out = np.flatnonzero(outside)
    # rate of change of frequency over 0.1 s, after the first event
    n = max(1, int(round(0.1 / max(float(np.median(np.diff(t))), 1e-6)))) if len(t) > 1 else 1
    rocof = (coi[n:] - coi[:-n]) / np.maximum(t[n:] - t[:-n], 1e-9) if len(t) > n else np.zeros(1)
    worst = float(rocof[int(np.argmax(np.abs(rocof)))])
    tail = far[t >= t[-1] - min(2.0, (t[-1] - t[0]) / 4)] if len(t) > 3 else far
    return {
        "nominal_hz": nominal, "machines": len(names), "shown": len(chosen), "vmin": vmin, "vmax": vmax,
        "generators": [{"name": names[g], "speed": curve(f[:, g], 4), "angle": curve(rel[:, g], 2), "power": curve(p[:, g], 4)} for g in chosen],
        "coi": curve(coi, 4),
        "buses": [{"bus": buses[b], "v": [[round(float(vt[i]), 4), round(float(vm[i, b]), 4)] for i in kv]} for b in moving],
        "v_low": [[round(float(vt[i]), 4), round(float(vm[i].min()), 4)] for i in kv],
        "v_high": [[round(float(vt[i]), 4), round(float(vm[i].max()), 4)] for i in kv],
        "measures": {
            "in_step": not len(lost), "lost_t": round(float(t[lost[0]]), 3) if len(lost) else None,
            "angle_max": round(float(far[i_peak]), 1), "angle_max_t": round(float(t[i_peak]), 2),
            "angle_swing_end": round(float(tail.max() - tail.min()), 2),
            "f_low": round(float(coi[i_low]), 3), "f_low_t": round(float(t[i_low]), 2), "f_end": round(float(coi[-1]), 3),
            "rocof": round(worst, 3),
            "v_low": round(float(vm[low]), 3), "v_low_bus": buses[int(low[1])], "v_low_t": round(float(vt[low[0]]), 2),
            "v_high": round(float(vm[high]), 3), "v_high_bus": buses[int(high[1])], "v_high_t": round(float(vt[high[0]]), 2),
            "v_outside_s": _runs(outside, vt),
            # voltages are back within the limits for good at this time; None if they are not
            "v_settled_t": None if len(last_out) and last_out[-1] == len(vt) - 1 else round(float(vt[last_out[-1] + 1]), 2) if len(last_out) else 0.0,
            "event_t": event_t}}


def _events(args):
    ev = [timeline.parse(e) for e in [args.get("event")] + list(args.get("also_event") or [])]
    ev = [e for e in ev if e]
    return min((e["t"] for e in ev), default=None), [str(e["bus"]) for e in ev if e["type"] in ("gen_trip", "avr_fault")]


def _labels(gens):
    """'G30', or 'G30/2' where a bus has several machines."""
    many = {b for b, _ in gens if sum(x == b for x, _ in gens) > 1}
    return [f"G{b}/{i}" if b in many else f"G{b}" for b, i in gens]


def from_files(d, meta):
    path = os.path.join(d, "grid_dynamics.csv")
    if not os.path.exists(path):
        return None
    with open(path) as fh:
        head, *rows = list(csv.reader(fh))
    with open(os.path.join(d, "grid_truth.csv")) as fh:
        vhead, *vrows = list(csv.reader(fh))
    if not rows or not vrows:
        return None
    x, v = np.array(rows, dtype=object), np.array(vrows, float)
    col = lambda start: [i for i, c in enumerate(head) if c.startswith(start)]
    data = lambda start: x[:, col(start)].astype(float)
    keys = [head[i][len("f_g"):] for i in col("f_g")]
    gens = [tuple(k.rsplit("_", 1)) for k in keys]
    try:
        with open(os.path.join(d, "dynamics.json")) as fh:
            inertia = json.load(fh).get("inertia") or {}
    except (OSError, ValueError):
        inertia = {}
    args = meta["args"]
    t, on = x[:, 0].astype(float), np.ones((len(rows), len(keys)), bool)
    for e in [timeline.parse(e) for e in [args.get("event")] + list(args.get("also_event") or [])]:
        if e and e["type"] == "gen_trip":
            on[np.ix_(t >= e["t"] - 1e-9, [i for i, (b, g) in enumerate(gens) if b == str(e["bus"]) and g == "1"])] = False
    first, about = _events(args)
    names = _labels(gens)
    return build(t, names, data("f_g"), data("angle_g"), data("p_g"), on, [inertia.get(k, 1.0) for k in keys],
                 v[:, 0], v[:, 1:], [int(c[1:]) for c in vhead[1:]], args["vmin"], args["vmax"], event_t=first,
                 tripped=[f"G{b}" for b in about])


def from_live(hist, truth, buses, args):
    """The same from the observer: hist = [(t, generator states)], truth = [(t, voltages)]."""
    if len(hist) < 2:
        return None
    get = lambda k: [[g[k] for g in gens] for _, gens in hist]
    first, about = _events(args)
    return build([t for t, _ in hist], _labels([(g["bus"], g["id"]) for g in hist[0][1]]), get("f"), get("angle"), get("p"), get("online"),
                 [g["h"] for g in hist[0][1]], [t for t, _ in truth], [v for _, v in truth], buses, args["vmin"], args["vmax"],
                 event_t=first, tripped=[f"G{b}" for b in about], points=LIVE_POINTS)
