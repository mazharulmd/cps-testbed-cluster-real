"""Attacks and events of a run, for the results, the live view and the dashboard.

Runs made before several attacks were possible have no "attacks" in meta.json."""
from .detectors import NAMES



def attacks(meta):
    a = meta["args"]
    if "attacks" in meta:
        return meta["attacks"]
    if a.get("attack", "none") == "none":
        return []
    return [{"type": a["attack"], "target_bus": meta.get("target_bus"), "window_s": [a["attack_start"], a["attack_end"]]}]


def windows(meta):
    return [a["window_s"] for a in attacks(meta)]


def attack_label(meta):
    return " + ".join(a["type"] for a in attacks(meta)) or "none"


def parse(text):
    """An event option as the runner writes it -> its fields; None for no event."""
    f = (text or "none").split(":")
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
    return None


def event_label(args):
    return " + ".join(e for e in [args.get("event")] + args.get("also_event", []) if e not in (None, "", "none")) or "none"


def build(meta, applied, cc, truth, commands=(), checks=()):
    """What happened in a run, in order: [{t, end, kind, text}], kind one of event, attack, violation,
    alarm, removed, command, recovery, unacknowledged.

    applied, cc, truth and commands are the rows of commands_applied.csv, cc_log.csv,
    grid_truth.csv, cc_commands.csv and cc_checks.csv."""
    a, out = meta["args"], []

    def add(t, kind, text, end=None):
        out.append({"t": round(float(t), 4), "end": None if end is None else round(float(end), 4), "kind": kind, "text": text})

    for r in applied:
        reason = r["reason"]
        if reason.startswith("event"):
            line = next((e for e in map(parse, [a.get("event")] + a.get("also_event", []))
                         if e and e["type"] == "line_trip" and "line trip" in reason and abs(e["t"] - float(r["t_applied"])) < 1e-6), None)
            at = f" {line['from']}-{line['to']}" if line else f" at bus {r['gen_bus']}" if r["gen_bus"] not in ("", None) else ""
            add(r["t_applied"], "event", reason[len("event: "):] + at + (f" to {r['vset']} pu" if r["vset"] else ""))
        else:
            add(r["t_applied"], "command", f"generator {r['gen_bus']} set to {r['vset']} pu ({reason})")
    for x in attacks(meta):
        where = x.get("compromised_pmus") or x.get("generator_targets") or []
        what = "PMU" if x.get("compromised_pmus") else "generator"
        shown = ", ".join(map(str, where[:6])) + (f" and {len(where) - 6} more" if len(where) > 6 else "")
        add(x["window_s"][0], "attack", x["type"] + (f" on {what} {shown}" if where else ""), x["window_s"][1])
        first = next((r for r in cc if x["window_s"][0] <= float(r["t"]) < x["window_s"][1] and r["first_alarm"] == "1"), None)
        if first:
            add(first["t"], "alarm", f"first bad data alarm {float(first['t']) - x['window_s'][0]:.3f} s into {x['type']}"
                + (f"; PMU {first['removed_pmus'].replace(' ', ', ')} removed" if first["removed_pmus"] else ""))
        for name in NAMES:          # the checks over time (detectors.py)
            hit = next((r for r in checks if x["window_s"][0] <= float(r["t"]) < x["window_s"][1] and float(r[name]) > 1), None)
            if hit:
                add(hit["t"], "alarm", f"check '{NAMES[name].lower()}' {float(hit['t']) - x['window_s'][0]:.3f} s into {x['type']}"
                    + (f", at bus {hit[name + '_bus']}" if hit[name + "_bus"] else ""))
    # intervals in which a true bus voltage was outside the limits
    start = None
    for r in truth:
        worst = max(((max(float(v) - a["vmax"], a["vmin"] - float(v)), k[1:], float(v)) for k, v in r.items() if k != "t"))
        if worst[0] > 0 and start is None:
            start = r["t"]
            add(r["t"], "violation", f"voltage outside {a['vmin']}-{a['vmax']} pu, worst at bus {worst[1]} ({worst[2]:.3f} pu)")
            item = out[-1]
        elif worst[0] <= 0 and start is not None:
            item["end"] = round(float(r["t"]), 4)
            add(r["t"], "recovery", f"all voltages back inside the limits after {float(r['t']) - float(start):.2f} s")
            start = None
    if start is not None:
        item["end"] = round(float(truth[-1]["t"]), 4)
    for r in commands:
        if r["event"] == "unacknowledged":
            add(r["t"], "unacknowledged", f"no acknowledgement of command {r['id']} for generator {r['gen_bus']}")
    order = ["event", "attack", "violation", "alarm", "command", "recovery", "unacknowledged"]
    return sorted(out, key=lambda e: (e["t"], order.index(e["kind"])))
