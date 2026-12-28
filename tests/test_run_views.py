"""Timeline, operator alarms and grid drawing."""
import numpy as np
import pytest

from cpslib import alarms, layout, timeline

ARGS = {"vmin": 0.94, "vmax": 1.08, "attack": "fdi-simple", "attack_start": 2, "attack_end": 4, "event": "avr:2:1.12:2"}


def test_timeline_order_and_intervals():
    meta = {"args": ARGS, "attacks": [{"type": "fdi-simple", "target_bus": 2, "window_s": [2, 4], "compromised_pmus": [2]}]}
    truth = [{"t": t, "v1": "1.0", "v2": v} for t, v in ((1, "1.0"), (2, "1.12"), (3, "1.12"), (4, "1.05"))]
    cc = [{"t": "1.9", "first_alarm": "1", "removed_pmus": ""}, {"t": "2.1", "first_alarm": "1", "removed_pmus": "2"}]
    applied = [{"t_applied": "2", "gen_bus": "2", "vset": "1.12", "reason": "event: AVR setpoint fault"},
               {"t_applied": "4", "gen_bus": "2", "vset": "1.05", "reason": "V2=1.120"}]
    out = timeline.build(meta, applied, cc, truth, [{"t": "5", "event": "unacknowledged", "id": "1", "gen_bus": "2"}])
    assert [(e["kind"], e["t"]) for e in out] == [("event", 2), ("attack", 2), ("violation", 2), ("alarm", 2.1),
                                                  ("command", 4), ("recovery", 4), ("unacknowledged", 5)]
    assert out[1]["end"] == 4 and out[2]["end"] == 4 and "0.100 s into" in out[3]["text"] and "bus 2 (1.120" in out[2]["text"]


def test_violation_to_the_end_of_the_run():
    out = timeline.build({"args": dict(ARGS, attack="none")}, [], [], [{"t": t, "v1": "0.9"} for t in (0, 1, 2)])
    assert [(e["kind"], e["t"], e["end"]) for e in out] == [("violation", 0, 2)]


def test_alarm_periods_and_severity():
    quiet = dict(alarm=0, removed=[], obs=1, complete=1, max_v=1.05, max_bus=1, min_v=1, min_bus=2)
    sets = [dict(quiet, t=k / 30) for k in range(90)]
    for k in range(30, 45):
        sets[k].update(max_v=1.09 if k < 35 else 1.12, max_bus=7, alarm=int(k != 33), removed=[9])
    sets[80].update(obs=0, max_v=1.5, complete=0.5)
    out = alarms.from_sets(sets, 0.94, 1.08)
    assert [(a["kind"], a["severity"]) for a in out] == [("overvoltage", "critical"), ("bad_data", "high"),
                                                         ("unobservable", "high"), ("missing", "medium")]
    assert out[0]["value"] == 1.12 and out[0]["t"] == 1 and out[0]["end"] == round(44 / 30, 3)
    assert out[2]["end"] is None            # still active when the data ends


def test_acknowledgement_is_kept_and_checked(tmp_path):
    alarms.acknowledge(str(tmp_path), ["bad_data@1.000", "../../x", "overvoltage:7@1.000"], 10)
    alarms.acknowledge(str(tmp_path), ["bad_data@1.000"], 20)
    assert alarms.acks(str(tmp_path)) == {"bad_data@1.000": 10, "overvoltage:7@1.000": 10}


def test_drawing(network_for):
    for case in (14, 118, 300):
        net = network_for(case)
        lines = list(zip(net.f, net.t))
        X = layout.bus_positions(net.n, lines)
        assert X.shape == (net.n, 2) and np.all((X >= 0) & (X <= 1)) and np.array_equal(X, layout.bus_positions(net.n, lines))
        d = np.sqrt(((X[:, None] - X[None]) ** 2).sum(-1))
        linked = np.mean([d[a, b] for a, b in lines])
        assert linked < 0.6 * d[np.triu_indices(net.n, 1)].mean()       # neighbours are drawn close together


@pytest.mark.parametrize("n, lines", [(4, [(0, 1), (2, 3)]), (6, [(0, 1), (1, 2), (3, 4), (4, 5)])])
def test_drawing_of_islands(n, lines):
    """Parts without a connection lie side by side, with a clear gap."""
    x = layout.bus_positions(n, lines)[:, 0]
    assert np.all(np.isfinite(x))
    a, b = sorted((x[:n // 2], x[n // 2:]), key=min)
    assert min(b) - max(a) > 0.3
