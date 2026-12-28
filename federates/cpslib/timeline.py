"""Attacks and events of a run, for the results, the live view and the dashboard.

Runs made before several attacks were possible have no "attacks" in meta.json."""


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


def event_label(args):
    return " + ".join(e for e in [args.get("event")] + args.get("also_event", []) if e not in (None, "", "none")) or "none"
