"""The catalogue behind the form, the scenario cards and documentation/attacks.md."""
import typing

import pytest

import catalog
import run_experiment as run
import scenario


def test_every_attack_is_described():
    assert set(catalog.ATTACKS) | {"none"} == set(typing.get_args(scenario.AttackType)) == set(run.ATTACKS)
    assert {a["group"] for a in catalog.ATTACKS.values()} == set(catalog.GROUPS)


def test_settings_exist_with_the_same_defaults():
    model = scenario.Attack.model_fields
    used = {f for a in catalog.ATTACKS.values() for f in a["fields"]}
    assert used == set(catalog.FIELDS)
    for name, field in catalog.FIELDS.items():
        assert model[name].default == field.get("default"), name


@pytest.mark.parametrize("card", catalog.SCENARIOS, ids=lambda c: c["title"])
def test_scenario_cards_can_be_queued(card, run_request_model, layout_for, solution_for, network_for):
    s = scenario.Scenario(**card["scenario"])
    args = run.parse_args(run_request_model(**s.run_args()).argv())
    case = int(s.grid[4:])
    layout = layout_for(case, args.placement)
    layout.region = run.wan.regions(layout.net, args.regions) if args.network == "shared" else None
    try:
        events = [run.parse_event(e) for e in [args.event] + args.also_event]
        for extra in [{}] + args.also_attack:
            run.build_attack(type(args)(**dict(vars(args), **extra)), layout, solution_for(case), events)
    finally:
        layout.region = None


def test_documentation_is_up_to_date(repo_root):
    assert (repo_root / "documentation" / "attacks.md").read_text() == catalog.markdown()
