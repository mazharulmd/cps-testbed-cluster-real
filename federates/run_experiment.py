#!/usr/bin/env python3
"""Run one CPS co-simulation experiment: GridPACK grid + NS-3 network + control center.

Example:
  run_experiment.py --case 118 --duration 10 --latency 10 --loss 0.01 \
      --attack fdi-stealthy --target 25 --fake 1.0 --attack-start 3 --attack-end 8

Results go to <out>/<run id>/: configs, federate logs, per-frame network records,
state estimation log, true grid state and summary.json.
"""
import argparse, csv, json, os, shutil, socket, subprocess, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cpslib.network import Network
from cpslib.placement import optimal_placement
from cpslib.pmu import PmuLayout
from cpslib.attack import plan_fdi
from cpslib.estimation import sigma_from_polar_noise
from cpslib.control import nearest_generators, default_ack_timeout, command_summary
from cpslib import cluster, detectors, provenance, response, wan
from cpslib.gridpack import PF_SERVER, DSF_SERVER

CASES_DIR = os.environ.get("CPS_CASES", os.path.join(HERE, "..", "cases"))
NS3_BIN = os.environ.get("CPS_NS3_BIN", "/opt/cps/ns-3/helicstest")
PY = sys.executable


# fields of an attack in a scenario file -> runner options
ATTACK_FIELDS = {"type": "attack", "target": "target", "fake": "fake", "start": "attack_start", "end": "attack_end",
                 "delay_ms": "attack_delay", "record_s": "record_s", "ramp_s": "ramp_s", "vset": "attack_vset",
                 "angle_deg": "attack_angle",
                 "drift_deg_s": "attack_drift",
                 "pmus": "attack_pmus",
                 "drop_rate": "drop_rate",
                 "period_s": "drop_period",
                 "burst_s": "drop_burst",
                 "bias": "sensor_bias",
                 "noise": "sensor_noise",
                 "load_pct": "load_pct",
                 "load_buses": "load_buses",
                 "switch_s": "load_switch",
                 "status": "attack_status",
                 "line": "attack_line",
                 "flood_mbps": "flood_mbps"}
ATTACK_DEFAULTS = {"attack": "none", "target": None, "fake": None, "attack_start": 3.0, "attack_end": 8.0,
                   "attack_delay": 100.0, "record_s": None, "ramp_s": 0.0, "attack_vset": 1.12,
                   "attack_angle": 5.0,
                   "attack_drift": 0.0,
                   "attack_pmus": None,
                   "drop_rate": 1.0,
                   "drop_period": 0.0,
                   "drop_burst": 0.5,
                   "sensor_bias": 0.02,
                   "sensor_noise": 0.01,
                   "load_pct": 30.0,
                   "load_buses": None,
                   "load_switch": 0.0,
                   "attack_status": 'open',
                   "attack_line": None,
                   "flood_mbps": 50.0}
ATTACKS = ["none", "fdi-simple", "fdi-stealthy", "drop", "delay", "replay", "cmd-drop", "cmd-delay", "cmd-inject",
           "coordinated",
           "gps-spoof",
           "sensor-bias",
           "sensor-stuck",
           "sensor-noise",
           "fb-fake",
           "fb-drop",
           "load-alter",
           "dos-flood",
           "mitm",
           "status-fake"]

# attacks on the measurements of chosen PMUs
PMU_ATTACKS = ("drop", "delay", "replay", "gps-spoof",
               "sensor-bias", "sensor-stuck", "sensor-noise")     # sensor-*: faults, not attacks


def bus_list(text):
    return [int(b) for b in text.split(",")]


def attack_options(text):
    """One --also-attack value -> the runner options of that attack."""
    try:
        given = json.loads(text)
        unknown = set(given) - set(ATTACK_FIELDS)
        if unknown:
            raise ValueError(f"unknown field {sorted(unknown)[0]}")
        if given.get("type") not in ATTACKS:
            raise ValueError(f"unknown attack type {given.get('type')}")
    except (ValueError, TypeError) as e:
        raise argparse.ArgumentTypeError(f"bad --also-attack: {e}")
    return dict(ATTACK_DEFAULTS, **{ATTACK_FIELDS[k]: v for k, v in given.items()})


def parse_args(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--case", default="14", help="IEEE case (14, 30, 39, 57, 118, 300) or a label for --grid")
    a.add_argument("--grid", default=None, help="directory of an uploaded grid (topology.json); overrides --case")
    a.add_argument("--mpi-np", type=int, default=None, help="GridPACK MPI ranks (default: cluster setting or 1)")
    a.add_argument("--helics-port", type=int, default=None, help="HELICS broker port (default: first free)")
    a.add_argument("--name", default="run")
    a.add_argument("--duration", type=float, default=10.0, help="simulated seconds")
    a.add_argument("--mode", default="qss", choices=["qss", "dynamic"],
                   help="qss = a power flow every grid step; dynamic = GridPACK dynamic simulation "
                        "(generators, exciters, governors) advanced every PMU frame")
    a.add_argument("--grid-step", type=float, default=None,
                   help="grid federate step (s); default 0.5 (qss) or one PMU frame (dynamic)")
    a.add_argument("--realtime", action="store_true",
                   help="run at the speed of the clock (as fast as possible otherwise)")
    a.add_argument("--dyn-step", type=float, default=0.005, help="largest integration step of the dynamic simulation (s, 0.0005..0.01)")
    a.add_argument("--inertia", type=float, default=1.0, help="dynamic: multiply every machine's inertia constant H (0.1..5)")
    a.add_argument("--damping", type=float, default=0.0, help="dynamic: damping added to every machine (pu torque per pu speed, 0..50)")
    a.add_argument("--avr-gain", type=float, default=1.0, help="dynamic: multiply every voltage regulator's gain (0.1..3)")
    a.add_argument("--governors", default="on", choices=["on", "off"], help="dynamic: speed governors of the turbines")
    a.add_argument("--rate", type=float, default=30.0, help="PMU reporting rate (frames/s)")
    a.add_argument("--noise-mag", type=float, default=0.001,
                   help="PMU relative magnitude noise std-dev (0..0.05; default: 0.001)")
    a.add_argument("--noise-ang", type=float, default=0.001,
                   help="PMU angle noise std-dev in radians (0..0.05; default: 0.001)")
    a.add_argument("--se-sigma", type=float, default=None,
                   help="override relative rectangular per-component noise std-dev (>0); "
                        "default: sqrt((noise_mag^2 + noise_ang^2)/2)")
    a.add_argument("--solver", default="gridpack", choices=["gridpack", "builtin"])
    a.add_argument("--no-qlim", dest="qlim", action="store_false",
                   help="disable generator reactive limits (default: enforced)")
    a.add_argument("--placement", type=int, default=1, choices=[1, 2],
                   help="1 = minimum PMUs for observability, 2 = every bus seen by two PMUs")
    a.add_argument("--latency", type=float, default=10.0, help="mean PMU->PDC link latency (ms)")
    a.add_argument("--latency-spread", type=float, default=0.5, help="links vary by +/- this fraction")
    a.add_argument("--jitter", type=float, default=2.0, help="per-frame random delay (ms)")
    a.add_argument("--loss", type=float, default=0.0, help="packet loss rate per link, 0-1")
    a.add_argument("--network", default="private", choices=["private", "shared"],
                   help="private = one link per PMU and generator; shared = regional routers and one backbone link")
    a.add_argument("--regions", type=int, default=4, help="shared network: number of regional routers")
    a.add_argument("--backbone-mbps", type=float, default=20.0, help="shared network: rate of the link to the control center")
    a.add_argument("--pdc-wait", type=float, default=20.0, help="PDC wait window (ms)")
    a.add_argument("--attack", default="none", choices=ATTACKS)
    a.add_argument("--target", type=int, default=None,
                   help="attacked bus (default: highest voltage; replay: all PMUs; cmd-*/coordinated: nearest generator)")
    a.add_argument("--fake", type=float, default=None, help="voltage the attacker wants the CC to see (pu)")
    a.add_argument("--attack-start", type=float, default=3.0)
    a.add_argument("--attack-end", type=float, default=8.0)
    a.add_argument("--attack-delay", type=float, default=100.0, help="extra delay for delay/cmd-delay (ms)")
    a.add_argument("--record-s", type=float, default=None, help="replay recording seconds (default: min(start, end-start))")
    a.add_argument("--ramp-s", type=float, default=0.0, help="FDI ramp seconds (default: step)")
    a.add_argument("--attack-vset", type=float, default=1.12, help="forged generator setpoint, 0.8-1.2 pu")
    a.add_argument("--attack-angle", type=float, default=5.0, help="gps-spoof: phase angle error at the start (degrees)")
    a.add_argument("--attack-drift", type=float, default=0.0, help="gps-spoof: growth of the angle error (degrees/s)")
    a.add_argument("--attack-pmus", type=bus_list, default=None, metavar="BUS,BUS", help="PMU buses to attack instead of those that see --target")
    a.add_argument("--drop-rate", type=float, default=1.0, help="drop: share of the frames lost, 0-1 (random)")
    a.add_argument("--drop-period", type=float, default=0.0, help="drop: repeat in bursts with this period (s; 0 = continuous)")
    a.add_argument("--drop-burst", type=float, default=0.5, help="drop: length of each burst (s)")
    a.add_argument("--sensor-bias", type=float, default=0.02, help="sensor-bias: relative magnitude error of the PMU")
    a.add_argument("--sensor-noise", type=float, default=0.01, help="sensor-noise: extra relative noise std-dev")
    a.add_argument("--load-pct", type=float, default=30.0, help="load-alter: change of the attacked loads (percent)")
    a.add_argument("--load-buses", type=bus_list, default=None, metavar="BUS,BUS", help="load-alter: load buses (default: all)")
    a.add_argument("--load-switch", type=float, default=0.0, help="load-alter: switch on and off every so many seconds (0 = stay on)")
    a.add_argument("--attack-status", choices=["open", "closed"], default="open", help="status-fake: the false state reported for the line")
    a.add_argument("--attack-line", type=bus_list, default=None, metavar="BUS,BUS", help="status-fake: the two ends of the line (default: the most loaded one a PMU measures)")
    a.add_argument("--flood-mbps", type=float, default=50.0, help="dos-flood: rate of the flood (Mbit/s)")
    a.add_argument("--bdd", default="on", choices=["on", "off"], help="chi-square bad data detection")
    a.add_argument("--control", default="on", choices=["on", "off"])
    a.add_argument("--telemetry-s", type=float, default=2.0, help="generator setpoint telemetry interval (s; default 2)")
    a.add_argument("--ack-timeout-s", type=float, default=None,
                   help="command ack timeout (s; default twice the expected maximum application round trip)")
    a.add_argument("--vmin", type=float, default=0.94)
    a.add_argument("--vmax", type=float, default=1.08)
    a.add_argument("--event", default="none",
                   help="none | avr:<gen bus>:<vset>:<t> | load:<bus>:<percent>:<t> (qss) | "
                        "fault:<bus>:<duration s>:<t> | line:<from>:<to>:<t> | gen:<bus>:<t> (dynamic)")
    a.add_argument("--also-event", action="append", default=[], metavar="EVENT",
                   help="a further grid event, same format as --event (repeatable)")
    a.add_argument("--also-attack", action="append", default=[], metavar="JSON", type=attack_options,
                   help='a further attack, e.g. \'{"type": "delay", "target": 49, "start": 5, "end": 8}\'; the '
                        "fields of a scenario file's attack (repeatable)")
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--out", default=os.environ.get("CPS_RESULTS", os.path.join(HERE, "..", "results", "runs")))
    args = a.parse_args(argv)
    for name in ("noise_mag", "noise_ang"):
        if not 0 <= getattr(args, name) <= 0.05:
            a.error(f"--{name.replace('_', '-')} must be finite and within 0..0.05")
    for name, lo, hi in (("dyn_step", 0.0005, 0.01), ("inertia", 0.1, 5), ("damping", 0, 50), ("avr_gain", 0.1, 3)):
        if not lo <= getattr(args, name) <= hi:
            a.error(f"--{name.replace('_', '-')} must be within {lo}..{hi}")
    if args.se_sigma is not None and not (np.isfinite(args.se_sigma) and args.se_sigma > 0):
        a.error("--se-sigma must be finite and >0")
    for name in ("telemetry_s", "ack_timeout_s"):
        value = getattr(args, name)
        if value is not None and not (np.isfinite(value) and value > 0):
            a.error(f"--{name.replace('_', '-')} must be finite and >0")
    return args


def parse_event(text):
    """--event value -> event dict (see --help)."""
    if text in (None, "", "none"):
        return {"type": "none"}
    f = text.split(":")
    try:
        if f[0] == "avr":
            return {"type": "avr_fault", "bus": int(f[1]), "vset": float(f[2]), "t": float(f[3])}
        if f[0] == "load":
            return {"type": "load_step", "bus": int(f[1]), "pct": float(f[2]), "t": float(f[3])}
        if f[0] == "fault":
            return {"type": "bus_fault", "bus": int(f[1]), "duration": float(f[2]), "t": float(f[3])}
        if f[0] == "line":
            return {"type": "line_trip", "from": int(f[1]), "to": int(f[2]), "t": float(f[3])}
        if f[0] == "gen":
            return {"type": "gen_trip", "bus": int(f[1]), "t": float(f[2])}
    except (IndexError, ValueError):
        pass
    raise SystemExit(f"bad --event '{text}' (see --help)")


def new_run_dir(out, name):
    """A folder of its own for this run, also when several with the same name start in the same second."""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    for k in range(1, 1000):
        run_id = f"{stamp}_{name}" + (f"-{k}" if k > 1 else "")
        try:
            os.makedirs(os.path.join(out, run_id))
            return run_id, os.path.abspath(os.path.join(out, run_id))
        except FileExistsError:
            continue
    raise SystemExit("[RUN] no free run folder")


def case_dir(args):
    return os.path.abspath(args.grid or os.path.join(CASES_DIR, f"ieee{args.case}"))


def free_port(base):
    """First broker port base + 100k not in use here (brokers of parallel runs are spaced
    apart because each HELICS core takes a few ports above its broker's)."""
    for k in range(50):
        port = base + 100 * k
        with socket.socket() as s:
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    raise RuntimeError("no free HELICS port")


def wait_for_port(port, seconds=15):
    """A given broker port can still be in use for a moment, by an earlier run or another program."""
    end = time.monotonic() + seconds
    while True:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("0.0.0.0", port))
                return
            except OSError:
                if time.monotonic() > end:
                    raise SystemExit(f"[RUN] port {port} for the HELICS broker is used by another program")
        time.sleep(0.3)


def operating_point(net, events):
    """Setpoints (dict) and loads (None = base case) with these events in effect."""
    vset, pd, qd = {}, None, None
    for e in sorted(events, key=lambda e: e.get("t", 0)):
        if e["type"] == "avr_fault":
            vset[e["bus"]] = e["vset"]
        elif e["type"] == "load_step":
            if pd is None:
                pd = np.array([b["pd"] for b in net.buses]); qd = np.array([b["qd"] for b in net.buses])
            i = net.idx[e["bus"]]
            pd[i] *= 1 + e["pct"] / 100; qd[i] *= 1 + e["pct"] / 100
    return vset, pd, qd


def false_status(layout, V, line, near=None):
    """PMUs and channels whose breaker status bits must be changed to misreport one line."""
    net = layout.net
    if line is None:
        currents = [(abs((layout.H[layout.row[(p, c)]] @ V)[0]), br) for p, pm in enumerate(layout.pmus)
                    for c, (kind, br, _) in enumerate(pm["channels"])
                    if kind == "I" and (near is None or near in (net.bus_ids[net.f[br]], net.bus_ids[net.t[br]]))]
        if not currents:
            raise ValueError(f"no PMU measures a line at bus {near}")
        br = max(currents)[1]
        line = [net.bus_ids[net.f[br]], net.bus_ids[net.t[br]]]
    if any(b not in net.idx for b in line) or not (branches := layout.branches_between(*line)):
        raise ValueError(f"there is no line {line[0]}-{line[1]}")
    channels = {pm["bus"]: [c for c, (kind, br, _) in enumerate(pm["channels"]) if kind == "I" and br in branches]
                for pm in layout.pmus}
    channels = {b: c for b, c in channels.items() if c}
    if not channels:
        raise ValueError(f"no PMU measures line {line[0]}-{line[1]}, so nobody reports its breakers")
    return {"targets": sorted(channels), "channels": channels, "line": list(line)}


def build_attack(args, layout, V0, event):
    """Pure attack config/plan/target builder; no HELICS or run directory.

    A null replay target selects all PMUs; an explicit bus selects its observers.
    Command targets default to the nearest generator to the default FDI target.
    Legacy dictionaries omit new optional keys when their behavior is unchanged.
    """
    net = layout.net
    events = [event] if isinstance(event, dict) else list(event)
    record_s = getattr(args, "record_s", None)
    ramp_s = getattr(args, "ramp_s", 0)
    forged = getattr(args, "attack_vset", 1.12)
    qlim = getattr(args, "qlim", True)
    if args.attack != "none" and (args.attack_start < 0 or args.attack_end <= args.attack_start):
        raise ValueError("attack end must be after attack start, and start >= 0")
    if not np.isfinite(ramp_s) or ramp_s < 0:
        raise ValueError("ramp_s must be >= 0")
    if not np.isfinite(forged) or not 0.8 <= forged <= 1.2:
        raise ValueError("attack vset must be between 0.8 and 1.2 pu")
    if record_s is not None and (not np.isfinite(record_s) or not 0 < record_s <= args.attack_start):
        raise ValueError("record_s must be > 0 and <= attack start")
    if args.attack == "replay" and args.attack_start <= 0:
        raise ValueError("replay record_s requires attack start > 0")
    # the attacker plans against the operating point it will face (including the event)
    V_plan = V0
    if any(e["type"] in ("avr_fault", "load_step") for e in events):
        vset, pd, qd = operating_point(net, events)
        V_plan, _, _ = net.solve_pf(pd, qd, vset=vset, qlim=qlim)
    target = args.target or net.bus_ids[int(np.argmax(np.abs(V_plan)))]
    if args.attack.startswith(("cmd-", "fb-")) or args.attack == "coordinated":
        gens = {g["bus"] for g in net.gens if g["status"]}
        if args.target is None:
            target = nearest_generators(net, gens).get(target)
        else:
            target = args.target
        if target not in gens:
            raise ValueError(f"attack '{args.attack}' needs an in-service generator bus; target {target} is not a generator bus")
    elif target not in net.idx:
        raise ValueError(f"target bus {target} is not in the grid")
    attack = {"type": "none"}
    plan = None
    if args.attack.startswith("fdi"):
        fake = args.fake if args.fake is not None else round(abs(V_plan[net.idx[target]]) - 0.04, 3)
        plan = plan_fdi(layout, V_plan, target, fake, mode=args.attack.split("-")[1])
        attack = {"type": "fdi", "targets": plan["compromised_pmus"], "deltas": plan["deltas"],
                  "ref": plan["ref"], "v_fake": fake}
        if ramp_s:
            attack["ramp_s"] = ramp_s
    elif args.attack in ("dos-flood", "mitm") and not getattr(layout, "region", None):
        raise ValueError(f"attack '{args.attack}' needs --network shared (it attacks links that several PMUs share)")
    elif args.attack == "dos-flood":
        # a rogue host in the target's region fills the backbone link that all PMU frames use
        attack = {"type": "dos-flood", "targets": [], "region": layout.region[target], "flood_mbps": args.flood_mbps}
    elif args.attack == "mitm":
        # a hidden device on the line of one region rewrites frames on the way: the stealthy
        # change of the target voltage, but only in the PMUs whose frames pass there
        fake = args.fake if args.fake is not None else round(abs(V_plan[net.idx[target]]) - 0.04, 3)
        plan = plan_fdi(layout, V_plan, target, fake, mode="stealthy")
        region = layout.region[target]
        needed = plan["compromised_pmus"]
        plan["deltas"] = {b: d for b, d in plan["deltas"].items() if layout.region[b] == region}
        if not plan["deltas"]:
            raise ValueError(f"no PMU that sees bus {target} is in its region; choose another target")
        plan.update(mode="mitm", compromised_pmus=sorted(plan["deltas"]), out_of_reach=sorted(set(needed) - set(plan["deltas"])))
        if plan["ref"] and plan["ref"]["bus"] not in plan["deltas"]:
            plan["ref"] = None
        attack = {"type": "mitm", "region": region, "targets": plan["compromised_pmus"], "deltas": plan["deltas"],
                  "ref": plan["ref"], "v_fake": fake, "ramp_s": ramp_s}
    elif args.attack == "status-fake":
        attack = {"type": "status-fake", "status": args.attack_status,
                  **false_status(layout, V_plan, args.attack_line, args.target)}
    elif args.attack in PMU_ATTACKS:
        # attack the PMUs that observe the target bus (its own and its neighbours')
        col = np.abs(layout.column(net.idx[target])) > 1e-9
        obs = sorted({layout.pmus[p]["bus"] for (p, c), r in layout.row.items() if col[r]})
        chosen = getattr(args, "attack_pmus", None)
        if chosen:
            missing = sorted(set(chosen) - {pm["bus"] for pm in layout.pmus})
            if missing:
                raise ValueError(f"no PMU at bus {missing[0]}; PMUs are at "
                                 f"{', '.join(str(pm['bus']) for pm in layout.pmus)}")
            obs = sorted(set(chosen))
        attack = {"type": args.attack, "targets": obs, "delay_ms": args.attack_delay}
        if args.attack == "drop":
            if not 0 < args.drop_rate <= 1 or args.drop_period < 0 or args.drop_burst <= 0:
                raise ValueError("drop rate must be in (0, 1], the period >= 0 and the burst > 0")
            if args.drop_rate < 1:
                attack["drop_rate"] = args.drop_rate
            if args.drop_period:
                attack.update(period_s=args.drop_period, burst_s=args.drop_burst)
        if args.attack == "replay":
            attack = {"type": "replay", "targets": obs if args.target is not None or chosen else
                      sorted(pm["bus"] for pm in layout.pmus),
                      "record_s": record_s if record_s is not None else
                      min(args.attack_start, args.attack_end - args.attack_start)}
        elif args.attack.startswith("sensor-"):
            one = obs if chosen else [target] if target in obs else obs[:1]
            attack = {"type": args.attack, "targets": one}
            if args.attack != "sensor-stuck":
                kind = args.attack.split("-")[1]
                attack[kind] = getattr(args, f"sensor_{kind}")
        elif args.attack == "gps-spoof":
            # one receiver is spoofed: the PMU at the target, or the first one that sees it
            one = obs if chosen else [target] if target in obs else obs[:1]
            attack = {"type": "gps-spoof", "targets": one, "angle_deg": args.attack_angle,
                      "drift_deg_s": args.attack_drift}
    elif args.attack == "load-alter":
        loads = {b["id"] for b in net.buses if b["pd"] or b["qd"]}
        buses = sorted(set(args.load_buses or loads))
        if set(buses) - loads:
            raise ValueError(f"bus {min(set(buses) - loads)} has no load")
        if args.load_switch < 0:
            raise ValueError("load switching time must be >= 0")
        # carried out by the grid federate: compromised smart loads, not network traffic
        attack = {"type": "load-alter", "targets": [], "loads": buses, "pct": args.load_pct, "switch_s": args.load_switch}
    elif args.attack.startswith(("cmd-", "fb-")) or args.attack == "coordinated":
        attack = {"type": args.attack, "targets": [], "gen_targets": [target]}
        if args.attack in ("cmd-drop", "cmd-delay"):
            attack["delay_ms"] = args.attack_delay
        elif args.attack != "fb-drop":
            attack["vset"] = forged
        if args.attack == "coordinated":
            # Use only events already in effect before the forgery. The forged
            # setpoint overrides an earlier AVR fault at the same generator.
            vset, pd, qd = operating_point(
                net, [e for e in events if e.get("t", float("inf")) < args.attack_start])
            pre, _, ok_pre = net.solve_pf(pd, qd, vset=vset, qlim=qlim)
            vset[target] = forged
            after, _, ok_after = net.solve_pf(pd, qd, vset=vset, qlim=qlim)
            if not ok_pre or not ok_after:
                raise ValueError("coordinated attack power flow did not converge")
            fake = float(abs(pre[net.idx[target]]))
            plan = plan_fdi(layout, after, target, fake, mode="stealthy")
            attack.update(targets=plan["compromised_pmus"], deltas=plan["deltas"], ref=plan["ref"], v_fake=fake)
    attack.update(start=args.attack_start, end=args.attack_end)
    return attack, plan, target


def build_configs(args, run_dir, cl, port):
    se_sigma = args.se_sigma if args.se_sigma is not None else sigma_from_polar_noise(
        args.noise_mag, args.noise_ang)
    topo_path = os.path.join(case_dir(args), "topology.json")
    topo = json.load(open(topo_path))
    net = Network(topo)
    rng = np.random.default_rng(args.seed)
    pmu_buses, _ = optimal_placement(net, args.placement)
    layout = PmuLayout(net, pmu_buses)
    if args.network == "shared":
        if args.regions < 1 or not args.backbone_mbps > 0:
            raise ValueError("the shared network needs at least one region and a backbone rate above 0")
        layout.region = wan.regions(net, args.regions)
    V0, _, _ = net.solve_pf(qlim=args.qlim)
    event = parse_event(args.event)
    more_events = [e for e in map(parse_event, args.also_event) if e["type"] != "none"]
    events = [event] + more_events
    attack, plan, target = build_attack(args, layout, V0, events)
    planned = [(attack, plan, target)] + [
        build_attack(argparse.Namespace(**dict(vars(args), **extra)), layout, V0, events)
        for extra in args.also_attack if extra["attack"] != "none"]
    kinds = [args.attack] + [x["attack"] for x in args.also_attack if x["attack"] != "none"]

    def link_delay():
        return round(args.latency * rng.uniform(1 - args.latency_spread, 1 + args.latency_spread), 3)

    gens = sorted({g["bus"] for g in topo["gens"] if g["status"]})
    ns3 = {"outdir": run_dir, "duration": args.duration, "rate": args.rate, "seed": args.seed,
           "pdc_wait_ms": args.pdc_wait, "proc_ms": 2.0, "jitter_ms": args.jitter, "loss": args.loss,
           "access_rate": "10Mbps", "noise": {"mag": args.noise_mag, "ang": args.noise_ang}, "attack": attack,
           "pmus": [{"id": pm["id"], "bus": pm["bus"], "nch": len(pm["channels"]), "delay_ms": link_delay()}
                    for pm in layout.pmus],
           "gens": [{"bus": g, "delay_ms": link_delay()} for g in gens],
           "helics_core_init": cluster.core_init(cl, cl["placement"].get("ns3", cl["head"]), port)}
    if len(planned) > 1:
        ns3["more_attacks"] = [a for a, _, _ in planned[1:]]
    if args.network == "shared":
        ns3["shared"] = {"regions": max(layout.region.values()) + 1, "backbone_mbps": args.backbone_mbps, "queue_packets": 100}
        for x in ns3["pmus"] + ns3["gens"]:
            x["region"] = layout.region[x["bus"]]
    grid_step = args.grid_step if args.grid_step is not None else (1 / args.rate if args.mode == "dynamic" else 0.5)
    ack_timeout = args.ack_timeout_s if args.ack_timeout_s is not None else default_ack_timeout(
        max((g["delay_ms"] for g in ns3["gens"]), default=0), grid_step, args.rate)
    ns3["telemetry_s"] = args.telemetry_s
    run = {"outdir": run_dir, "topology": topo_path, "grid_dir": case_dir(args), "case": args.case,
           "duration": args.duration, "mode": args.mode, "dyn_step": args.dyn_step, "grid_step": grid_step,
           "machines": {"inertia": args.inertia, "damping": args.damping, "avr_gain": args.avr_gain, "governors": args.governors == "on"},
           "seed": args.seed, "rate": args.rate, "realtime": args.realtime, "solver": args.solver, "pmu_buses": pmu_buses,
           "load": {"amplitude": 0.02, "period": 20.0, "walk": 0.002}, "event": event,
           "se_sigma": se_sigma, "bdd_alpha": 0.01, "bdd": args.bdd == "on",
           "control": {"enabled": args.control == "on", "vmin": args.vmin, "vmax": args.vmax, "step": 0.01,
                       "margin": 0.005, "max_step": 0.05,
                       "deadband": 0.003, "cooldown": 1.0, "vset_min": 0.95, "vset_max": 1.10,
                       "telemetry_s": args.telemetry_s, "ack_timeout_s": ack_timeout},
           "mpi": {"np": args.mpi_np, "hostfile": cl["mpi"].get("hostfile") if cl["nodes"] else None},
           "helics_port": port, "helics_core_init": cluster.core_init(cl, cl["placement"].get("grid", cl["head"]), port),
           "cc_core_init": cluster.core_init(cl, cl["placement"].get("cc", cl["head"]), port),
           "qlim": args.qlim}
    if more_events:
        run["more_events"] = more_events
    load_attacks = [a for a, _, _ in planned if a["type"] == "load-alter"]
    if load_attacks:
        if args.mode == "dynamic":
            raise SystemExit("load-altering attacks are available in the quasi-steady-state mode only")
        run["load_attacks"] = load_attacks
    for e in events:
        if args.mode == "dynamic" and e["type"] == "load_step":
            raise SystemExit("load steps are available in the quasi-steady-state mode only")
        if args.mode == "qss" and e["type"] in ("bus_fault", "line_trip", "gen_trip"):
            raise SystemExit(f"{e['type'].replace('_', ' ')} events need --mode dynamic")
    meta = {"args": vars(args), "target_bus": target, "attack_plan": plan,
            "attacks": [{"type": k, "target_bus": tgt, "window_s": [a["start"], a["end"]],
                         "compromised_pmus": p["compromised_pmus"] if p else a.get("targets", []),
                         "generator_targets": a.get("gen_targets", []),
                         **{x: a[x] for x in ("loads", "line", "status", "region") if x in a}}
                        for k, (a, p, tgt) in zip(kinds, planned) if k != "none"],
            "grid_name": grid_name(args, topo),
            "cluster": {"placement": {r: cl["placement"].get(r, cl["head"]) for r in ("broker", "grid", "ns3", "cc")},
                        "mpi_np": args.mpi_np, "mpi_hosts": [n["host"] for n in cl["nodes"]], "helics_port": port},
            "pmus": layout.describe(), "n_buses": net.n, "n_branches": len(net.branches),
            "n_gens": len(gens), "base_case_max_v": float(np.abs(V0).max()),
            "control_center": {"se_sigma": se_sigma, "telemetry_s": args.telemetry_s, "ack_timeout_s": ack_timeout}}
    for name, obj in (("ns3_config.json", ns3), ("run_config.json", run), ("meta.json", meta)):
        with open(os.path.join(run_dir, name), "w") as fh:
            json.dump(obj, fh, indent=1)
    return meta


def grid_name(args, topo):
    if args.grid:
        return topo.get("name") or os.path.basename(os.path.normpath(args.grid))
    return f"IEEE {args.case}-bus"


def run_federation(run_dir, cl, port):
    """Start the broker, the three federates and the observer on their nodes; stop all if one fails."""
    where = {r: cl["placement"].get(r, cl["head"]) for r in ("broker", "grid", "ns3", "cc")}
    where["observer"] = where["broker"]      # the live dashboard reads its output on the head
    cfg = os.path.join(run_dir, "run_config.json")
    cc_cfg = os.path.join(run_dir, "cc_config.json")
    run = json.load(open(cfg))
    json.dump(dict(run, helics_core_init=run["cc_core_init"]), open(cc_cfg, "w"), indent=1)
    obs_cfg = os.path.join(run_dir, "observer_config.json")
    json.dump(dict(run, helics_core_init=cluster.core_init(cl, where["observer"], run["helics_port"])),
              open(obs_cfg, "w"), indent=1)
    argv = {
        "broker": cluster.broker_args(port),
        "grid": [PY, os.path.join(HERE, "grid_fed.py"), cfg],
        "cc": [PY, os.path.join(HERE, "cc_fed.py"), cc_cfg],
        "ns3": [NS3_BIN, f"--config={os.path.join(run_dir, 'ns3_config.json')}"],
        "observer": [PY, os.path.join(HERE, "observer_fed.py"), obs_cfg],
    }
    logs = {n: open(os.path.join(run_dir, f"{n}.log"), "w") for n in argv}
    procs = {}
    for n in ("broker", "grid", "cc", "ns3", "observer"):
        procs[n] = cluster.launch(where[n], argv[n], logs[n], HERE)
        if n == "broker":
            time.sleep(0.5)
    t0 = time.time()
    codes = {}
    # if one federate fails the others would wait forever for it, so stop them all
    while len(codes) < len(procs):
        for n, p in procs.items():
            if n not in codes and p.poll() is not None:
                codes[n] = p.returncode
        failed = [n for n, c in codes.items() if c != 0]
        if failed or time.time() - t0 > 900:
            for n, p in procs.items():
                if n not in codes:
                    p.kill(); p.wait()
                    codes[n] = "killed" if failed else "timeout"
                    cluster.kill_remote(where[n], run_dir)
        time.sleep(0.2)
    for f in logs.values():
        f.close()
    return codes, time.time() - t0


def read_csv(path):
    with open(path) as fh:
        return list(csv.DictReader(fh))


def analyze(run_dir, meta, codes, wall):
    args = meta["args"]
    s = {"name": args["name"], "case": meta["grid_name"], "exit_codes": codes, "wall_time_s": round(wall, 1),
         "cluster": meta["cluster"], "testbed": meta.get("testbed")}
    ns3 = json.load(open(os.path.join(run_dir, "ns3_summary.json")))
    s["network"] = ns3
    truth = read_csv(os.path.join(run_dir, "grid_truth.csv"))
    steps = read_csv(os.path.join(run_dir, "grid_steps.csv"))
    cc = read_csv(os.path.join(run_dir, "cc_log.csv"))
    est = read_csv(os.path.join(run_dir, "cc_estimates.csv"))
    applied = read_csv(os.path.join(run_dir, "commands_applied.csv"))
    vmax, vmin = args["vmax"], args["vmin"]
    tgt = meta["target_bus"]
    tt = np.array([float(r["t"]) for r in truth])

    def true_at(t, bus):
        i = int(np.searchsorted(tt, t + 1e-9) - 1)
        return float(truth[max(i, 0)][f"v{bus}"])

    viol_steps = [r for r in truth if any(not (vmin <= float(v) <= vmax) for k, v in r.items() if k != "t")]
    s["grid"] = {"steps": len(steps), "solver_used": sorted({r["solver"] for r in steps}),
                 "all_converged": all(r["converged"] == "True" for r in steps),
                 "true_violation_time_s": round(len(viol_steps) * args["grid_step"], 3),
                 "first_violation_t": float(viol_steps[0]["t"]) if viol_steps else None,
                 "last_violation_t": float(viol_steps[-1]["t"]) if viol_steps else None,
                 "commands_applied": len([r for r in applied if not r["reason"].startswith("event")])}
    gp = [float(r["gridpack_solve_ms"]) for r in steps if r.get("gridpack_solve_ms")]
    sv = [float(r["solve_ms"]) for r in steps if r.get("solve_ms")]
    dyn_path = os.path.join(run_dir, "grid_dynamics.csv")
    if os.path.exists(dyn_path):
        dyn = read_csv(dyn_path)
        info = json.load(open(os.path.join(run_dir, "dynamics.json"))) if os.path.exists(os.path.join(run_dir, "dynamics.json")) else {}
        fmin = min(dyn, key=lambda r: float(r["f_min_hz"])) if dyn else None
        fmax = max(dyn, key=lambda r: float(r["f_max_hz"])) if dyn else None
        s["dynamics"] = {
            "machine_data": info.get("source"), "machines": info.get("machines"), "tuning": info.get("tuning"),
            "integration_step_ms": round(1000 * info["dt"], 4) if info.get("dt") else None,
            "f_min_hz": round(float(fmin["f_min_hz"]), 4) if fmin else None,
            "f_min_t": float(fmin["t"]) if fmin else None, "f_min_gen": fmin["f_min_gen"] if fmin else None,
            "f_max_hz": round(float(fmax["f_max_hz"]), 4) if fmax else None,
            "f_final_hz": round(float(dyn[-1]["f_coi_hz"]), 4) if dyn else None,
            "angle_spread_initial_deg": round(float(dyn[0]["angle_spread_deg"]), 2) if dyn else None,
            "angle_spread_max_deg": round(max(float(r["angle_spread_deg"]) for r in dyn), 2) if dyn else None,
            "angle_spread_final_deg": round(float(dyn[-1]["angle_spread_deg"]), 2) if dyn else None}
        found = response.from_files(run_dir, meta) if dyn else None
        s["dynamics"]["response"] = found and found["measures"]
    s["gridpack"] = {"mpi_ranks": args.get("mpi_np"),
                     "solve_ms_mean": round(float(np.mean(gp)), 2) if gp else None,
                     "solve_ms_max": round(float(np.max(gp)), 2) if gp else None,
                     "step_ms_mean": round(float(np.mean(sv)), 2) if sv else None}
    # state estimation accuracy (clean data) and detection
    errs, missed = [], 0
    ast, aend = args["attack_start"], args["attack_end"]
    windows = [a["window_s"] for a in meta.get("attacks", [])]
    in_atk = lambda t: any(a <= t < b for a, b in windows)
    in_first = lambda t: args["attack"] != "none" and ast <= t < aend
    for r in est:
        t = float(r["t"])
        if in_atk(t):
            continue
        errs += [abs(float(r[k]) - true_at(t, k[1:])) for k in r if k != "t"]
    for r in cc:
        t = float(r["t"])
        true_viol = any(not (vmin <= float(v) <= vmax) for k, v in truth[max(int(np.searchsorted(tt, t + 1e-9) - 1), 0)].items() if k != "t")
        if true_viol and int(r["violations"]) == 0:
            missed += 1
    alarms_in = [int(r["first_alarm"]) for r in cc if in_first(float(r["t"]))]
    alarms_out = [int(r["first_alarm"]) for r in cc if not in_atk(float(r["t"]))]
    first_alarm = next((float(r["t"]) for r in cc if in_first(float(r["t"])) and r["first_alarm"] == "1"), None)
    lat = [float(r["release_t"]) - float(r["t"]) for r in cc]
    s["control_center"] = {
        "sets_processed": len(cc),
        "complete_sets_pct": round(100 * np.mean([r["pmus_received"] == r["pmus_expected"] for r in cc]), 1) if cc else 0,
        "observable_pct": round(100 * np.mean([r["observable"] == "1" for r in cc]), 1) if cc else 0,
        "se_mean_abs_err_pu": round(float(np.mean(errs)), 5) if errs else None,
        "pdc_release_latency_ms": {"mean": round(1000 * float(np.mean(lat)), 2), "max": round(1000 * float(np.max(lat)), 2)} if lat else None,
        "false_alarm_rate_pct": round(100 * np.mean(alarms_out), 2) if alarms_out else 0,
        "sets_with_true_violation_not_seen": missed,
    }
    reasons = {}
    for row in cc:
        reason = row.get("hold_reason", "")
        if reason:
            reasons[reason] = reasons.get(reason, 0) + 1
    s["control_center"]["hold_reason_counts"] = reasons
    cmd_path = os.path.join(run_dir, "cc_commands.csv")
    s["commands"] = command_summary(read_csv(cmd_path) if os.path.exists(cmd_path) else [])
    atk = {"type": args["attack"]}
    attack_cfg = json.load(open(os.path.join(run_dir, "ns3_config.json")))["attack"]
    if args["attack"] != "none":
        seen = [float(r[f"v{tgt}"]) for r in est if in_first(float(r["t"]))]
        true = [true_at(float(r["t"]), tgt) for r in est if in_first(float(r["t"]))]
        atk.update({"target_bus": tgt, "window_s": [ast, aend],
                    "compromised_pmus": meta["attack_plan"]["compromised_pmus"] if meta["attack_plan"] else
                    attack_cfg["targets"],
                    "detection_rate_pct": round(100 * np.mean(alarms_in), 1) if alarms_in else 0,
                    "time_to_detect_s": round(first_alarm - ast, 3) if first_alarm is not None else None,
                    "target_true_v_mean": round(float(np.mean(true)), 4) if true else None,
                    "target_seen_v_mean": round(float(np.mean(seen)), 4) if seen else None})
    atk.update(forged_commands=ns3.get("cmds_forged", 0), commands_dropped=ns3.get("cmds_dropped", 0),
               commands_delayed=ns3.get("cmds_delayed", 0), replayed_frames=ns3.get("replayed", 0),
               feedback_falsified=ns3.get("feedback_falsified", 0), feedback_dropped=ns3.get("feedback_dropped", 0))
    if args["attack"] in ("dos-flood", "mitm"):
        atk["region"] = attack_cfg["region"]
    if args["attack"] == "status-fake":
        atk.update(line=attack_cfg["line"], status=attack_cfg["status"])
    if args["attack"] == "replay":
        atk.update(replay_scope="chosen_pmus" if args.get("attack_pmus") else "all_pmus" if args["target"] is None else "target_bus_observers",
                   record_s=attack_cfg["record_s"])
    if args["attack"].startswith("fdi"):
        atk["ramp_s"] = args.get("ramp_s", 0)
    if args["attack"].startswith(("cmd-", "fb-")) or args["attack"] == "coordinated":
        atk["generator_targets"] = attack_cfg["gen_targets"]
    if args["attack"] in ("cmd-inject", "coordinated"):
        atk.update(vset=attack_cfg["vset"], forged_source="impersonated CC socket over generator UDP link")
    s["attack"] = atk
    if len(meta.get("attacks", [])) > 1:
        # alarms are counted per window; where windows overlap they cannot be told apart
        s["attacks"] = []
        for a in meta["attacks"]:
            inside = [r for r in cc if a["window_s"][0] <= float(r["t"]) < a["window_s"][1]]
            first = next((float(r["t"]) for r in inside if r["first_alarm"] == "1"), None)
            s["attacks"].append(dict(a, detection_rate_pct=round(
                100 * float(np.mean([int(r["first_alarm"]) for r in inside])), 1) if inside else 0,
                time_to_detect_s=round(first - a["window_s"][0], 3) if first is not None else None))
    path = os.path.join(run_dir, "cc_checks.csv")
    if os.path.exists(path):
        s["checks"] = detectors.summarize(read_csv(path), [a["window_s"] for a in meta.get("attacks", [])])
    s["control_center"]["se_sigma"] = (meta.get("control_center") or {}).get("se_sigma")
    for name in ("telemetry_s", "ack_timeout_s"):
        s["control_center"][name] = (meta.get("control_center") or {}).get(name)
    with open(os.path.join(run_dir, "summary.json"), "w") as fh:
        json.dump(s, fh, indent=2)
    return s


def main(argv=None):
    args = parse_args(argv)
    cl = cluster.load()
    if args.mpi_np is None:
        args.mpi_np = int(cl["mpi"].get("default_np", 1))
    if args.grid_step is None:
        args.grid_step = 1.0 / args.rate if args.mode == "dynamic" else 0.5
    port = args.helics_port or free_port(cl["helics_port_base"])
    wait_for_port(port)
    run_id, run_dir = new_run_dir(args.out, args.name)
    try:
        cl, down = cluster.for_run(cl, run_dir, args.mpi_np if args.solver == "gridpack" or args.mode == "dynamic" else 1)
    except RuntimeError as e:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise SystemExit(f"[RUN] {run_id}: {e}")
    if down:
        print(f"[RUN] not reachable, left out of this run: {', '.join(down)}", flush=True)
    try:
        meta = build_configs(args, run_dir, cl, port)
    except ValueError as e:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise SystemExit(f"[RUN] {run_id}: {e}")
    grid_files = case_dir(args)
    origin = provenance.record(
        sys.argv[1:] if argv is None else argv,
        {"pf_server": PF_SERVER, "dsf_server": DSF_SERVER, "ns3_federate": NS3_BIN, "helics_broker": cluster.HELICS_BROKER},
        {f: os.path.join(grid_files, f) for f in ("topology.json", "dynamics.dyr")
         if os.path.exists(os.path.join(grid_files, f))})
    with open(os.path.join(run_dir, "provenance.json"), "w") as fh:
        json.dump(origin, fh, indent=1)
    meta["testbed"] = origin["testbed"]
    print(f"[RUN] {run_id}: {meta['grid_name']}, {args.mode}, {len(meta['pmus'])} PMUs, attack={args.attack}, "
          f"GridPACK MPI ranks={args.mpi_np}, HELICS port {port}", flush=True)
    codes, wall = run_federation(run_dir, cl, port)
    if any(c != 0 for c in codes.values()):
        print(f"[RUN] federate exit codes: {codes} (see *.log in {run_dir})", flush=True)
        # the federate that failed first says why; the others were stopped because of it
        for n, c in codes.items():
            if c not in (0, "killed", "timeout"):
                tail = open(os.path.join(run_dir, f"{n}.log")).read().strip().splitlines()[-6:]
                print(f"[RUN] {n} failed:\n  " + "\n  ".join(tail), flush=True)
        if not os.path.exists(os.path.join(run_dir, "ns3_summary.json")):
            raise SystemExit(f"[RUN] {run_id} did not finish; no results")
    s = analyze(run_dir, meta, codes, wall)
    print(json.dumps(s, indent=2))
    return run_dir


if __name__ == "__main__":
    main()
