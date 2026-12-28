# Attacks and sensor faults

Generated from `webapp/catalog.py`; change it there and run `python webapp/catalog.py > documentation/attacks.md`.

Give one as `attack:` in a scenario file, further ones under `more_attacks:`, or use the form on the Experiments page.
Every attack has a `start` and an `end` in seconds.

## Measurements

| Type | What it does | What to expect | Settings |
|---|---|---|---|
| `fdi-simple` False data injection, simple | Changes the one measurement that shows the target voltage most directly. | The chi-square test finds it when other measurements contradict it (use redundant PMUs). | `target`, `fake`, `ramp_s` |
| `fdi-stealthy` False data injection, stealthy | Changes every measurement that depends on the target voltage so that they still agree. | The chi-square test sees nothing; the power check over time finds it. | `target`, `fake`, `ramp_s` |
| `replay` Replay | Records PMU frames and sends them again later, hiding what happens now. | The chi-square test sees nothing; repeated frames give it away. | `target`, `pmus`, `record_s` |
| `gps-spoof` GPS spoofing | Shifts the clock of a PMU, which turns all its phase angles. Magnitudes stay right. | Found quickly with redundant PMUs; a slow drift takes longer. | `target`, `pmus`, `angle_deg`, `drift_deg_s` |
| `status-fake` False breaker status | Reports a closed line as open, or a tripped line as closed. | Open: valid measurements are thrown away. Closed: a real outage looks like bad data. | `line`, `status`, `target` |
| `mitm` Man in the middle | A hidden device on the line of one region rewrites PMU frames on the way. Needs the shared network. | Unseen by the chi-square test if all PMUs around the target are in that region; the power check finds it. | `target`, `fake`, `ramp_s` |

## Commands and feedback

| Type | What it does | What to expect | Settings |
|---|---|---|---|
| `cmd-drop` Drop commands | Setpoints from the control center never reach the generator. | The voltage stays wrong; the control center retries and reports a missing acknowledgement. | `target` |
| `cmd-delay` Delay commands | Setpoints reach the generator late. | The violation lasts longer. | `target`, `delay_ms` |
| `cmd-inject` Forge a command | Sends a false setpoint to a generator in the name of the control center. | A voltage violation that the control center sees and corrects. | `target`, `vset` |
| `coordinated` Forged command, hidden | Forges a setpoint and hides its effect with a stealthy false data injection. | The violation stays because the control center does not see it; the power check finds it. | `target`, `vset` |
| `fb-fake` False generator feedback | Generator telemetry and acknowledgements show a false setpoint. | The control center corrects from a wrong starting point. | `target`, `vset` |
| `fb-drop` Drop generator feedback | Telemetry and acknowledgements never arrive. | Commands work but are repeated and reported as not acknowledged. | `target` |

## Network

| Type | What it does | What to expect | Settings |
|---|---|---|---|
| `delay` Delay PMU frames | Holds back frames so that they miss the waiting time of the data concentrator. | Incomplete PMU sets, less observability, control on hold. | `target`, `pmus`, `delay_ms` |
| `drop` Drop PMU frames | Loses all or some frames of the target PMUs, continuously or in bursts. | Incomplete PMU sets; with minimum placement the grid is not observable. | `target`, `pmus`, `drop_rate`, `period_s`, `burst_s` |
| `dos-flood` Flooding (denial of service) | A rogue host fills the shared backbone link with useless traffic. Needs the shared network. | PMU frames are lost or late in every region; the control center goes blind. | `target`, `flood_mbps` |

## Grid

| Type | What it does | What to expect | Settings |
|---|---|---|---|
| `load-alter` Load altering | Changes many loads at once, as with hacked smart devices; can switch them on and off. Quasi-steady state only. | Low or high voltages in the grid itself; the power check reports the change of load. | `load_buses`, `load_pct`, `switch_s` |

## Sensor faults

| Type | What it does | What to expect | Settings |
|---|---|---|---|
| `sensor-bias` Wrong magnitude | A PMU measures magnitudes with a fixed error (a fault, not an attack). | Found by the chi-square test with redundant PMUs. | `target`, `pmus`, `bias` |
| `sensor-stuck` Frozen measurement | A PMU repeats its last value. | The check for repeated frames finds it at once. | `target`, `pmus` |
| `sensor-noise` Noisy measurement | A PMU has much more noise than usual. | Found by the chi-square test, depending on the noise. | `target`, `pmus`, `noise` |

## Settings

| Setting | Meaning | Default |
|---|---|---|
| `target` | Target bus. Empty: the bus with the highest voltage; for commands the generator next to it; for replay all PMUs. | automatic |
| `fake` | Voltage shown to the control center (pu). Empty: 0.04 pu below the true value. | automatic |
| `ramp_s` | Build up over (s, 0 = at once) | 0 |
| `delay_ms` | Extra delay (ms) | 100 |
| `record_s` | Recording length (s). Empty: as long as possible before the attack. | automatic |
| `vset` | False setpoint (pu) | 1.12 |
| `pmus` | PMUs at buses. Empty: the PMUs that see the target bus. | automatic |
| `drop_rate` | Share of frames lost (0-1) | 1 |
| `period_s` | Repeat in bursts every (s, 0 = continuous) | 0 |
| `burst_s` | Length of a burst (s) | 0.5 |
| `angle_deg` | Angle error at the start (degrees) | 5 |
| `drift_deg_s` | Growth of the angle error (degrees/s) | 0 |
| `bias` | Relative error of the magnitude | 0.02 |
| `noise` | Extra noise (relative) | 0.01 |
| `load_pct` | Change of the loads (%) | 30 |
| `load_buses` | Load buses. Empty: every load. | automatic |
| `switch_s` | Switch on and off every (s, 0 = stay on) | 0 |
| `flood_mbps` | Rate of the flood (Mbit/s) | 50 |
| `line` | Line (two buses). Empty: the most loaded line that a PMU measures. | automatic |
| `status` | Reported state of the line | open |

## Ready-made scenarios

| Scenario | Simulation | Level | What happens | What to look for |
|---|---|---|---|---|
| Short circuit | dynamic | basic | A three-phase fault at bus 16, cleared after 0.1 s. | The rotor angles swing up to about 90 degrees and settle; the frequency returns to 60 Hz. |
| Fault cleared too late | dynamic | medium | The same fault, but protection needs 0.2 s instead of 0.1 s. | The first generator passes 180 degrees at about 3.9 s: machines fall out of step. Try 0.15 s to find the limit. |
| Loss of a power plant | dynamic | basic | Generator 32 (650 MW) trips. | The frequency falls to about 59.4 Hz until the governors catch it; it stays below 60 Hz. |
| The same loss with little inertia | dynamic | medium | The machines have 40% of their inertia, as in a grid with much solar and wind power. | The frequency falls about 2.5 times as fast and reaches its lowest point earlier and deeper. Compare both runs on the Results page. |
| Voltage regulator fault | dynamic | basic | The regulator of generator 30 jumps to 1.12 pu. | The voltage rises over seconds, not at once. The control center brings it back; it is outside the limits for about 3 s. |
| Delay attack during a fault | dynamic | medium | The same regulator fault, while an attacker delays the PMU data around bus 30. | The control center is blind and holds back: the voltage climbs to about 1.16 pu and stays high for 10 s instead of 3 s. |
| Short circuit in the IEEE 118 grid | dynamic | basic | A three-phase fault at bus 49 of a grid with 54 machines, cleared after 0.1 s. | The large grid settles quickly; voltages are back within the limits after about 1.7 s. Machine data are typical values. |
| Loss of a power plant in the IEEE 118 grid | dynamic | medium | Generator 10 (450 MW) trips. | The frequency falls to about 59.4 Hz; some voltages stay outside the limits. |
| Short circuit on a poor network | dynamic | medium | The same fault while 20% of all PMU frames get lost. | Almost no set of measurements is complete, so the control center rarely sees the whole grid and holds most commands. The machines still settle by themselves. |
| Hidden line outage | dynamic | advanced | Line 16-17 trips, but the PMUs are made to report it as closed. | The outage looks like bad data: correct PMUs are removed and the grid is no longer observable. |
| Voltage control works | quasi-steady | basic | The voltage regulator of generator 49 fails and drives the voltage to 1.12 pu. | The control center sees it and sends a corrected setpoint within 0.5 s. |
| Simple attack is detected | quasi-steady | basic | The same fault, hidden by changing one measurement. | With redundant PMUs the chi-square test removes the false PMU and control works as usual. |
| Stealthy attack hides a fault | quasi-steady | medium | A fault raises bus 49 to 1.10 pu; the attacker changes all measurements around it consistently. | The control center does not act, so the voltage stays too high for 5.5 s instead of 0.5 s. Only the power check raises an alarm. |
| Replay of a quiet period | quasi-steady | medium | All PMU frames are replaced by a recording while the fault happens. | The control center sees a healthy grid. Repeated frames give the replay away. |
| Flooded network | quasi-steady | medium | A rogue host fills the backbone link that all PMUs share. | Frames are lost and late, the grid is not observable, and control is on hold while the voltage is wrong. |
| Man in the middle | quasi-steady | advanced | A device on the line of one region rewrites PMU frames on the way. | The control center sees 1.02 pu instead of 1.10 pu and does nothing. Look at the difference on the grid diagram. |
| Drifting GPS clock | quasi-steady | medium | The clock of the PMU at bus 49 drifts away slowly. | The angle error grows until the chi-square test finds it; see how long that takes for other drifts. |
| Hacked smart loads | quasi-steady | medium | All loads rise by 40% at once and switch on and off. | Voltages sag in the real grid: this is not a false measurement, and the control center has to react. |
| Attack in three stages | quasi-steady | advanced | First delayed frames, then a forged setpoint, then a stealthy attack that hides it. | Follow the stages on the timeline: which are found, how fast, and by which test? |
