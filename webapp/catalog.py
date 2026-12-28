"""What the testbed can do, in one place: the attacks with their settings, and ready-made scenarios.

The dashboard builds its form and scenario cards from this, and documentation/attacks.md is
generated from it (python webapp/catalog.py > documentation/attacks.md)."""

# settings of an attack: name in the scenario file -> label and input
FIELDS = {
    "target": {"label": "Target bus", "kind": "bus", "help": "Empty: the bus with the highest voltage; for commands the generator next to it; for replay all PMUs."},
    "fake": {"label": "Voltage shown to the control center (pu)", "kind": "number", "step": 0.01, "help": "Empty: 0.04 pu below the true value."},
    "ramp_s": {"label": "Build up over (s, 0 = at once)", "kind": "number", "step": 0.1, "default": 0},
    "delay_ms": {"label": "Extra delay (ms)", "kind": "number", "step": 10, "default": 100},
    "record_s": {"label": "Recording length (s)", "kind": "number", "step": 0.1, "help": "Empty: as long as possible before the attack."},
    "vset": {"label": "False setpoint (pu)", "kind": "number", "step": 0.01, "default": 1.12},
    "pmus": {"label": "PMUs at buses", "kind": "buses", "help": "Empty: the PMUs that see the target bus."},
    "drop_rate": {"label": "Share of frames lost (0-1)", "kind": "number", "step": 0.05, "default": 1},
    "period_s": {"label": "Repeat in bursts every (s, 0 = continuous)", "kind": "number", "step": 0.1, "default": 0},
    "burst_s": {"label": "Length of a burst (s)", "kind": "number", "step": 0.1, "default": 0.5},
    "angle_deg": {"label": "Angle error at the start (degrees)", "kind": "number", "step": 0.5, "default": 5},
    "drift_deg_s": {"label": "Growth of the angle error (degrees/s)", "kind": "number", "step": 0.1, "default": 0},
    "bias": {"label": "Relative error of the magnitude", "kind": "number", "step": 0.005, "default": 0.02},
    "noise": {"label": "Extra noise (relative)", "kind": "number", "step": 0.005, "default": 0.01},
    "load_pct": {"label": "Change of the loads (%)", "kind": "number", "step": 5, "default": 30},
    "load_buses": {"label": "Load buses", "kind": "buses", "help": "Empty: every load."},
    "switch_s": {"label": "Switch on and off every (s, 0 = stay on)", "kind": "number", "step": 0.5, "default": 0},
    "flood_mbps": {"label": "Rate of the flood (Mbit/s)", "kind": "number", "step": 5, "default": 50},
    "line": {"label": "Line (two buses)", "kind": "buses", "help": "Empty: the most loaded line that a PMU measures."},
    "status": {"label": "Reported state of the line", "kind": "choice", "choices": ["open", "closed"], "default": "open"},
}

GROUPS = ["Measurements", "Commands and feedback", "Network", "Grid", "Sensor faults"]

# type: (group, name, what it does, what to expect, settings)
_A = {
    "fdi-simple": ("Measurements", "False data injection, simple", "Changes the one measurement that shows the target voltage most directly.",
                   "The chi-square test finds it when other measurements contradict it (use redundant PMUs).", "target fake ramp_s"),
    "fdi-stealthy": ("Measurements", "False data injection, stealthy", "Changes every measurement that depends on the target voltage so that they still agree.",
                     "The chi-square test sees nothing; the power check over time finds it.", "target fake ramp_s"),
    "replay": ("Measurements", "Replay", "Records PMU frames and sends them again later, hiding what happens now.",
               "The chi-square test sees nothing; repeated frames give it away.", "target pmus record_s"),
    "gps-spoof": ("Measurements", "GPS spoofing", "Shifts the clock of a PMU, which turns all its phase angles. Magnitudes stay right.",
                  "Found quickly with redundant PMUs; a slow drift takes longer.", "target pmus angle_deg drift_deg_s"),
    "status-fake": ("Measurements", "False breaker status", "Reports a closed line as open, or a tripped line as closed.",
                    "Open: valid measurements are thrown away. Closed: a real outage looks like bad data.", "line status target"),
    "mitm": ("Measurements", "Man in the middle", "A hidden device on the line of one region rewrites PMU frames on the way. Needs the shared network.",
             "Unseen by the chi-square test if all PMUs around the target are in that region; the power check finds it.", "target fake ramp_s"),
    "delay": ("Network", "Delay PMU frames", "Holds back frames so that they miss the waiting time of the data concentrator.",
              "Incomplete PMU sets, less observability, control on hold.", "target pmus delay_ms"),
    "drop": ("Network", "Drop PMU frames", "Loses all or some frames of the target PMUs, continuously or in bursts.",
             "Incomplete PMU sets; with minimum placement the grid is not observable.", "target pmus drop_rate period_s burst_s"),
    "dos-flood": ("Network", "Flooding (denial of service)", "A rogue host fills the shared backbone link with useless traffic. Needs the shared network.",
                  "PMU frames are lost or late in every region; the control center goes blind.", "target flood_mbps"),
    "cmd-drop": ("Commands and feedback", "Drop commands", "Setpoints from the control center never reach the generator.",
                 "The voltage stays wrong; the control center retries and reports a missing acknowledgement.", "target"),
    "cmd-delay": ("Commands and feedback", "Delay commands", "Setpoints reach the generator late.", "The violation lasts longer.", "target delay_ms"),
    "cmd-inject": ("Commands and feedback", "Forge a command", "Sends a false setpoint to a generator in the name of the control center.",
                   "A voltage violation that the control center sees and corrects.", "target vset"),
    "coordinated": ("Commands and feedback", "Forged command, hidden", "Forges a setpoint and hides its effect with a stealthy false data injection.",
                    "The violation stays because the control center does not see it; the power check finds it.", "target vset"),
    "fb-fake": ("Commands and feedback", "False generator feedback", "Generator telemetry and acknowledgements show a false setpoint.",
                "The control center corrects from a wrong starting point.", "target vset"),
    "fb-drop": ("Commands and feedback", "Drop generator feedback", "Telemetry and acknowledgements never arrive.",
                "Commands work but are repeated and reported as not acknowledged.", "target"),
    "load-alter": ("Grid", "Load altering", "Changes many loads at once, as with hacked smart devices; can switch them on and off. Quasi-steady state only.",
                   "Low or high voltages in the grid itself; the power check reports the change of load.", "load_buses load_pct switch_s"),
    "sensor-bias": ("Sensor faults", "Wrong magnitude", "A PMU measures magnitudes with a fixed error (a fault, not an attack).",
                    "Found by the chi-square test with redundant PMUs.", "target pmus bias"),
    "sensor-stuck": ("Sensor faults", "Frozen measurement", "A PMU repeats its last value.", "The check for repeated frames finds it at once.", "target pmus"),
    "sensor-noise": ("Sensor faults", "Noisy measurement", "A PMU has much more noise than usual.", "Found by the chi-square test, depending on the noise.", "target pmus noise"),
}
ATTACKS = {k: {"group": g, "name": n, "text": t, "expect": e, "fields": f.split()} for k, (g, n, t, e, f) in _A.items()}

_AVR = {"type": "avr_fault", "bus": 49, "vset": 1.12, "t": 4}
# title, level, what happens, what to look for, scenario file content
_SHORT = {"type": "bus_fault", "bus": 16, "duration": 0.1, "t": 3}
_REG = {"type": "avr_fault", "bus": 30, "vset": 1.12, "t": 3}
_DYN = {"grid": "ieee39", "mode": "dynamic", "duration": 15}
SCENARIOS = [
    ("Short circuit", "basic", "A three-phase fault at bus 16, cleared after 0.1 s.",
     "The rotor angles swing up to about 90 degrees and settle; the frequency returns to 60 Hz.",
     {"name": "short-circuit-39", **_DYN, "event": _SHORT}),
    ("Fault cleared too late", "medium", "The same fault, but protection needs 0.2 s instead of 0.1 s.",
     "The first generator passes 180 degrees at about 3.9 s: machines fall out of step. Try 0.15 s to find the limit.",
     {"name": "late-clearing-39", **_DYN, "event": dict(_SHORT, duration=0.2)}),
    ("Loss of a power plant", "basic", "Generator 32 (650 MW) trips.",
     "The frequency falls to about 59.4 Hz until the governors catch it; it stays below 60 Hz.",
     {"name": "gen-trip-39", **_DYN, "event": {"type": "gen_trip", "bus": 32, "t": 3}}),
    ("The same loss with little inertia", "medium", "The machines have 40% of their inertia, as in a grid with much solar and wind power.",
     "The frequency falls about 2.5 times as fast and reaches its lowest point earlier and deeper. Compare both runs on the Results page.",
     {"name": "low-inertia-39", **_DYN, "event": {"type": "gen_trip", "bus": 32, "t": 3}, "dynamics": {"inertia": 0.4}}),
    ("Voltage regulator fault", "basic", "The regulator of generator 30 jumps to 1.12 pu.",
     "The voltage rises over seconds, not at once. The control center brings it back; it is outside the limits for about 3 s.",
     {"name": "regulator-39", **_DYN, "event": _REG}),
    ("Delay attack during a fault", "medium", "The same regulator fault, while an attacker delays the PMU data around bus 30.",
     "The control center is blind and holds back: the voltage climbs to about 1.16 pu and stays high for 10 s instead of 3 s.",
     {"name": "blind-39", **_DYN, "event": _REG, "attack": {"type": "delay", "target": 30, "start": 2, "end": 12}}),
    ("Short circuit in the IEEE 118 grid", "basic", "A three-phase fault at bus 49 of a grid with 54 machines, cleared after 0.1 s.",
     "The large grid settles quickly; voltages are back within the limits after about 1.7 s. Machine data are typical values.",
     {"name": "short-circuit-118", "grid": "ieee118", "mode": "dynamic", "duration": 12, "event": dict(_SHORT, bus=49)}),
    ("Loss of a power plant in the IEEE 118 grid", "medium", "Generator 10 (450 MW) trips.",
     "The frequency falls to about 59.4 Hz; some voltages stay outside the limits.",
     {"name": "gen-trip-118", "grid": "ieee118", "mode": "dynamic", "duration": 15, "event": {"type": "gen_trip", "bus": 10, "t": 3}}),
    ("Short circuit on a poor network", "medium", "The same fault while 20% of all PMU frames get lost.",
     "Almost no set of measurements is complete, so the control center rarely sees the whole grid and holds most commands. The machines still settle by themselves.",
     {"name": "fault-loss-39", **_DYN, "event": _SHORT, "network": {"loss": 0.2}}),
    ("Hidden line outage", "advanced", "Line 16-17 trips, but the PMUs are made to report it as closed.",
     "The outage looks like bad data: correct PMUs are removed and the grid is no longer observable.",
     {"name": "hidden-outage", "grid": "ieee39", "mode": "dynamic", "duration": 10, "pmu": {"placement": "redundant"},
      "event": {"type": "line_trip", "bus": 16, "to": 17, "t": 3}, "attack": {"type": "status-fake", "line": [16, 17], "status": "closed", "start": 3, "end": 8}}),
    ("Voltage control works", "basic", "The voltage regulator of generator 49 fails and drives the voltage to 1.12 pu.",
     "The control center sees it and sends a corrected setpoint within 0.5 s.",
     {"name": "avr-fault", "grid": "ieee118", "qlim": False, "event": _AVR}),
    ("Simple attack is detected", "basic", "The same fault, hidden by changing one measurement.",
     "With redundant PMUs the chi-square test removes the false PMU and control works as usual.",
     {"name": "fdi-simple", "grid": "ieee118", "qlim": False, "pmu": {"placement": "redundant"}, "event": _AVR,
      "attack": {"type": "fdi-simple", "target": 49, "fake": 1.02, "start": 4, "end": 9}}),
    ("Stealthy attack hides a fault", "medium", "A fault raises bus 49 to 1.10 pu; the attacker changes all measurements around it consistently.",
     "The control center does not act, so the voltage stays too high for 5.5 s instead of 0.5 s. Only the power check raises an alarm.",
     {"name": "fdi-stealthy", "grid": "ieee118", "qlim": False, "pmu": {"placement": "redundant"}, "event": dict(_AVR, vset=1.1),
      "attack": {"type": "fdi-stealthy", "target": 49, "fake": 1.02, "start": 3, "end": 9}}),
    ("Replay of a quiet period", "medium", "All PMU frames are replaced by a recording while the fault happens.",
     "The control center sees a healthy grid. Repeated frames give the replay away.",
     {"name": "replay", "grid": "ieee118", "qlim": False, "event": dict(_AVR, t=5), "attack": {"type": "replay", "start": 4, "end": 9}}),
    ("Flooded network", "medium", "A rogue host fills the backbone link that all PMUs share.",
     "Frames are lost and late, the grid is not observable, and control is on hold while the voltage is wrong.",
     {"name": "flood", "grid": "ieee118", "qlim": False, "network": {"topology": "shared"}, "event": dict(_AVR, t=5),
      "attack": {"type": "dos-flood", "start": 4, "end": 8}}),
    ("Man in the middle", "advanced", "A device on the line of one region rewrites PMU frames on the way.",
     "The control center sees 1.02 pu instead of 1.10 pu and does nothing. Look at the difference on the grid diagram.",
     {"name": "mitm", "grid": "ieee118", "qlim": False, "network": {"topology": "shared"}, "event": dict(_AVR, vset=1.1),
      "attack": {"type": "mitm", "target": 49, "fake": 1.02, "start": 3, "end": 9}}),
    ("Drifting GPS clock", "medium", "The clock of the PMU at bus 49 drifts away slowly.",
     "The angle error grows until the chi-square test finds it; see how long that takes for other drifts.",
     {"name": "gps-drift", "grid": "ieee118", "pmu": {"placement": "redundant"},
      "attack": {"type": "gps-spoof", "target": 49, "angle_deg": 0, "drift_deg_s": 0.3, "start": 3, "end": 9}}),
    ("Hacked smart loads", "medium", "All loads rise by 40% at once and switch on and off.",
     "Voltages sag in the real grid: this is not a false measurement, and the control center has to react.",
     {"name": "load-altering", "grid": "ieee118", "qlim": False, "attack": {"type": "load-alter", "load_pct": 40, "switch_s": 1.5, "start": 3, "end": 9}}),
    ("Attack in three stages", "advanced", "First delayed frames, then a forged setpoint, then a stealthy attack that hides it.",
     "Follow the stages on the timeline: which are found, how fast, and by which test?",
     {"name": "three-stages", "grid": "ieee118", "qlim": False, "duration": 16, "attack": {"type": "delay", "target": 49, "start": 2, "end": 5},
      "more_attacks": [{"type": "cmd-inject", "target": 49, "vset": 1.12, "start": 6, "end": 7}, {"type": "coordinated", "target": 66, "vset": 1.12, "start": 9, "end": 14}]}),
]
SCENARIOS = [{"title": t, "level": l, "text": x, "expect": e, "scenario": s, "dynamic": s.get("mode") == "dynamic"} for t, l, x, e, s in SCENARIOS]


def catalog():
    return {"groups": GROUPS, "attacks": ATTACKS, "fields": FIELDS, "scenarios": SCENARIOS}


def markdown():
    out = ["# Attacks and sensor faults", "",
           "Generated from `webapp/catalog.py`; change it there and run `python webapp/catalog.py > documentation/attacks.md`.", "",
           "Give one as `attack:` in a scenario file, further ones under `more_attacks:`, or use the form on the Experiments page.",
           "Every attack has a `start` and an `end` in seconds.", ""]
    for g in GROUPS:
        out += [f"## {g}", "", "| Type | What it does | What to expect | Settings |", "|---|---|---|---|"]
        out += [f"| `{k}` {a['name']} | {a['text']} | {a['expect']} | {', '.join(f'`{f}`' for f in a['fields'])} |" for k, a in ATTACKS.items() if a["group"] == g]
        out.append("")
    out += ["## Settings", "", "| Setting | Meaning | Default |", "|---|---|---|"]
    out += [f"| `{k}` | {f['label']}{'. ' + f['help'] if 'help' in f else ''} | {f.get('default', 'automatic')} |" for k, f in FIELDS.items()]
    out += ["", "## Ready-made scenarios", "", "| Scenario | Simulation | Level | What happens | What to look for |", "|---|---|---|---|---|"]
    out += [f"| {s['title']} | {'dynamic' if s['dynamic'] else 'quasi-steady'} | {s['level']} | {s['text']} | {s['expect']} |" for s in SCENARIOS]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(markdown(), end="")
