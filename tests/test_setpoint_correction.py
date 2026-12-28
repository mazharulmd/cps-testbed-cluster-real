"""Size and direction of the control center's voltage setpoint corrections."""
import pytest

from cpslib.control import corrected_setpoint

CTL = dict(vmin=0.94, vmax=1.08, step=0.01, margin=0.005, max_step=0.05, vset_min=0.95, vset_max=1.10)


def test_reported_fault_is_removed_with_one_command():
    # telemetry already shows the faulty 1.12; a 0.01 step used to give 1.10, still above the limit
    assert corrected_setpoint(1.12, 1.12, 1.12, CTL) == pytest.approx(1.075)


def test_old_telemetry_goes_below_the_last_known_setpoint():
    assert corrected_setpoint(1.12, 1.12, 1.025, CTL) == pytest.approx(1.015)


def test_generator_at_a_limit_is_corrected_from_the_voltage_it_holds():
    assert corrected_setpoint(1.09, 1.03, 1.06, CTL) == pytest.approx(1.015)
    assert corrected_setpoint(0.93, 1.00, 0.97, CTL) == pytest.approx(1.015)


@pytest.mark.parametrize("v", [1.081, 1.09, 1.15, 1.5])
@pytest.mark.parametrize("v_gen", [0.98, 1.05, 1.12])
def test_over_voltage_always_lowers(v, v_gen):
    new = corrected_setpoint(v, v_gen, 1.05, CTL)
    assert new <= 1.05 - 0.01 + 1e-12 and new >= CTL["vset_min"]


@pytest.mark.parametrize("v", [0.939, 0.93, 0.9, 0.5, 0.0])
@pytest.mark.parametrize("v_gen", [0.0, 0.9, 1.0])
def test_under_voltage_always_raises(v, v_gen):
    new = corrected_setpoint(v, v_gen, 1.0, CTL)
    assert 1.0 + 0.01 - 1e-12 <= new <= 1.05 + 1e-12


def test_short_circuit_gets_only_the_smallest_step():
    assert corrected_setpoint(0.2, 1.0, 1.0, CTL) == pytest.approx(1.01)
