"""A printable report of one run: plain HTML with inline SVG, no scripts and no other files."""
from html import escape

KINDS = {"event": "#ef6c00", "attack": "#c62828", "violation": "#ad1457", "alarm": "#6a1b9a", "command": "#1565c0",
         "recovery": "#2e7d32", "unacknowledged": "#f9a825"}

CSS = """body{font:13px/1.45 system-ui,sans-serif;color:#263238;max-width:900px;margin:24px auto;padding:0 16px}
h1{font-size:22px;margin:0}h2{font-size:15px;margin:22px 0 6px;border-bottom:1px solid #cfd8dc;padding-bottom:3px}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:4px 8px;border-bottom:1px solid #eceff1;vertical-align:top}
th{color:#546e7a;font-weight:600}.two{display:grid;grid-template-columns:1fr 1fr;gap:0 24px}.sub{color:#78909c}
figure{margin:10px 0;break-inside:avoid}figcaption{font-weight:600;font-size:12px}svg{width:100%;height:auto}
.key{font-size:11px;color:#546e7a;margin-right:14px}.key i{display:inline-block;width:14px;height:3px;margin-right:5px;vertical-align:middle}
@media print{body{margin:0;max-width:none}h2{break-after:avoid}tr{break-inside:avoid}}"""


def num(v, digits=3):
    if v is None:
        return "–"
    return f"{v:.{digits}f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def chart(title, unit, series, windows=(), limits=()):
    """series: [(name, colour, [[t, value], ...])]"""
    points = [p for _, _, ps in series for p in ps if p[1] is not None]
    if not points:
        return ""
    W, H, L, B = 860, 210, 52, 24
    x0, x1 = min(p[0] for p in points), max(p[0] for p in points)
    y0, y1 = min([p[1] for p in points] + list(limits)), max([p[1] for p in points] + list(limits))
    x1 = x1 if x1 > x0 else x0 + 1
    pad = (y1 - y0) * 0.06 or 0.01
    y0, y1 = y0 - pad, y1 + pad
    X = lambda x: L + (min(max(x, x0), x1) - x0) / (x1 - x0) * (W - L - 8)
    Y = lambda y: 6 + (y1 - y) / (y1 - y0) * (H - B - 6)
    g = [f'<rect x="{X(a):.1f}" y="6" width="{max(X(b) - X(a), 0):.1f}" height="{H - B - 6}" fill="#ffcdd2" opacity=".45"/>' for a, b in windows]
    for k in range(5):
        y = y0 + (y1 - y0) * k / 4
        x = x0 + (x1 - x0) * k / 4
        g.append(f'<line x1="{L}" x2="{W - 8}" y1="{Y(y):.1f}" y2="{Y(y):.1f}" stroke="#eceff1"/>'
                 f'<text x="{L - 5}" y="{Y(y) + 4:.1f}" text-anchor="end" font-size="11" fill="#78909c">{y:.4g}</text>'
                 f'<text x="{X(x):.1f}" y="{H - 6}" text-anchor="middle" font-size="11" fill="#78909c">{x:.3g} s</text>')
    g += [f'<line x1="{L}" x2="{W - 8}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#555" stroke-dasharray="5 4"/>' for v in limits]
    for _, colour, ps in series:
        d = " ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in ps if v is not None)
        g.append(f'<polyline points="{d}" fill="none" stroke="{colour}" stroke-width="1.5"/>')
    keys = "".join(f'<span class="key"><i style="background:{c}"></i>{escape(n)}</span>' for n, c, _ in series if n)
    return (f'<figure><figcaption>{escape(title)} ({escape(unit)})</figcaption><svg viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="{escape(title)}">{"".join(g)}</svg>{keys}</figure>')


def table(rows):
    return "<table>" + "".join(f"<tr><th>{escape(k)}</th><td>{escape(str(v))}</td></tr>" for k, v in rows) + "</table>"


def page(run_id, meta, summary, items, series, labels, origin):
    a, g, cc, net, at = meta["args"], summary["grid"], summary["control_center"], summary["network"], summary["attack"]
    windows = series.get("attack_windows") or []
    setup = [("Grid", summary["case"]), ("Simulation", "dynamic" if a.get("mode") == "dynamic" else "quasi-steady state"),
             ("Duration", f"{num(a['duration'])} s"), ("PMUs", f"{len(meta['pmus'])} ({'redundant' if a['placement'] == 2 else 'minimum'} placement), {num(a['rate'])} frames/s"),
             ("Network", f"{num(a['latency'])} ms latency, {num(100 * a['loss'])}% loss, {num(a['pdc_wait'])} ms PDC wait"),
             ("Voltage limits", f"{a['vmin']}–{a['vmax']} pu"), ("Bad data detection", a["bdd"]), ("Voltage control", a["control"]),
             ("Reactive limits", "enforced" if a.get("qlim", True) else "off"), ("Random seed", a["seed"])]
    result = [("Time outside the voltage limits", f"{num(g['true_violation_time_s'])} s"), ("Commands applied", g["commands_applied"]),
              ("Frames delivered", f"{100 * net['delivery_ratio']:.1f}%"), ("Complete PMU sets", f"{num(cc['complete_sets_pct'])}%"),
              ("Sets with full observability", f"{num(cc['observable_pct'])}%"), ("False alarm rate", f"{num(cc['false_alarm_rate_pct'])}%"),
              ("Mean estimation error", f"{num(cc['se_mean_abs_err_pu'], 5)} pu"),
              ("Violations the control center did not see", f"{cc['sets_with_true_violation_not_seen']} PMU sets")]
    if at["type"] != "none":
        result += [("Attack", at["type"]), ("Frames with an alarm during the attack", f"{num(at['detection_rate_pct'])}%"),
                   ("Time to detect", "not detected" if at["time_to_detect_s"] is None else f"{num(at['time_to_detect_s'])} s")]
    if summary.get("checks") and at["type"] != "none":
        found = [c["time_to_detect_s"] for c in summary["checks"].values() if c["time_to_detect_s"] is not None]
        result.append(("Found by the checks over time", f"{num(min(found))} s" if found else "not detected"))
    if summary.get("dynamics"):
        d = summary["dynamics"]
        result += [("Lowest / highest frequency", f"{num(d['f_min_hz'])} / {num(d['f_max_hz'])} Hz"),
                   ("Largest rotor angle spread", f"{num(d['angle_spread_max_deg'], 1)}°")]
        r = d.get("response")
        if r:
            result += [("Generators", "all stay in step" if r["in_step"] else f"out of step from {num(r['lost_t'])} s"),
                       ("Fastest change of frequency", f"{num(r['rocof'])} Hz/s"),
                       ("Voltages within the limits for good", "never" if r["v_settled_t"] is None else f"from {num(r['v_settled_t'])} s")]
    charts = [chart(f"Voltage at bus {series['bus']}", "pu", [("true", "#1565c0", series["truth"]), ("estimated", "#e53935", series["estimate"])],
                    windows, [series["vmax"]]),
              chart("Highest bus voltage", "pu", [("true", "#1565c0", series["truth_max"]), ("estimated", "#e53935", series["est_max"])],
                    windows, [series["vmax"]]),
              chart("Bad data test", "J", [("J", "#6a1b9a", [p[:2] for p in series["chi2"]]),
                                           ("threshold", "#ef6c00", [[p[0], p[2]] for p in series["chi2"]])], windows)]
    if series.get("freq"):
        charts.append(chart("Frequency", "Hz", [("centre of inertia", "#00838f", [p[:2] for p in series["freq"]]),
                                                ("lowest", "#ef6c00", [[p[0], p[2]] for p in series["freq"]])], windows))
    steps = "".join(f'<tr><td>{num(e["t"])} s{" – " + num(e["end"]) + " s" if e["end"] is not None else ""}</td>'
                    f'<td style="color:{KINDS.get(e["kind"], "#263238")};font-weight:600">{escape(e["kind"])}</td>'
                    f'<td>{escape(e["text"])}</td></tr>' for e in items)
    made = ""
    if origin:
        v = origin["testbed"]
        made = "<h2>How to repeat it</h2>" + table([
            ("Testbed version", (v["commit"] or "unknown")[:12] + (" with local changes" if v["modified"] else "")),
            ("Options", " ".join(origin["options"])),
            ("Packages", ", ".join(f"{k} {x}" for k, x in origin["packages"].items()))])
    tags = " · ".join(labels["tags"])
    note = f"<p>{escape(labels['note'])}</p>" if labels["note"] else ""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{escape(summary['name'])} – CPS Testbed</title>
<meta name="viewport" content="width=device-width"><style>{CSS}</style></head><body>
<h1>{escape(summary['name'])}</h1><div class="sub">CPS Testbed &amp; Synchrophasor Systems · run {escape(run_id)}{' · ' + escape(tags) if tags else ''}</div>{note}
<div class="two"><div><h2>Set-up</h2>{table(setup)}</div><div><h2>Results</h2>{table(result)}</div></div>
<h2>What happened</h2><table>{steps or '<tr><td>No events, attacks or commands.</td></tr>'}</table>
<h2>Charts</h2>{''.join(charts)}<div class="sub">Shaded: attack windows. Dashed: upper voltage limit.</div>{made}</body></html>"""
