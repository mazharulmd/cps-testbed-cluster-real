#!/usr/bin/env python3
"""Observer federate: follows a running experiment for the live dashboard.

It joins the HELICS federation like the other federates but only subscribes (true grid
state, what the control center sees, commands issued and delivered, and the federation's
own topics, which it only counts) and publishes nothing,
so no federate waits for it. Every half second of wall time it writes the experiment's
live state to <run_dir>/live.json, which the experiment API serves to the Node-RED "Live"
page. The page can ask for any bus by writing <run_dir>/watch.json ({"bus": N}).

Usage: observer_fed.py <run_dir>/observer_config.json
"""
import json, os, sys, time
import helics as h

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cpslib import alarms, detectors, response, timeline
from cpslib.inside import Inside


def write_atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(tmp, path)


def main(cfg_path):
    cfg = json.load(open(cfg_path))
    out, T = cfg["outdir"], cfg["duration"]
    meta = json.load(open(os.path.join(out, "meta.json")))
    topo = json.load(open(cfg["topology"]))
    bus_ids = [b["id"] for b in topo["buses"]]
    idx = {b: i for i, b in enumerate(bus_ids)}
    a = meta["args"]
    default_bus = meta["target_bus"]

    fi = h.helicsCreateFederateInfo()
    h.helicsFederateInfoSetCoreTypeFromString(fi, "zmq")
    h.helicsFederateInfoSetCoreInitString(fi, cfg.get("helics_core_init", "--federates=1"))
    fed = h.helicsCreateValueFederate("observer", fi)
    # the live-view topics, and the federation's own topics (counted for the Inside page)
    subs = {name: h.helicsFederateRegisterSubscription(fed, name, "")
            for name in ("grid/status", "cc/status", "cc/commands", "ns3/cmd_delivered", "ns3/status",
                         "grid/meas", "ns3/pdc")}
    inside = Inside(meta, cfg)
    h.helicsFederateEnterExecutingMode(fed)
    print(f"[OBS] following {meta['grid_name']} for {T} s", flush=True)

    truth = []            # (t, vm list) per grid step
    est = []              # (t, vm list) about once per grid step
    rx_last = (None, [], [])  # PMU voltages as received with the last estimate, and the PMUs removed
    sets = []             # per PMU set: t, J, thr, alarm, complete, max_v, ...
    commands = {}         # id -> issued / delivered / applied
    events = []
    max_true = []
    freq = []             # dynamic mode: (t, f centre of inertia, f min, f max) per grid step
    spread = []           # dynamic mode: (t, rotor angle spread) per grid step
    gens_last = []
    gen_hist = []         # dynamic mode: (t, generator states) per grid step
    live_path = os.path.join(out, "live.json")
    watch_path = os.path.join(out, "watch.json")
    last_write, t = 0.0, 0.0

    def profile():
        """Voltage of every bus at the time of the last estimate: true (GridPACK, the grid state the
        PMUs sampled), as received from the PMUs, and as estimated by the control center."""
        if not est:
            return None
        t_est, v_est = est[-1]
        # the PMUs of a frame sample the grid state published before the frame time
        tr = next((x for x in reversed(truth) if x[0] < t_est - 1e-4), truth[0] if truth else None)
        return {"t": t_est, "t_true": tr[0] if tr else None, "buses": bus_ids, "true": tr[1] if tr else None,
                "est": v_est, "rx": rx_last[1], "removed": rx_last[2],
                "pmus_expected": sets[-1].get("expected") if sets else None}

    def snapshot(done=False):
        if not done:
            inside.query(fed)
        bus = default_bus
        watched = {default_bus}
        try:
            watch = json.load(open(watch_path))
            watched |= {int(b) for b in watch.get("buses", [])[-20:] + [watch.get("bus", default_bus)] if int(b) in idx}
        except (OSError, ValueError, TypeError):
            pass
        if bus not in idx:
            pass
        i = idx[bus]
        step = max(1, len(sets) // 600)     # keep the per-set series light
        gstep = max(1, len(truth) // 900)   # and the per-grid-step ones (dynamic: 30 per second)
        write_atomic(live_path, {
            "run_id": os.path.basename(out), "name": a["name"], "grid": meta["grid_name"], "t": t, "duration": T,
            "done": done, "bus": bus, "vmax": a["vmax"], "vmin": a["vmin"], "attack": timeline.attack_label(meta),
            "attack_window": [a["attack_start"], a["attack_end"]] if a["attack"] != "none" else None,
            "attack_windows": timeline.windows(meta),
            "event": timeline.event_label(a), "mpi_np": a.get("mpi_np"), "cluster": meta.get("cluster"),
            "mode": a.get("mode", "qss"),
            "truth": [[tt, v[i]] for tt, v in truth[::gstep]],
            "estimate": [[tt, v[i]] for tt, v in est[::gstep]],
            # every user can look at another bus
            "buses": {str(b): {"truth": [[tt, v[idx[b]]] for tt, v in truth[::gstep]],
                               "estimate": [[tt, v[idx[b]]] for tt, v in est[::gstep]]} for b in watched if b in idx},
            "operator_alarms": alarms.from_sets(sets, a["vmin"], a["vmax"]),
            "truth_max": max_true[::gstep],
            "freq": freq[::gstep], "angle_spread": spread[::gstep], "gens": gens_last,
            "dynamics": response.from_live(gen_hist, truth, bus_ids, a) if gen_hist else None,
            "est_max": [[s["t"], s["max_v"]] for s in sets[::step]],
            "chi2": [[s["t"], s["J"], s["thr"], s["alarm"]] for s in sets[::step]],
            "checks": [{"id": n, "title": title, "points": [[s["t"], s["checks"][n][0]] for s in sets[::step] if s.get("checks")]}
                       for n, title in detectors.NAMES.items()],
            "completeness": [[s["t"], s["complete"]] for s in sets[::step]],
            "alarms": sum(s["alarm"] for s in sets), "sets": len(sets),
            "violations_seen": sum(1 for s in sets if s["viol"]),
            "last": sets[-1] if sets else None,
            "commands": sorted(commands.values(), key=lambda c: c.get("issued_t") or c.get("applied_t") or 0),
            "events": events,
            "profile": profile(),
            "inside": inside.state(),
        })

    while t < T:
        t = h.helicsFederateRequestTime(fed, T)       # returns early whenever a value arrives
        raw = {}
        for name, sub in subs.items():
            if h.helicsInputIsUpdated(sub):
                raw[name] = h.helicsInputGetString(sub)
                inside.count(name, raw[name], t)
        if "ns3/status" in raw:
            inside.on_ns3(json.loads(raw["ns3/status"]))
        if "grid/status" in raw:
            g = json.loads(raw["grid/status"])
            inside.on_grid(g)
            truth.append((g["t"], g["vm"]))
            m = max(range(len(g["vm"])), key=g["vm"].__getitem__)
            max_true.append([g["t"], g["vm"][m], bus_ids[m]])
            if "freq_coi" in g:
                freq.append([g["t"], g["freq_coi"], g["freq_min"], g["freq_max"]])
                spread.append([g["t"], g["angle_spread"]])
                gens_last = g.get("gens", [])
                gen_hist.append((g["t"], gens_last))
            for c in g.get("applied", []):
                if c.get("reason", "").startswith("event"):
                    events.append(dict(c, applied_t=g["t"]))
                else:
                    key = f"{c['gen_bus']}@{c.get('issued_t')}"
                    commands.setdefault(key, {}).update(c, applied_t=g["t"])
        if "cc/status" in raw:
            c = json.loads(raw["cc/status"])
            inside.on_cc(c)
            sets.extend(c["sets"])
            if c.get("vm_est"):
                est.append((c["t_est"], c["vm_est"]))
                rx_last = (c["t_est"], c.get("rx") or [], c.get("removed") or [])
        for name in ("cc/commands", "ns3/cmd_delivered"):
            if name in raw:
                cmds_in = json.loads(raw[name] or "[]")
                inside.on_commands(cmds_in, name == "ns3/cmd_delivered")
                for c in cmds_in:
                    key = f"{c['gen_bus']}@{c.get('issued_t')}"
                    commands.setdefault(key, {}).update(c)
        if time.time() - last_write > 0.5:
            snapshot()
            last_write = time.time()
    snapshot(done=True)
    h.helicsFederateDisconnect(fed)
    h.helicsFederateFree(fed)
    print(f"[OBS] finished: {len(truth)} grid steps, {len(sets)} PMU sets, {len(commands)} commands", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
