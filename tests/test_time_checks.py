"""Checks over time: power at the buses, repeated frames, breaker status."""
import numpy as np
import pytest

from cpslib.attack import plan_fdi
from cpslib.detectors import TimeChecks, summarize
from cpslib.estimation import StateEstimator


def run_checks(layout, V0, rng, change=lambda k, z: z, state=lambda k: 1.0, status=lambda k: {}, sets=90):
    net = layout.net
    checks = TimeChecks(layout, {g["bus"] for g in net.gens if g["status"]}, 30)
    se, out = StateEstimator(layout, sigma=0.001), []
    for k in range(sets):
        z = layout.H @ (V0 * state(k))
        z = z * (1 + 0.001 * rng.standard_normal(len(z))) * np.exp(0.001j * rng.standard_normal(len(z)))
        z = change(k, z)
        meas = {key: z[r] for key, r in layout.row.items()}
        r = se.estimate(meas)
        frames = {}
        for (p, c), row in sorted(layout.row.items()):
            frames.setdefault(p, []).append([z[row].real, z[row].imag])
        out.append(checks.update(frames, status(k), r["V"], r["observable"]))
    return out


@pytest.mark.parametrize("case, redundancy", [(14, 1), (118, 1), (118, 2)])
def test_quiet_without_an_attack(case, redundancy, layout_for, solution_for):
    # voltages move by up to 2 % as with load changes and new setpoints
    out = run_checks(layout_for(case, redundancy), solution_for(case), np.random.default_rng(1), state=lambda k: 1 + 0.02 * np.sin(k / 15))
    assert max(v for o in out for v, _ in o.values()) <= 1


def test_stealthy_attack_is_found_by_the_power_at_the_buses(layout_for, solution_for):
    layout, V = layout_for(118), solution_for(118)
    delta = np.zeros(layout.H.shape[0], complex)
    bus = {pm["bus"]: p for p, pm in enumerate(layout.pmus)}
    for b, ds in plan_fdi(layout, V, 49, 1.0, mode="stealthy")["deltas"].items():
        for d in ds:
            delta[layout.row[(bus[b], d["ch"])]] = d["dre"] + 1j * d["dim"]
    out = run_checks(layout, V, np.random.default_rng(2), change=lambda k, z: z + delta if k >= 60 else z)
    first = next(k for k, o in enumerate(out) if o["power"][0] > 1)
    assert 60 <= first <= 66


def test_replayed_frames(layout_for, solution_for):
    kept = {}
    def replay(k, z):
        kept[k] = z
        return kept[k - 40] if k >= 50 else z
    out = run_checks(layout_for(14), solution_for(14), np.random.default_rng(3), change=replay)
    assert [o["repeated"][0] > 1 for o in out] == [k >= 50 for k in range(90)]


def test_line_reported_open_that_carries_current(layout_for, solution_for):
    layout, V = layout_for(14), solution_for(14)
    n = len(layout.pmus[0]["channels"])
    out = run_checks(layout, V, np.random.default_rng(4), status=lambda k: {0: [1, 0] + [1] * (n - 2)} if k >= 50 else {})
    assert [o["breaker"][0] > 1 for o in out] == [k >= 50 for k in range(90)]


def test_line_that_really_opened(layout_for, solution_for):
    layout, V = layout_for(14), solution_for(14)
    n = len(layout.pmus[0]["channels"])
    def opened(k, z):
        z = z.copy()
        if k >= 50:
            z[layout.row[(0, 1)]] = 0
        return z
    out = run_checks(layout, V, np.random.default_rng(5), change=opened, status=lambda k: {0: [1, 0] + [1] * (n - 2)} if k >= 50 else {})
    assert all(o["breaker"][0] <= 1 for o in out)


def test_summary():
    rows = [{"t": str(t), "power": str(p), "repeated": "0", "breaker": "0"} for t, p in ((1, 0.2), (2, 0.5), (3, 4), (4, 4), (5, 0.1))]
    s = summarize(rows, [(2, 5)])
    assert s["power"] == {"alarm_rate_pct": 66.7, "time_to_detect_s": 1.0, "other_alarms_pct": 0.0}
    assert s["repeated"]["time_to_detect_s"] is None
