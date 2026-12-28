"""Several attacks and events in one run."""
import json

import numpy as np
import pytest

import run_experiment as run
from cpslib import timeline
from cpslib.gridpack import dsf_events
from scenario import parse

STAGES = """
grid: ieee14
event: {type: avr_fault, bus: 6, vset: 1.12, t: 2}
attack: {type: delay, target: 8, start: 2, end: 4}
more_events:
  - {type: load_step, bus: 4, pct: 20, t: 5}
more_attacks:
  - {type: fdi-simple, target: 6, fake: 1.05, start: 5, end: 7}
  - {type: cmd-inject, target: 8, vset: 1.1, start: 8, end: 9}
"""


def test_scenario_to_configs(run_request_model, tmp_path):
    scenario, = parse(STAGES)
    request = run_request_model(**scenario.run_args())
    args = run.parse_args(request.argv())
    cluster = {"placement": {}, "head": "localhost", "nodes": [], "mpi": {}}
    meta = run.build_configs(args, str(tmp_path), cluster, 23400)
    ns3 = json.loads((tmp_path / "ns3_config.json").read_text())
    grid = json.loads((tmp_path / "run_config.json").read_text())
    assert ns3["attack"]["type"] == "delay"
    assert [(a["type"], a["start"], a["end"]) for a in ns3["more_attacks"]] == [("fdi", 5, 7), ("cmd-inject", 8, 9)]
    assert ns3["more_attacks"][1]["vset"] == 1.1 and ns3["more_attacks"][1]["gen_targets"] == [8]
    assert [e["type"] for e in [grid["event"]] + grid["more_events"]] == ["avr_fault", "load_step"]
    assert timeline.attack_label(meta) == "delay + fdi-simple + cmd-inject"
    assert timeline.windows(meta) == [[2, 4], [5, 7], [8, 9]]
    assert timeline.event_label(meta["args"]) == "avr:6:1.12:2.0 + load:4:20.0:5.0"


def test_single_attack_config_is_unchanged(experiment_configs):
    ns3, grid, meta, _ = experiment_configs(14, ("--attack", "drop"))
    assert "more_attacks" not in ns3 and "more_events" not in grid
    assert len(meta["attacks"]) == 1


def test_attacker_plans_with_every_event(layout_for, solution_for, network_for):
    events = [run.parse_event("avr:6:1.1:1"), run.parse_event("load:4:50:2")]
    args = run.parse_args(["--attack", "fdi-simple", "--target", "6"])
    _, plan, _ = run.build_attack(args, layout_for(14), solution_for(14), events)
    vset, pd, qd = run.operating_point(network_for(14), events)
    V, _, _ = network_for(14).solve_pf(pd, qd, vset=vset)
    assert plan["true_v_at_plan"] == pytest.approx(abs(V[network_for(14).idx[6]]))
    assert np.sum(pd) > np.sum([b["pd"] for b in network_for(14).buses])


def test_several_dynamic_events(repo_root):
    topo = json.loads((repo_root / "cases/ieee39/topology.json").read_text())
    lines = dsf_events([run.parse_event(e) for e in ("fault:16:0.1:3", "line:16:17:3.1", "gen:32:5")], topo, 0.005)
    assert ["BusFault" in lines[0], "LineStatus" in lines[1], "GenStatus" in lines[2]] == [True] * 3 and len(lines) == 3


@pytest.mark.parametrize("bad", ['{"type": "nonsense"}', '{"type": "drop", "x": 1}', "[1]", "no json"])
def test_bad_attack_option(bad):
    with pytest.raises(SystemExit):
        run.parse_args(["--also-attack", bad])


def test_old_runs_without_the_list():
    meta = {"args": {"attack": "drop", "attack_start": 1, "attack_end": 2, "event": "none"}, "target_bus": 3}
    assert timeline.windows(meta) == [[1, 2]] and timeline.event_label(meta["args"]) == "none"
