"""Random and intermittent PMU dropout."""
import pytest

import run_experiment as run
from scenario import parse


def build(layout_for, solution_for, *options):
    args = run.parse_args(["--attack", "drop", "--target", "8", *options])
    return run.build_attack(args, layout_for(14), solution_for(14), {"type": "none"})[0]


def test_defaults_and_options(layout_for, solution_for):
    assert not {"drop_rate", "period_s", "burst_s"} & set(build(layout_for, solution_for))
    assert build(layout_for, solution_for, "--drop-rate", "0.4")["drop_rate"] == 0.4
    burst = build(layout_for, solution_for, "--drop-period", "1", "--drop-burst", "0.3")
    assert (burst["period_s"], burst["burst_s"]) == (1, 0.3)


@pytest.mark.parametrize("bad", [("--drop-rate", "0"), ("--drop-rate", "1.5"), ("--drop-period", "-1")])
def test_bad_values(bad, layout_for, solution_for):
    with pytest.raises(ValueError):
        build(layout_for, solution_for, *bad)


def test_scenario_reaches_the_runner(run_request_model):
    s, = parse("attack: {type: drop, drop_rate: 0.5, period_s: 2, burst_s: 0.4}")
    args = run.parse_args(run_request_model(**s.run_args()).argv())
    assert (args.drop_rate, args.drop_period, args.drop_burst) == (0.5, 2, 0.4)
