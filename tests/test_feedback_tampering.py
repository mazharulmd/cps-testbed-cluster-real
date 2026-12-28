"""Falsified or dropped generator telemetry and acknowledgements."""
import pytest

import run_experiment as run
from scenario import parse


@pytest.mark.parametrize("kind, extra", [("fb-fake", {"vset": 0.96}), ("fb-drop", {})])
def test_scenario_to_network_config(kind, extra, run_request_model, layout_for, solution_for):
    s, = parse(f"grid: ieee118\nattack: {{type: {kind}, target: 49, vset: 0.96}}")
    args = run.parse_args(run_request_model(**s.run_args()).argv())
    attack, _, target = run.build_attack(args, layout_for(118), solution_for(118), {"type": "none"})
    assert attack == {"type": kind, "targets": [], "gen_targets": [49], "start": 4, "end": 9, **extra}
    assert target == 49


def test_needs_a_generator(layout_for, solution_for):
    with pytest.raises(ValueError, match="generator bus"):
        run.build_attack(run.parse_args(["--attack", "fb-fake", "--target", "4"]), layout_for(14), solution_for(14), {"type": "none"})
