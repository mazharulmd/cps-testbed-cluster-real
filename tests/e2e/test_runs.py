"""Short real co-simulations (GridPACK, HELICS and NS-3) checked against expected ranges.

They need an installed testbed, so they only run when asked:

    CPS_E2E=1 python -m pytest tests/e2e

CPS_E2E_PYTHON selects the Python with the helics package (default /opt/cps/venv/bin/python);
CPS_NS3_BIN, CPS_PF_SERVER, CPS_DSF_SERVER and CPS_HELICS_BROKER select other builds, as for the
runner. Results go to a temporary folder. CPS_E2E_JOBS runs are started at a time (default 4)."""
import csv
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CPS_E2E") != "1", reason="set CPS_E2E=1 to run real co-simulations")

ROOT = Path(__file__).resolve().parents[2]
PYTHON = os.environ.get("CPS_E2E_PYTHON", "/opt/cps/venv/bin/python")
BASE_PORT = int(os.environ.get("CPS_E2E_PORT", "36000"))

AVR = "--case 118 --duration 8 --event avr:49:1.12:2 --no-qlim"
FDI = "--target 49 --fake 1.02 --attack-start 2 --attack-end 6"
DYN = "--case 39 --mode dynamic --duration 6"
RUNS = {
    "no-control": f"{AVR} --control off",
    "control": AVR,
    "loss": f"{AVR} --loss 0.05",
    "fdi": f"{AVR} --attack fdi-simple {FDI}",
    "fdi-redundant": f"{AVR} --placement 2 --attack fdi-simple {FDI}",
    "fdi-stealthy": f"{AVR} --attack fdi-stealthy {FDI}",
    "delay": f"{AVR} --attack delay --attack-delay 100 {FDI.replace('--fake 1.02 ', '')}",
    "limits": "--case 118 --duration 5 --event avr:49:1.12:2",
    "steady": f"{DYN} --control off",
    "line": f"{DYN} --event line:16:17:3 --placement 2",
    "fault": f"{DYN} --event fault:16:0.1:3",
    "generator": f"{DYN} --event gen:32:3",
}


def rows(folder, name):
    with open(folder / name) as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="session")
def runs(tmp_path_factory):
    out = tmp_path_factory.mktemp("runs")

    def start(item):
        k, (name, options) = item
        env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        p = subprocess.run([PYTHON, str(ROOT / "federates" / "run_experiment.py"), "--name", name, "--mpi-np", "1",
                            "--out", str(out / name), "--helics-port", str(BASE_PORT + 200 * k), *options.split()],
                           capture_output=True, text=True, env=env, timeout=300)
        return name, p

    with ThreadPoolExecutor(int(os.environ.get("CPS_E2E_JOBS", "4"))) as pool:
        done = dict(pool.map(start, enumerate(RUNS.items())))

    def load(name):
        p = done[name]
        assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-2000:]
        folder = next((out / name).iterdir())
        s = json.loads((folder / "summary.json").read_text())
        assert set(s["exit_codes"].values()) == {0}, s["exit_codes"]
        return folder, s
    return load


@pytest.mark.parametrize("name, low, high", [
    ("no-control", 6.0, 6.5),       # to the end of the run
    ("control", 0.5, 0.5),          # corrected at the next grid step
    ("loss", 0.5, 1.5),
    ("fdi", 4.0, 5.0),              # blind until the attack ends, then corrected at once
    ("fdi-redundant", 0.5, 0.5),
    ("fdi-stealthy", 0.5, 0.5),
    ("delay", 4.0, 5.0),
    ("limits", 0.0, 0.0),
])
def test_violation_time(runs, name, low, high):
    _, s = runs(name)
    assert low <= s["grid"]["true_violation_time_s"] <= high


def test_one_command_removes_the_violation_after_the_attack(runs):
    folder, _ = runs("fdi")
    commands = [r for r in rows(folder, "commands_applied.csv") if r["id"]]
    assert len(commands) == 1 and float(commands[0]["vset"]) == pytest.approx(1.075, abs=0.005)


def test_simple_fdi_alarms_while_it_hides_the_violation(runs):
    # once control has corrected the voltage to 1.015 pu, the fake 1.02 pu is almost the truth
    folder, _ = runs("fdi-redundant")
    log = rows(folder, "cc_log.csv")
    during = [int(r["first_alarm"]) for r in log if 2.0 < float(r["t"]) < 2.49]
    outside = [int(r["first_alarm"]) for r in log if not 1.9 < float(r["t"]) < 6.1]
    assert sum(during) == len(during) > 10
    assert sum(outside) / len(outside) < 0.05


def test_dynamic_run_without_events_stays_at_rest(runs):
    folder, s = runs("steady")
    truth = rows(folder, "grid_truth.csv")
    for bus in truth[0]:
        if bus != "t":
            assert max(abs(float(r[bus]) - float(truth[0][bus])) for r in truth) < 1e-3
    assert s["dynamics"]["f_min_hz"] == pytest.approx(60, abs=0.01)


def test_line_trip_raises_no_alarm_and_leaves_the_line_out(runs):
    folder, _ = runs("line")
    after = [r for r in rows(folder, "cc_log.csv") if float(r["t"]) > 3.05]
    assert sum(int(r["first_alarm"]) for r in after) / len(after) < 0.05
    assert max(int(r["m"]) for r in after) == 93 and all(int(r["observable"]) for r in after)


@pytest.mark.parametrize("name, f_low, f_high", [("fault", 59.6, 59.8), ("generator", 59.4, 59.7)])
def test_dynamic_events(runs, name, f_low, f_high):
    folder, s = runs(name)
    assert f_low < s["dynamics"]["f_min_hz"] < f_high
    assert max(float(v) for r in rows(folder, "grid_truth.csv") for k, v in r.items() if k != "t") < 1.3


def test_run_records_what_produced_it(runs):
    folder, s = runs("control")
    origin = json.loads((folder / "provenance.json").read_text())
    assert all(origin["programs_sha256"].values()) and origin["inputs_sha256"]["topology.json"]
    assert origin["testbed"] == s["testbed"] and "--no-qlim" in origin["options"]
