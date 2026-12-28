"""Load-altering attack: many loads switched together."""
import pytest
from pydantic import ValidationError

import run_experiment as run
from cpslib.attack import loads_altered
from scenario import Scenario, parse


def test_switching_schedule():
    steady = {"start": 2, "end": 6}
    assert [loads_altered(steady, t) for t in (1.9, 2, 5.9, 6)] == [False, True, True, False]
    switched = dict(steady, switch_s=1)
    assert [loads_altered(switched, t) for t in (2, 2.5, 3, 3.5, 4, 5, 6)] == [True, True, False, False, True, False, False]


def test_scenario_to_grid_config(run_request_model, experiment_configs):
    s, = parse("attack: {type: load-alter, load_pct: 40, load_buses: [4, 9], switch_s: 0.5}")
    argv = run_request_model(**s.run_args()).argv()
    _, grid, meta, _ = experiment_configs(14, tuple(argv[2:]))
    assert grid["load_attacks"] == [{"type": "load-alter", "targets": [], "loads": [4, 9], "pct": 40, "switch_s": 0.5,
                                     "start": 4, "end": 9}]
    assert meta["attacks"][0]["loads"] == [4, 9]


def test_default_is_every_load_and_other_buses_are_refused(layout_for, solution_for):
    args = run.parse_args(["--attack", "load-alter"])
    attack, _, _ = run.build_attack(args, layout_for(14), solution_for(14), {"type": "none"})
    assert attack["loads"] == [2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14]
    args.load_buses = [7]
    with pytest.raises(ValueError, match="no load"):
        run.build_attack(args, layout_for(14), solution_for(14), {"type": "none"})


def test_not_in_dynamic_mode():
    with pytest.raises(ValidationError, match="qss only"):
        Scenario(mode="dynamic", attack={"type": "load-alter"})
