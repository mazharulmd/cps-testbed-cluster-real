"""PMU currents and breaker status after a line trip."""
import numpy as np
import pytest

from cpslib.estimation import StateEstimator
from cpslib.network import Network
from cpslib.pmu import PmuLayout


def state_after_trip(repo_root, case, a, b):
    """The power flow of the grid without the line, i.e. a physically consistent state."""
    import json
    topo = json.loads((repo_root / "cases" / f"ieee{case}" / "topology.json").read_text())
    for branch in topo["branches"]:
        if {branch["from"], branch["to"]} == {a, b}:
            branch["status"] = 0
    V, _, ok = Network(topo).solve_pf()
    assert ok
    return V


def measurements(layout, V, open_branches):
    status = layout.breaker_status(open_branches)
    meas = {}
    for p, (pm, phasors) in enumerate(zip(layout.pmus, layout.measure(V, open_branches))):
        for c, (re, im) in enumerate(phasors):
            if status.get(pm["bus"], [1] * len(phasors))[c]:
                meas[(p, c)] = complex(re, im)
    return meas


def test_open_line_carries_no_current_and_is_reported(layout_for, solution_for):
    layout = layout_for(39, 2)
    opened = layout.branches_between(16, 17)
    assert len(opened) == 1
    before, after = layout.measure(solution_for(39)), layout.measure(solution_for(39), opened)
    status = layout.breaker_status(opened)
    assert set(status) == {pm["bus"] for pm in layout.pmus if any(ch[1] in opened for ch in pm["channels"])} != set()
    for pm, x, y in zip(layout.pmus, before, after):
        for c, ch in enumerate(pm["channels"]):
            if ch[0] == "I" and ch[1] in opened:
                assert y[c] == [0, 0] and x[c] != [0, 0] and status[pm["bus"]][c] == 0
            else:
                assert y[c] == x[c]


def test_estimate_after_trip_is_exact_with_status_and_alarms_without(repo_root, layout_for):
    layout = layout_for(39, 2)
    opened = layout.branches_between(16, 17)
    V = state_after_trip(repo_root, 39, 16, 17)
    good = StateEstimator(layout).estimate(measurements(layout, V, opened))
    assert good["observable"] and not good["alarm"]
    assert np.max(np.abs(good["V"] - V)) < 1e-9
    ignored = {(p, c): complex(*z) for p, ph in enumerate(layout.measure(V, opened)) for c, z in enumerate(ph)}
    assert StateEstimator(layout).estimate(ignored)["alarm"]


@pytest.mark.parametrize("case", [14, 118])
def test_no_open_branch_changes_nothing(case, layout_for, solution_for):
    layout = layout_for(case, 1)
    assert layout.breaker_status(set()) == {}
    assert layout.measure(solution_for(case), set()) == layout.measure(solution_for(case))
