"""The installation scripts; nothing is installed here."""
import json
import os
import shutil
import subprocess

import pytest

SCRIPTS = ["install.sh", "verify.sh", "install/install.sh", "install/cps-verify", "install/cps-passwd"]


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_scripts_are_valid_and_executable(repo_root):
    files = [repo_root / f for f in SCRIPTS] + sorted((repo_root / "install/steps").glob("*.sh"))
    for f in files:
        assert subprocess.run(["bash", "-n", str(f)]).returncode == 0, f
        assert os.access(f, os.X_OK) or f.name == "common.sh", f


def test_dashboard_versions_are_fixed(repo_root):
    wanted = json.loads((repo_root / "node-red/package.json").read_text())["dependencies"]
    lock = json.loads((repo_root / "node-red/package-lock.json").read_text())["packages"]
    assert lock[""]["dependencies"] == wanted
    for name, version in wanted.items():
        assert lock["node_modules/" + name]["version"] == version        # exact, no ^ or ~


def test_instructions_name_this_repository(repo_root):
    for f in ("README.md", "documentation/install.md", "documentation/RUNBOOK.md"):
        text = (repo_root / f).read_text()
        assert "cps-testbed-cluster-real.git" in text and "cps-testbed-cluster.git" not in text, f
