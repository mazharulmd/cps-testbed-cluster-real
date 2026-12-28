"""GPS (time synchronisation) spoofing of a PMU."""
import numpy as np
import pytest

import run_experiment as run
from cpslib.estimation import StateEstimator
from scenario import parse


def test_target_and_parameters(layout_for, solution_for):
    args = run.parse_args(["--attack", "gps-spoof", "--target", "49", "--attack-angle", "2", "--attack-drift", "-1"])
    attack, plan, _ = run.build_attack(args, layout_for(118), solution_for(118), {"type": "none"})
    assert attack == {"type": "gps-spoof", "targets": [49], "angle_deg": 2, "drift_deg_s": -1, "start": 3, "end": 8}
    assert plan is None


def test_chosen_pmus(layout_for, solution_for):
    layout = layout_for(118)
    buses = [layout.pmus[k]["bus"] for k in (0, 5)]
    for kind in ("drop", "delay", "replay", "gps-spoof"):
        args = run.parse_args(["--attack", kind, "--attack-pmus", ",".join(map(str, buses))])
        assert run.build_attack(args, layout, solution_for(118), {"type": "none"})[0]["targets"] == sorted(buses)
    args.attack_pmus = [max(layout.net.bus_ids) + 1]
    with pytest.raises(ValueError, match="no PMU at bus"):
        run.build_attack(args, layout, solution_for(118), {"type": "none"})


def test_scenario_reaches_the_runner(run_request_model):
    s, = parse("grid: ieee118\nattack: {type: gps-spoof, pmus: [45, 49], angle_deg: 3, drift_deg_s: 0.5}")
    args = run.parse_args(run_request_model(**s.run_args()).argv())
    assert (args.attack_pmus, args.attack_angle, args.attack_drift) == ([45, 49], 3, 0.5)


def test_one_wrong_clock_is_found_and_removed(layout_for, solution_for, ns3_noise):
    """Magnitudes are untouched, so only the comparison with other PMUs reveals it."""
    layout, rng = layout_for(118, 2), np.random.default_rng(1)
    z = ns3_noise(layout.H @ solution_for(118), rng)
    p = next(i for i, pm in enumerate(layout.pmus) if pm["bus"] == 49)
    meas = {k: z[r] * (np.exp(1j * np.deg2rad(5)) if k[0] == p else 1) for k, r in layout.row.items()}
    result = StateEstimator(layout, sigma=0.001).estimate_with_bdd(meas)
    assert result["first_alarm"] and result["removed_pmus"][0] == p
