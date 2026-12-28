"""Runs with the same name that start in the same second get folders of their own."""
import re

import run_experiment as run


def test_unique_folders(tmp_path):
    made = [run.new_run_dir(str(tmp_path), "same") for _ in range(4)]
    assert len({d for _, d in made}) == 4
    assert all(re.match(r"^[0-9]{8}_[0-9]{6}_same(-[0-9]+)?$", i) for i, _ in made)
