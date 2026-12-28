# Results of a run

Every experiment writes one folder, `/srv/cps/runs/<date>_<time>_<name>/`. The *Results* page
shows it, downloads it as a ZIP and prints a report. Times are simulated seconds, voltages are
per unit (pu), bus numbers are those of the grid file.

## summary.json

| Field | Meaning |
|---|---|
| `exit_codes`, `wall_time_s` | end of each program (0 = fine); real duration |
| `testbed` | version of the testbed that produced the run; details in `provenance.json` |
| `network.delivery_ratio` | share of the PMU frames that arrived at the PDC (late ones included) |
| `network.status_counts` | frames by fate, as `status` in `frames.csv` |
| `network.latency_ms` | delay of the frames that arrived; `p95`: 95 % were faster |
| `network.backbone_dropped`, `flood_packets`, `frames_rewritten` | shared network: packets lost in the backbone's queue, attack packets, frames changed in transit |
| `grid.true_violation_time_s` | **violation time**: time during which any bus was really outside `vmin`–`vmax`, in steps of `grid_step` |
| `grid.commands_applied` | commands that reached a generator and were applied, forged ones included |
| `gridpack.solve_ms_mean` / `_max` | GridPACK's own time per step |
| `dynamics.*` | dynamic mode: lowest and highest machine frequency, spread of the rotor angles; `tuning`: changes to the machine data, empty = none |
| `dynamics.response.*` | `in_step`: no machine more than 180° from the centre of inertia (`lost_t`: first time); `angle_max`; `f_low`, `f_end`: lowest and last system frequency; `rocof`: fastest change of the system frequency, over 0.1 s; `v_low`, `v_high`; `v_settled_t`: voltages within the limits from then on, empty = not at the end |
| `control_center.complete_sets_pct` | sets with data of all PMUs |
| `control_center.observable_pct` | sets from which every bus voltage could be computed |
| `control_center.se_mean_abs_err_pu` | mean error of the estimated voltages outside attacks |
| `control_center.false_alarm_rate_pct` | sets outside attacks in which the chi-square test failed; about 1 % is by design |
| `control_center.sets_with_true_violation_not_seen` | sets in which a bus really violated the limits and the control center saw no violation |
| `control_center.hold_reason_counts` | why no command was sent, see [control_center.md](control_center.md) |
| `commands.*` | acknowledged, repeated and lost commands |
| `attack.detection_rate_pct` | share of the sets during the attack in which the **chi-square test** failed |
| `attack.time_to_detect_s` | from the start of the attack to the first such set; empty = never |
| `attack.target_true_v_mean` / `target_seen_v_mean` | mean real voltage of the target during the attack, and what the control center believed |
| `attacks` | the detection figures per attack, if there were several |
| `checks.<check>` | the checks over time (below): `alarm_rate_pct` and `time_to_detect_s` during attacks, `other_alarms_pct` outside |

A detection rate near 1 % is the false alarm rate of the test, not a detection.

**The checks over time** look for what the chi-square test cannot see: `power` (the load of a
bus changes in an implausible way), `repeated` (noise that occurred before, as in a replay or a
stuck sensor), `breaker` (a line reported open that carries current). A value of 1 or more is an
alarm. A real load change of 30 % raises `power` as well: the check cannot tell it from
falsified data.

## CSV files

| File | One row per | Columns |
|---|---|---|
| `grid_truth.csv` | grid step | `t`, true voltage `v<bus>` of every bus |
| `grid_steps.csv` | grid step | solver, convergence, iterations, load, highest and lowest voltage, times, `q_limited` ([qlim.md](qlim.md)) |
| `grid_dynamics.csv` | grid step | dynamic mode: frequencies, rotor angles, generator power |
| `frames.csv` | PMU frame | frame number `k`, measurement time `t`, PMU, bus, `sent_t`, `arr_t`, `latency_ms`, `status`, `attacked` |
| `cc_log.csv` | set | `t`, `release_t` (PDC), `helics_t` (control center), PMUs, measurements `m`, `observable`; `first_J`, `first_threshold`, `first_alarm`: test before suspicious PMUs were removed; `J`, `threshold`, `alarm`: after; `removed_pmus`, extreme voltages, violations, commands, `hold_reason` |
| `cc_estimates.csv` | set | estimated voltage of every bus |
| `cc_received.csv` | set | voltage as measured by each PMU; empty = no frame |
| `cc_checks.csv` | set | level of each check over time and the bus or line it points to |
| `cc_commands.csv` | command event | issue, repetition, acknowledgement, timeout |
| `cc_telemetry.csv` | generator message | reported setpoint and reactive power |
| `commands_applied.csv` | command or grid event | when it was applied, value, reason |

`meta.json`, `*_config.json` hold the settings; `*.log`, `gridpack/` the output of the programs.

## Which figure answers which question?

| Question | Look at |
|---|---|
| Did the attack do harm? | `true_violation_time_s`, against the same run without the attack |
| Did the operator see it? | `target_true_v_mean` against `target_seen_v_mean`; `sets_with_true_violation_not_seen` |
| Was it detected, and how fast? | `attack.detection_rate_pct` **and** `checks`; `time_to_detect_s` |
| Was it the network? | `delivery_ratio`, `complete_sets_pct`, `observable_pct` |
| Is it chance? | repeat with other seeds: a *study* on the Experiments page gives the mean and spread |
