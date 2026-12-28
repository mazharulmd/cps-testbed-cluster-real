"""PMU faults that are not attacks: bias, stuck values, noise."""
import pytest

import run_experiment as run
from scenario import parse


@pytest.mark.parametrize("kind, extra", [("bias", {"bias": -0.03}), ("noise", {"noise": 0.02}), ("stuck", {})])
def test_scenario_to_network_config(kind, extra, run_request_model, layout_for, solution_for):
    fields = "".join(f", {k}: {v}" for k, v in extra.items())
    s, = parse(f"grid: ieee118\nattack: {{type: sensor-{kind}, target: 49{fields}}}")
    args = run.parse_args(run_request_model(**s.run_args()).argv())
    attack, _, _ = run.build_attack(args, layout_for(118), solution_for(118), {"type": "none"})
    assert attack == {"type": f"sensor-{kind}", "targets": [49], "start": 4, "end": 9, **extra}
