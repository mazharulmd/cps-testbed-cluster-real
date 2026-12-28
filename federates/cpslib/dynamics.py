"""Machine data for GridPACK's dynamic simulation (dsf_server).

A grid directory may hold PSS/E dynamic data:

  dynamics.dyr    generator, exciter and governor models (GENCLS, GENROU, GENSAL, IEEET1,
                  SEXS, ESST1A, EXDC1, TGOV1, ... as GridPACK reads them)
  dynamics.json   {"source": "...", "mbase": {"<bus>": MVA, ...}}  machine bases, since the
                  .dyr parameters are per unit on them

Generators without such data get typical parameters (GENROU round-rotor machine, SEXS
exciter, TGOV1 steam governor) on a machine base sized from their output, so every grid can
run dynamically; the run summary says which data were used.
"""
import json, os, re

# typical data, per unit on the machine base
GENROU = [6.0, 0.05, 1.0, 0.05, 4.0, 0.0, 1.8, 1.7, 0.3, 0.55, 0.25, 0.15, 0.0, 0.0]
SEXS = [0.1, 10.0, 100.0, 0.1, 0.0, 5.0]          # TA/TB, TB, K, TE, EMIN, EMAX
TGOV1 = [0.05, 0.5, 1.1, 0.0, 2.1, 7.0, 0.0]      # R, T1, VMAX, VMIN, T2, T3, Dt

# position of the subtransient (or transient) reactance in the generator records, used as the
# source impedance GridPACK takes from the network file, and of the inertia constant H
XSOURCE = {"GENROU": 10, "GENSAL": 8}
INERTIA = {"GENROU": 4, "GENSAL": 3, "GENCLS": 0}
DAMPING = {"GENROU": 5, "GENSAL": 4, "GENCLS": 1}
EXCITER_GAIN = {"SEXS": 2, "IEEET1": 1, "EXDC1": 1, "ESST1A": 9}
GOVERNORS = ("TGOV1", "WSIEG1", "WSHYGP", "HYGOV", "GGOV1", "GAST", "IEESGO", "IEEEG1")

# changes an experiment can make to the machine data; these values change nothing
TUNING = {"inertia": 1.0, "damping": 0.0, "avr_gain": 1.0, "governors": True}


def tuned(records, tuning):
    """The [(model, params)] of one generator with the experiment's changes: inertia constants and
    exciter gains are multiplied, damping (pu torque per pu speed) is added, governors can go."""
    out = []
    for model, p in records:
        p = list(p)
        for table, change in ((INERTIA, lambda x: x * tuning["inertia"]), (DAMPING, lambda x: x + tuning["damping"]),
                              (EXCITER_GAIN, lambda x: x * tuning["avr_gain"])):
            k = table.get(model)
            if k is not None and k < len(p):
                p[k] = change(p[k])
        if tuning["governors"] or model not in GOVERNORS:
            out.append((model, p))
    return out


def read_dyr(text):
    """[(bus, model, id, [params])] of a .dyr file; '//' starts a comment."""
    text = re.sub(r"//[^\n]*", "", text)
    out = []
    for rec in text.split("/"):
        f = [x.strip() for x in rec.replace("\n", " ").split(",") if x.strip()]
        if len(f) < 3:
            continue
        try:
            bus = int(float(f[0]))
            params = [float(x) for x in f[3:]]
        except ValueError:
            continue
        out.append((bus, f[1].strip("'\" ").upper(), f[2].strip("'\" "), params))
    return out


def gen_ids(topo):
    """(bus, id, gen) of the in-service generators, ids numbered per bus as rawio writes them."""
    count, out = {}, []
    for g in topo["gens"]:
        count[g["bus"]] = count.get(g["bus"], 0) + 1
        if g["status"]:
            out.append((g["bus"], str(count[g["bus"]]), g))
    return out


def machine_data(topo, grid_dir=None, tuning=None):
    """Dynamic data for every in-service generator of `topo`.

    Returns (dyr_text, machines, info): machines maps (bus, id) to {"mbase", "xsource"} for the
    network file and "h" (inertia constant, s), "d" (damping) and the names of its models; info says how many machines use the grid's own data and how many typical
    data. `tuning`: see TUNING."""
    tuning = dict(TUNING, **(tuning or {}))
    records, mbase, source = [], {}, None
    if grid_dir and os.path.exists(os.path.join(grid_dir, "dynamics.dyr")):
        records = read_dyr(open(os.path.join(grid_dir, "dynamics.dyr")).read())
        meta = os.path.join(grid_dir, "dynamics.json")
        if os.path.exists(meta):
            m = json.load(open(meta))
            mbase = {str(k): float(v) for k, v in m.get("mbase", {}).items()}
            source = m.get("source")
        source = source or "dynamics.dyr"
    by_gen = {}
    for bus, model, gid, p in records:
        by_gen.setdefault((bus, gid), []).append((model, p))

    lines, machines, own, typical = [], {}, 0, 0
    for bus, gid, g in gen_ids(topo):
        recs = by_gen.get((bus, gid))
        gens = [r for r in recs or [] if r[0].startswith("GEN")]
        if gens:
            own += 1
            base = mbase.get(str(bus)) or mbase.get(f"{bus}:{gid}") or 100.0
            recs = tuned(recs, tuning)
            model, p = next(r for r in recs if r[0].startswith("GEN"))
            k = XSOURCE.get(model)
            xs = p[k] if k is not None and k < len(p) else 0.3
            k = INERTIA.get(model)
            h = p[k] if k is not None and k < len(p) else GENROU[4]
            for m, q in recs:
                lines.append(f"{bus}, '{m}', '{gid}', " + ", ".join(f"{x:g}" for x in q) + " /")
        else:
            typical += 1
            base = max(100.0, 1.25 * abs(g["pg"]))
            recs = tuned([("GENROU", GENROU), ("SEXS", SEXS)] + ([("TGOV1", TGOV1)] if g["pg"] > 0 else []), tuning)
            model, p = recs[0]
            xs, h = p[10], p[4]
            lines += [f"{bus}, '{m}', '{gid}', " + ", ".join(f"{x:g}" for x in q) + " /" for m, q in recs]
        k = DAMPING.get(model)
        machines[(bus, gid)] = {"mbase": base, "xsource": xs, "h": h, "d": p[k] if k is not None and k < len(p) else 0.0,
                                "models": [m for m, _ in recs], "typical": not gens}
    info = {"machines": own + typical, "from_data": own, "typical": typical,
            "source": source if own else "typical data"}
    if tuning != TUNING:
        info["tuning"] = tuning
    if own and typical:
        info["source"] = f"{source} ({own}) + typical data ({typical})"
    return "\n".join(lines) + "\n", machines, info
