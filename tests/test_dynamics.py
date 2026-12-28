"""Settings of the dynamic simulation, and the figures that describe the response of the grid."""
import json

import numpy as np
import pytest

import run_experiment as run
import scenario
import studies
from cpslib import response
from cpslib.dynamics import DAMPING, INERTIA, machine_data, tuned, TUNING


def case(repo_root, n):
    d = repo_root / "cases" / f"ieee{n}"
    return json.loads((d / "topology.json").read_text()), str(d)


@pytest.mark.parametrize("n", [39, 118])
def test_defaults_leave_the_machine_data_alone(repo_root, n):
    topo, d = case(repo_root, n)
    assert machine_data(topo, d) == machine_data(topo, d, TUNING)
    assert "tuning" not in machine_data(topo, d, TUNING)[2]


@pytest.mark.parametrize("n", [39, 118])
def test_changes_reach_every_machine(repo_root, n):
    topo, d = case(repo_root, n)
    _, before, _ = machine_data(topo, d)
    text, after, info = machine_data(topo, d, {"inertia": 0.5, "damping": 3, "governors": False})
    assert "TGOV1" not in text and info["tuning"]["inertia"] == 0.5
    for k, m in before.items():
        assert after[k]["h"] == pytest.approx(0.5 * m["h"]) and after[k]["d"] == pytest.approx(m["d"] + 3)


def test_only_the_meant_parameters_change():
    p = list(range(1, 15))
    [(_, g), (_, e), _] = tuned([("GENROU", p), ("IEEET1", p), ("TGOV1", p)], dict(TUNING, inertia=2, damping=1, avr_gain=3))
    assert [i for i, (a, b) in enumerate(zip(g, p)) if a != b] == [INERTIA["GENROU"], DAMPING["GENROU"]]
    assert [i for i, (a, b) in enumerate(zip(e, p)) if a != b] == [1] and e[1] == 6


def test_scenario_settings_reach_the_runner(run_request_model):
    s = scenario.Scenario(grid="ieee39", mode="dynamic", dynamics={"step_ms": 2, "inertia": 0.4, "damping": 5, "avr_gain": 0.5, "governors": False})
    a = run.parse_args(run_request_model(**s.run_args()).argv())
    assert (a.dyn_step, a.inertia, a.damping, a.avr_gain, a.governors) == (0.002, 0.4, 5, 0.5, "off")
    a = run.parse_args(run_request_model(**scenario.Scenario().run_args()).argv())
    assert (a.dyn_step, a.inertia, a.damping, a.avr_gain, a.governors) == (0.005, 1, 0, 1, "on")


@pytest.mark.parametrize("option", ["--inertia=0", "--damping=-1", "--avr-gain=9", "--dyn-step=0.1", "--inertia=nan"])
def test_values_outside_the_range_are_refused(option):
    with pytest.raises(SystemExit):
        run.parse_args([option])


def two_machines(angle, **more):
    t = np.arange(0, 5, 0.05)
    a = np.column_stack([angle(t), np.zeros_like(t)])
    f = 60 - 0.1 * np.column_stack([t, t])
    v = np.where((t > 1) & (t < 2), 0.9, 1.0)
    return response.build(t, ["G1", "G2"], f, a, np.ones_like(a), more.pop("on", np.ones_like(a, bool)), [3, 1], t, np.column_stack([v, np.ones_like(t)]), [7, 8], 0.94, 1.08, **more)


def test_figures_of_a_stable_response():
    m = two_machines(lambda t: 40 * np.exp(-t))["measures"]
    assert m["in_step"] and m["lost_t"] is None
    assert m["angle_max"] == pytest.approx(30)            # 3/4 of 40: G1 has 3 of the 4 units of energy
    assert m["rocof"] == pytest.approx(-0.1) and m["f_low"] == m["f_end"] == pytest.approx(59.505)
    assert (m["v_low"], m["v_low_bus"], m["v_settled_t"]) == (0.9, 7, 2.0)
    assert m["v_outside_s"] == pytest.approx(0.95)


def test_loss_of_synchronism():
    m = two_machines(lambda t: 100 * t)["measures"]
    assert not m["in_step"] and m["lost_t"] == pytest.approx(2.45, abs=0.06)


def test_a_tripped_machine_is_left_out():
    on = np.ones((100, 2), bool)
    on[40:, 0] = False
    d = two_machines(lambda t: 100 * t, on=on)
    assert d["measures"]["in_step"]
    assert d["generators"][0]["angle"][-1][1] is None and d["generators"][1]["angle"][-1][1] == 0


def test_studies_can_vary_dynamics():
    assert studies.SETTING.match("dynamics.inertia") and studies.SETTING.match("event.duration")
    f = {k: v[1] for k, v in studies.MEASURES.items()}
    s = {"dynamics": {"response": {"in_step": False, "angle_max": 200, "rocof": -2}}}
    assert (f["in_step"](s), f["angle_max"](s), f["rocof"](s)) == (0, 200, 2)
    assert f["in_step"]({}) is None and f["rocof"]({"dynamics": None}) is None
