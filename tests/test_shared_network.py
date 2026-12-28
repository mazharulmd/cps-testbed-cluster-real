"""Shared network, flooding, man-in-the-middle and false breaker status: from scenario to configuration."""
import pytest

import run_experiment as run
from cpslib import wan
from scenario import parse

SHARED = "network: {topology: shared, regions: 4, backbone_mbps: 20}\n"


def plan(text, run_request_model, layout, V, regions=4):
    s, = parse(text)
    args = run.parse_args(run_request_model(**s.run_args()).argv())
    layout.region = wan.regions(layout.net, regions) if args.network == "shared" else None
    try:
        return run.build_attack(args, layout, V, {"type": "none"})
    finally:
        layout.region = None


@pytest.mark.parametrize("case", [14, 118, 300])
def test_regions_cover_the_grid_and_hang_together(case, network_for):
    net = network_for(case)
    region = wan.regions(net, 4)
    assert set(region) == set(net.bus_ids) and set(region.values()) == {0, 1, 2, 3}
    near = {b: set() for b in net.bus_ids}
    for f, t in zip(net.f, net.t):
        near[net.bus_ids[f]].add(net.bus_ids[t]); near[net.bus_ids[t]].add(net.bus_ids[f])
    for r in range(4):
        members = {b for b in region if region[b] == r}
        seen, todo = set(), [min(members)]
        while todo:
            b = todo.pop()
            if b not in seen:
                seen.add(b); todo += near[b] & members
        assert seen == members


def test_more_regions_than_buses(network_for):
    assert set(wan.regions(network_for(14), 50).values()) == set(range(14))


def test_configuration_of_the_network(experiment_configs):
    ns3 = experiment_configs(14, ("--network", "shared", "--regions", "3"))[0]
    assert ns3["shared"] == {"regions": 3, "backbone_mbps": 20.0, "queue_packets": 100}
    assert all(0 <= x["region"] < 3 for x in ns3["pmus"] + ns3["gens"])
    assert "shared" not in experiment_configs(14)[0]


@pytest.mark.parametrize("kind", ["dos-flood", "mitm"])
def test_needs_the_shared_network(kind, layout_for, solution_for):
    with pytest.raises(ValueError, match="shared"):
        parse(f"attack: {{type: {kind}}}")
    with pytest.raises(ValueError, match="shared"):
        run.build_attack(run.parse_args(["--attack", kind]), layout_for(14), solution_for(14), {"type": "none"})


def test_flood(run_request_model, layout_for, solution_for):
    layout = layout_for(118)
    attack, _, _ = plan("grid: ieee118\n" + SHARED + "attack: {type: dos-flood, target: 49, flood_mbps: 80}",
                        run_request_model, layout, solution_for(118))
    assert attack["type"] == "dos-flood" and attack["flood_mbps"] == 80 and attack["targets"] == []
    assert attack["region"] == wan.regions(layout.net, 4)[49]


def test_mitm_reaches_only_its_region(run_request_model, layout_for, solution_for):
    layout, V = layout_for(118, 2), solution_for(118)
    region, cut = wan.regions(layout.net, 4), 0
    for bus in layout.net.bus_ids:
        text = f"grid: ieee118\n{SHARED}attack: {{type: mitm, target: {bus}, fake: 1.0}}"
        try:
            attack, p, _ = plan(text, run_request_model, layout, V)
        except ValueError as e:
            assert "in its region" in str(e)
            continue
        assert {region[b] for b in attack["targets"]} == {region[bus]} and set(attack["deltas"]) == set(attack["targets"])
        assert all(region[b] != region[bus] for b in p["out_of_reach"])
        cut += bool(p["out_of_reach"])
    assert cut        # near a border the attacker cannot change every PMU that sees the bus


def test_false_status_of_a_line(run_request_model, layout_for, solution_for):
    layout, V = layout_for(39, 2), solution_for(39)
    attack, _, _ = plan("grid: ieee39\nattack: {type: status-fake, line: [16, 17], status: closed}", run_request_model, layout, V)
    assert attack["line"] == [16, 17] and attack["status"] == "closed"
    for bus, channels in attack["channels"].items():
        names = next(p for p in layout.describe() if p["bus"] == bus)["channels"]
        assert [names[c] for c in channels] == [f"I{bus}-{17 if bus == 16 else 16}"]
    auto, _, _ = plan("grid: ieee39\nattack: {type: status-fake}", run_request_model, layout, V)
    assert auto["targets"] and auto["status"] == "open"


@pytest.mark.parametrize("line, message", [("[1, 14]", "there is no line"), ("[1, 999]", "there is no line")])
def test_false_status_needs_a_line(line, message, run_request_model, layout_for, solution_for):
    with pytest.raises(ValueError, match=message):
        plan(f"attack: {{type: status-fake, line: {line}}}", run_request_model, layout_for(14), solution_for(14))
