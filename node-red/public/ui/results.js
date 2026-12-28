// Results page: run list, one run in detail, or 2-4 runs compared. Everything selected here
// belongs to this browser tab only.
import { h, num, api, url, mine, kpi, chip, table, section, empty, failed, COLOR, SERIES } from './core.js'
import { chart, Sync } from './chart.js'
import { timeline } from './timeline.js'
import { gridView } from './grid.js'
import { alarmPanel } from './alarms.js'
import { studies } from './studies.js'
import { responsePanel } from './dynamics.js'

export function runCharts (s, sync, events, xrange) {
  const bands = s.attack_windows || (s.attack_window ? [s.attack_window] : [])
  const c = []; const base = { sync, bands, events, xrange }
  const limits = [{ y: s.vmax, label: 'upper limit' }]
  c.push(chart({ ...base, title: `Voltage at bus ${s.bus}`, unit: 'pu', limits, series: [{ name: 'true (GridPACK)', color: COLOR.true, wide: true, points: s.truth }, { name: 'seen by the control center', color: COLOR.est, points: s.estimate }] }))
  c.push(chart({ ...base, title: 'Highest bus voltage', unit: 'pu', limits, series: [{ name: 'true (GridPACK)', color: COLOR.true, wide: true, points: s.truth_max }, { name: 'seen by the control center', color: COLOR.est, points: s.est_max }] }))
  c.push(chart({ ...base, title: 'Bad data test (chi-square)', unit: 'J', digits: 1, series: [{ name: 'J', color: COLOR.violet, points: s.chi2.map((p) => [p[0], p[1]]) }, { name: 'alarm threshold', color: COLOR.limit, dash: true, points: s.chi2.map((p) => [p[0], p[2]]) }] }))
  if (s.checks && s.checks.length) {
    const colors = [COLOR.true, COLOR.est, COLOR.c3]
    // the size of an alarm hardly matters, so the axis ends at 5 times the threshold
    c.push(chart({ ...base, title: 'Checks over time', unit: 'score, alarm above 1', digits: 2, ymin: 0, limits: [{ y: 1, label: 'alarm' }], series: s.checks.map((d, i) => ({ name: d.title, color: colors[i], points: d.points.map((p) => [p[0], Math.min(p[1], 5)]) })) }))
  }
  if (s.freq && s.freq.length && !s.dynamics) {      // with the machines' own curves these say nothing new
    c.push(chart({ ...base, title: 'Frequency', unit: 'Hz', digits: 3, limits: [{ y: s.f_nominal || 60 }], series: [{ name: 'centre of inertia', color: COLOR.true, points: s.freq.map((p) => [p[0], p[1]]) }, { name: 'lowest generator', color: COLOR.est, dash: true, points: s.freq.map((p) => [p[0], p[2]]) }, { name: 'highest generator', color: COLOR.c3, dash: true, points: s.freq.map((p) => [p[0], p[3]]) }] }))
    c.push(chart({ ...base, title: 'Rotor angle spread', unit: 'degrees', digits: 1, series: [{ name: 'spread', color: COLOR.true, points: s.angle_spread }] }))
  }
  c.push(chart({ ...base, title: 'Complete PMU sets', unit: 'share of PMUs', digits: 3, ymin: 0, series: [{ name: 'received in time', color: COLOR.true, points: s.completeness }] }))
  return c
}

export function profileChart (p, vmin, vmax) {
  const removed = new Set(p.removed || [])
  return chart({
    title: `Voltage at every bus, t = ${num(p.t, 3)} s`, unit: 'pu', xunit: '', xname: 'bus', wide: true, height: 260, limits: [{ y: vmax, label: 'upper limit' }, { y: vmin, label: 'lower limit' }],
    series: [{ name: 'true (GridPACK)', color: COLOR.true, wide: true, points: p.buses.map((b, i) => [b, p.true ? p.true[i] : null]) },
      { name: 'seen by the control center', color: COLOR.est, points: p.buses.map((b, i) => [b, p.est ? p.est[i] : null]) },
      ...(p.rx ? [{ name: 'received from the PMU', color: COLOR.c3, line: false, dots: true, points: p.rx.map(([b, v]) => [b, v, removed.has(b) ? '#6a4ce2' : COLOR.c3]) }] : [])]
  })
}

function summary (r) {
  const s = r.summary; const a = r.meta.args; const net = s.network; const cc = s.control_center; const g = s.grid; const k = []
  const pct = (v) => (v === null || v === undefined ? '–' : num(v, 1) + '%')
  k.push(kpi('Outside the voltage limits', num(g.true_violation_time_s) + ' s', g.true_violation_time_s <= 1 ? 'good' : g.true_violation_time_s <= 2 ? 'warn' : 'bad'))
  k.push(kpi('Commands applied', String(g.commands_applied)))
  const attacks = s.attacks || (s.attack.type !== 'none' ? [s.attack] : [])
  for (const x of attacks) {
    const label = attacks.length > 1 ? `${x.type}, ${num(x.window_s[0])}–${num(x.window_s[1])} s: ` : ''
    k.push(kpi(label + 'time to detect (chi-square)', x.time_to_detect_s === null ? 'not detected' : num(x.time_to_detect_s, 3) + ' s', x.time_to_detect_s === null ? 'bad' : 'good'))
    k.push(kpi(label + 'frames with an alarm', pct(x.detection_rate_pct), x.detection_rate_pct > 0 ? 'good' : 'bad'))
  }
  if (attacks.length === 1 && s.attack.target_true_v_mean !== null) k.push(kpi('Target voltage true / seen', num(s.attack.target_true_v_mean, 3) + ' / ' + num(s.attack.target_seen_v_mean, 3)))
  if (s.checks && attacks.length) {
    const hits = Object.values(s.checks).filter((x) => x.time_to_detect_s !== null).map((x) => x.time_to_detect_s)
    k.push(kpi('found by the checks over time', hits.length ? num(Math.min(...hits), 3) + ' s' : 'not detected', hits.length ? 'good' : 'bad', 'power at the buses, repeated frames, breaker status'))
  }
  k.push(kpi('False alarms', pct(cc.false_alarm_rate_pct), cc.false_alarm_rate_pct <= 2 ? 'good' : 'warn'))
  k.push(kpi('Frames delivered', pct(100 * net.delivery_ratio), net.delivery_ratio > 0.98 ? 'good' : net.delivery_ratio > 0.9 ? 'warn' : 'bad'))
  k.push(kpi('Complete PMU sets', pct(cc.complete_sets_pct), cc.complete_sets_pct > 95 ? 'good' : cc.complete_sets_pct > 70 ? 'warn' : 'bad'))
  k.push(kpi('Latency p95', num(net.latency_ms.p95, 1) + ' ms'))
  k.push(kpi('Mean estimation error', num(cc.se_mean_abs_err_pu, 5) + ' pu', '', 'outside the attack windows'))
  const d = s.dynamics
  if (d) {
    k.push(kpi('Lowest frequency', num(d.f_min_hz, 3) + ' Hz'), kpi('Highest frequency', num(d.f_max_hz, 3) + ' Hz'))
    k.push(kpi('Rotor angle spread', `${num(d.angle_spread_max_deg, 1)}° (start ${num(d.angle_spread_initial_deg, 1)}°)`))
  }
  k.push(kpi('GridPACK per step', num((s.gridpack || {}).solve_ms_mean, 1) + ' ms', '', (a.mpi_np || 1) + ' MPI ranks'), kpi('Wall time', num(s.wall_time_s, 1) + ' s'))
  const place = (s.cluster || {}).placement
  const tags = [s.case, a.mode === 'dynamic' ? 'dynamic simulation' : 'quasi-steady state', 'attack ' + (attacks.map((x) => x.type).join(' + ') || 'none'),
    ...[a.event, ...(a.also_event || [])].filter((e) => e && e !== 'none').map((e) => 'event ' + e), 'loss ' + a.loss, 'latency ' + a.latency + ' ms', 'BDD ' + a.bdd, 'control ' + a.control,
    (a.placement === 2 ? 'redundant' : 'minimum') + ' PMUs', 'seed ' + a.seed]
  return [h('div', { class: 'cps-tags' }, tags.map((t) => chip(t, 'tag'))), h('div', { class: 'cps-kpis' }, k),
    place ? h('div', { class: 'cps-line sub' }, 'Nodes: ' + Object.entries(place).map(([x, y]) => `${x}: ${y}`).join(' · ')) : null]
}

export function mount (root) {
  const listBox = h('div'); const detail = h('div', { class: 'cps-stack' })
  let runs = []; let sig = ''; let alive = true; let token = 0; let search = mine.get('search') || ''
  let chosen = new Set(mine.get('compare') || []); let open = mine.get('run'); let newest = null
  const batch = studies()
  root.replaceChildren(section('Runs', listBox), batch.el, detail)

  function list () {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean)
    const rows = runs.filter((r) => { const t = [r.name, r.id, r.grid, r.attack, r.event, r.mode, ...(r.tags || []), r.note].join(' ').toLowerCase(); return words.every((w) => t.includes(w)) })
    const input = h('input', { type: 'search', class: 'cps-search', placeholder: 'Search name, grid, attack, event or tag', 'aria-label': 'Search runs', value: search, oninput: (e) => { search = e.target.value; mine.set('search', search); const p = e.target.selectionStart; list(); const n = listBox.querySelector('.cps-search'); n.focus(); n.setSelectionRange(p, p) } })
    const body = table([
      { label: 'Compare', get: (r) => h('input', { type: 'checkbox', 'aria-label': 'compare ' + r.name, checked: chosen.has(r.id), disabled: !chosen.has(r.id) && chosen.size >= 4, onclick: (e) => e.stopPropagation(), onchange: (e) => { e.target.checked ? chosen.add(r.id) : chosen.delete(r.id); mine.set('compare', [...chosen]); list() } }) },
      { label: 'Run', get: (r) => h('button', { class: 'cps-open' + (r.id === open ? ' sel' : ''), type: 'button', onclick: () => show(r.id) }, h('b', null, r.name), h('span', { class: 'sub' }, ' ' + r.id.slice(0, 15).replace('_', ' '))) },
      { label: 'Tags', get: (r) => (r.tags || []).map((t) => chip(t, 'tag')) },
      { label: 'Grid', get: (r) => r.grid || r.case }, { label: 'Mode', get: (r) => r.mode === 'dynamic' ? 'dynamic' : 'qss' },
      { label: 'Event', get: (r) => r.event }, { label: 'Attack', get: (r) => r.attack },
      { label: 'Outside limits (s)', right: true, get: (r) => num(r.violation_s) },
      { label: 'Detection', right: true, get: (r) => r.detection === null || r.detection === undefined ? '–' : r.detection + '%' },
      { label: 'Delivered', right: true, get: (r) => num(100 * r.delivery, 1) + '%' }
    ], rows.slice(0, 200), runs.length ? 'No run matches the search' : 'No finished runs yet. Start one on the Experiments page.')
    listBox.replaceChildren(h('div', { class: 'cps-bar' }, input, h('span', { class: 'sub' }, `${rows.length} of ${runs.length} runs`), h('span', { class: 'grow' }),
      h('button', { class: 'cps-go', type: 'button', disabled: chosen.size < 2, onclick: compare }, chosen.size < 2 ? 'Select 2–4 runs to compare' : `Compare ${chosen.size} runs`)), h('div', { class: 'cps-runs' }, body))
  }

  async function show (id) {
    open = id; mine.set('run', id); list()
    const t = ++token; const sync = new Sync(); let bus = null
    detail.classList.add('busy')
    try {
      const p = '/api/runs/' + id
      const [r, tl] = await Promise.all([api(p), api(p + '/timeline')])
      const [series, states, dyn] = await Promise.all([api(p + '/series'), api(p + '/states').catch(() => null), r.meta.args.mode === 'dynamic' ? api(p + '/dynamics').catch(() => null) : null])
      series.dynamics = !!dyn
      const drawing = states ? await api('/api/grids/' + states.grid + '/drawing').catch(() => null) : null
      if (t !== token || !alive) return
      const events = tl.items; const xrange = [0, tl.duration]
      const charts = h('div', { class: 'cps-figs' }, runCharts(series, sync, events, xrange))
      const busBox = h('select', { 'aria-label': 'Bus to plot', onchange: () => plot(Number(busBox.value)) }, (states ? states.buses : [series.bus]).map((b) => h('option', { value: b }, 'bus ' + b)))
      busBox.value = series.bus
      async function plot (b) {
        bus = b; busBox.value = b
        if (view) view.pick(b)
        try {
          const s = { ...await api(p + '/series?bus=' + b), dynamics: !!dyn }
          if (t !== token || bus !== b) return
          sync.members = new Set([...sync.members].filter((m) => m.keep))
          charts.replaceChildren(...runCharts(s, sync, events, xrange))
        } catch (e) { charts.prepend(failed(e)) }
      }
      let view = null; const moment = h('div')
      const strip = timeline(events, tl.duration, sync)
      sync.members.forEach((m) => { m.keep = true })
      charts.replaceChildren(...runCharts(series, sync, events, xrange))
      const resp = responsePanel(); if (dyn) resp.show(dyn, { sync, events, xrange, bands: series.attack_windows || [] })
      if (states && drawing) {
        view = gridView(drawing, states, plot)
        const S = states.states; const prof = h('div'); const label = h('span', { class: 'cps-now' })
        let timer = null
        const slider = h('input', { type: 'range', min: 0, max: S.length - 1, step: 1, 'aria-label': 'Moment of the run', oninput: () => at(Number(slider.value)) })
        const at = (i) => {
          slider.value = i
          const s = S[i]
          label.textContent = `t = ${num(s.t, 2)} s` + (s.alarm ? ' · bad data alarm' : '')
          view.update({ ...s, buses: states.buses, attacked: states.attacks.filter((x) => s.t >= x.window_s[0] && s.t < x.window_s[1]).flatMap((x) => x.compromised_pmus || []), linesOut: states.lines_out.filter((l) => s.t >= l.t) })
          prof.replaceChildren(profileChart({ ...s, buses: states.buses }, states.vmin, states.vmax))
        }
        const jump = (time) => at(S.reduce((b, s, i) => (Math.abs(s.t - time) < Math.abs(S[b].t - time) ? i : b), 0))
        const play = h('button', { class: 'cps-mini', type: 'button', onclick: () => {
          if (timer) { clearInterval(timer); timer = null; play.textContent = '▶ Play'; return }
          if (Number(slider.value) >= S.length - 1) at(0)
          play.textContent = '❚❚ Pause'
          timer = setInterval(() => { if (Number(slider.value) >= S.length - 1 || !play.isConnected) { clearInterval(timer); timer = null; play.textContent = '▶ Play' } else at(Number(slider.value) + 1) }, 120)
        } }, '▶ Play')
        const first = events.find((e) => e.kind === 'attack') || events.find((e) => e.kind === 'event')
        moment.append(h('div', { class: 'cps-bar' }, play, slider, label, events.filter((e) => ['event', 'attack', 'alarm', 'command'].includes(e.kind)).slice(0, 6).map((e) => h('button', { class: 'cps-mini', type: 'button', title: e.text, onclick: () => jump(e.t + 0.05) }, `${e.kind} ${num(e.t, 2)} s`))), view.el, prof)
        first ? jump(first.t + 0.3) : at(S.length - 1)
        view.pick(series.bus)
      } else moment.append(empty('No bus states in this run'))
      const alarms = alarmPanel(); alarms.load(id)
      detail.replaceChildren(section(r.summary.name, actions(id, r), summary(r)),
        section('What happened', strip), dyn ? section('Dynamic response', resp.el) : '', section('Alarms', alarms.el), section('Grid', moment),
        section('Charts', h('div', { class: 'cps-bar' }, h('label', null, 'Voltage of ', busBox), h('span', { class: 'sub' }, 'Drag to zoom all charts, double-click to go back. Arrow keys move the cursor.')), charts),
        section('Network', h('div', { class: 'cps-figs' },
          series.latency_hist ? chart({ title: 'PMU to PDC latency', unit: 'frames', xunit: 'ms', xname: 'latency (ms)', digits: 0, ymin: 0, series: [{ name: 'frames', color: COLOR.true, step: true, points: series.latency_hist }] }) : null,
          chart({ title: 'GridPACK time per grid step', unit: 'ms', digits: 2, ymin: 0, xrange, series: [{ name: 'MPI solve', color: COLOR.true, points: series.gridpack.map((g) => [g[0], g[2]]) }, { name: 'with data exchange', color: COLOR.est, points: series.gridpack.map((g) => [g[0], g[1]]) }] })),
        table([{ label: 'PMU at bus', right: true, get: (x) => x.bus }, { label: 'Delivered', right: true, get: (x) => num(100 * x.delivery, 1) + '%' }, { label: 'Attacked frames', right: true, get: (x) => x.attacked_frames }],
          series.pmus.filter((x) => x.delivery < 0.999 || x.attacked_frames).sort((a, b) => a.delivery - b.delivery).slice(0, 20), 'Every PMU delivered all its frames')))
    } catch (e) { if (t === token) detail.replaceChildren(failed(e)) } finally { if (t === token) detail.classList.remove('busy') }
  }

  function actions (id, r) {
    const p = '/api/runs/' + id; const info = runs.find((x) => x.id === id) || {}; const note = h('span', { class: 'sub', role: 'status' })
    const act = (f) => async () => { try { note.textContent = await f() } catch (e) { note.textContent = e.message } }
    const files = h('details', { class: 'cps-files' }, h('summary', { class: 'cps-mini' }, 'CSV files'), h('div', { class: 'menu' }))
    files.addEventListener('toggle', async () => {
      if (files.open) files.querySelector('.menu').replaceChildren(...(await api(p + '/files')).filter((f) => f.name.endsWith('.csv')).map((f) => h('a', { href: url(p + '/files/' + f.name) }, `${f.name} (${num(f.bytes / 1024, 0)} KB)`)))
    })
    return h('div', { class: 'cps-bar' }, h('span', { class: 'sub' }, id), h('span', { class: 'grow' }), note,
      h('a', { class: 'cps-mini', href: url(p + '/report'), target: '_blank', rel: 'noopener' }, 'Printable report'), h('a', { class: 'cps-mini', href: url(p + '/export.zip') }, 'Download ZIP'), files,
      h('button', { class: 'cps-mini', type: 'button', onclick: act(async () => { await api(p + '/rerun', 'POST'); return 'queued again' }) }, 'Run again'),
      h('button', { class: 'cps-mini', type: 'button', onclick: act(async () => {
        const text = window.prompt('Tags for this run, separated by commas', (info.tags || []).join(', '))
        if (text === null) return ''
        await api(p + '/labels', 'PUT', { tags: text.split(','), note: info.note || '' }); sig = ''; await refresh(); return 'tags saved'
      }) }, 'Tags'),
      h('button', { class: 'cps-mini danger', type: 'button', onclick: act(async () => {
        if (!window.confirm(`Delete run "${r.summary.name}" (${id}) and all its files? This cannot be undone.`)) return ''
        await api(p, 'DELETE'); chosen.delete(id); mine.set('compare', [...chosen]); mine.set('run', null); open = null; ++token; detail.replaceChildren(h('div', { class: 'cps-ok' }, 'Run deleted')); sig = ''; await refresh(); return ''
      }) }, 'Delete'))
  }

  async function compare () {
    const t = ++token; const sync = new Sync(); const ids = [...chosen].sort(); open = null; mine.set('run', null); list()
    detail.classList.add('busy')
    try {
      const R = await Promise.all(ids.map((id) => api('/api/runs/' + id)))
      let bus = R[0].meta.target_bus
      const figs = h('div', { class: 'cps-figs' }); const input = h('input', { type: 'number', min: 1, value: bus, 'aria-label': 'Bus to plot', class: 'cps-tin', onchange: () => { bus = Number(input.value); plot() } })
      const names = R.map((r, i) => `${String.fromCharCode(65 + i)}: ${r.summary.name}`)
      const plot = async () => {
        const S = await Promise.all(ids.map((id) => api(`/api/runs/${id}/series?bus=${bus}`).catch(() => null)))
        if (t !== token) return
        sync.clear()
        const lines = (f) => S.map((s, i) => ({ name: names[i], color: SERIES[i], points: s ? f(s) || [] : [] }))
        const limits = [{ y: R[0].meta.args.vmax, label: 'upper limit' }]
        figs.replaceChildren(
          chart({ sync, title: `True voltage at bus ${bus}`, unit: 'pu', limits, series: lines((s) => s.truth) }), chart({ sync, title: `Voltage at bus ${bus} as seen by the control center`, unit: 'pu', limits, series: lines((s) => s.estimate) }),
          chart({ sync, title: 'Highest true bus voltage', unit: 'pu', limits, series: lines((s) => s.truth_max) }), chart({ sync, title: 'Bad data test relative to its threshold', unit: 'J / threshold', digits: 2, limits: [{ y: 1, label: 'alarm' }], series: lines((s) => s.chi2.map((p) => [p[0], p[1] / p[2]])) }),
          S.some((s) => s && s.freq) ? chart({ sync, title: 'Frequency (centre of inertia)', unit: 'Hz', digits: 3, series: lines((s) => (s.freq || []).map((p) => [p[0], p[1]])) }) : '',
          S.some((s) => s && s.angle_spread) ? chart({ sync, title: 'Rotor angle spread', unit: 'degrees', digits: 1, series: lines((s) => s.angle_spread) }) : '')
      }
      const val = { 'Outside the voltage limits (s)': (r) => r.summary.grid.true_violation_time_s, 'Commands applied': (r) => r.summary.grid.commands_applied, 'Time to detect (s)': (r) => r.summary.attack.type === 'none' ? 'no attack' : r.summary.attack.time_to_detect_s ?? 'not detected', 'Found by the checks over time (s)': (r) => { const v = Object.values(r.summary.checks || {}).map((c) => c.time_to_detect_s).filter((t) => t !== null); return r.summary.attack.type === 'none' ? 'no attack' : v.length ? Math.min(...v) : 'not detected' }, 'Frames with an alarm (%)': (r) => r.summary.attack.detection_rate_pct ?? '–', 'False alarms (%)': (r) => r.summary.control_center.false_alarm_rate_pct, 'Complete PMU sets (%)': (r) => r.summary.control_center.complete_sets_pct, 'Fully observable (%)': (r) => r.summary.control_center.observable_pct, 'Mean estimation error (pu)': (r) => r.summary.control_center.se_mean_abs_err_pu, 'Latency p95 (ms)': (r) => num(r.summary.network.latency_ms.p95, 1), 'Lowest frequency (Hz)': (r) => (r.summary.dynamics || {}).f_min_hz ?? '–' }
      const skip = new Set(['name', 'out', 'helics_port', 'hostfile', 'attack_plan']); const keys = [...new Set(R.flatMap((r) => Object.keys(r.meta.args)))].filter((k) => !skip.has(k))
      const text = (v) => v === null || v === undefined ? '–' : typeof v === 'object' ? JSON.stringify(v) : String(v)
      const differ = keys.filter((k) => new Set(R.map((r) => text(r.meta.args[k]))).size > 1)
      const cols = (f) => [{ label: '', get: (k) => k }, ...R.map((r, i) => ({ label: names[i], right: true, get: (k) => text(f(r, k)) }))]
      detail.replaceChildren(section('Comparison', h('div', { class: 'cps-legend' }, names.map((n, i) => h('span', { class: 'cps-key' }, h('i', { style: `background:${SERIES[i]}` }), n))),
        h('h3', null, 'Results'), table(cols((r, k) => val[k](r)), Object.keys(val)), h('h3', null, 'Settings that differ'), table(cols((r, k) => r.meta.args[k]), differ, 'The runs have the same settings')),
      section('Charts', h('div', { class: 'cps-bar' }, h('label', null, 'Bus ', input), h('span', { class: 'sub' }, 'Drag to zoom all charts, double-click to go back.')), figs))
      await plot()
    } catch (e) { if (t === token) detail.replaceChildren(failed(e)) } finally { if (t === token) detail.classList.remove('busy') }
  }

  async function refresh () {
    if (!alive) return
    batch.refresh()
    try {
      const data = await api('/api/runs')
      if (!alive) return
      const s = JSON.stringify(data)
      if (s !== sig) {
        sig = s; runs = data
        const known = new Set(runs.map((r) => r.id)); chosen = new Set([...chosen].filter((id) => known.has(id)))
        const first = runs.length ? runs[0].id : null
        if (!known.has(open)) open = null
        const fresh = newest && first && first !== newest
        newest = first; list()
        if (first && ((!open && !detail.childNodes.length) || (fresh && !detail.childNodes.length))) show(first)
        else if (open && !detail.childNodes.length) show(open)
      }
    } catch (e) { if (!runs.length) listBox.replaceChildren(failed(e)) }
  }
  refresh(); const timer = setInterval(refresh, 5000)
  return () => { alive = false; clearInterval(timer) }
}
