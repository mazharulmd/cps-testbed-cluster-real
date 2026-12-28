// Experiments page: scenario cards, and a form for one experiment or a batch study. Attacks and
// their settings come from the API's catalogue (webapp/catalog.py), so new ones appear by themselves.
import { h, fill, api, failed, section, num } from './core.js'

const EVENTS = {
  avr_fault: ['Voltage regulator fault (wrong setpoint)', 'gen', [['vset', 'Faulty setpoint (pu)', 0.01, 1.12]]],
  load_step: ['Load step', 'bus', [['pct', 'Change of the load (%)', 5, 20]], 'qss'],
  bus_fault: ['Three-phase short circuit', 'bus', [['duration', 'Cleared after (s)', 0.01, 0.1]], 'dynamic'],
  line_trip: ['Line trip', 'line', [], 'dynamic'], gen_trip: ['Generator trip', 'gen', [], 'dynamic']
}
const BASE = () => ({
  name: 'my-experiment', grid: 'ieee118', mode: 'qss', duration: 10, seed: 1, qlim: true, realtime: false, pmu: { placement: 'minimum' },
  network: { topology: 'private', latency_ms: 10, loss: 0, pdc_wait_ms: 20, regions: 4, backbone_mbps: 20 }, control: { bdd: true, voltage_control: true }
})
const VARY = [['', 'nothing, only the random seed'], ['network.loss', 'packet loss (0-0.9)'], ['network.latency_ms', 'link latency (ms)'], ['network.pdc_wait_ms', 'waiting time of the concentrator (ms)'],
  ['network.backbone_mbps', 'backbone rate (Mbit/s)'], ['pmu.placement', 'PMU placement (minimum, redundant)'], ['pmu.noise_mag', 'PMU magnitude noise'], ['event.vset', 'faulty setpoint (pu)'],
  ['attack.type', 'attack type'], ['attack.target', 'attack target bus'], ['attack.fake', 'voltage shown by the attacker (pu)'], ['attack.delay_ms', 'attack delay (ms)'], ['attack.drop_rate', 'share of frames dropped (0-1)'],
  ['attack.angle_deg', 'GPS angle error (degrees)'], ['attack.drift_deg_s', 'GPS drift (degrees/s)'], ['attack.load_pct', 'change of the loads (%)'], ['attack.flood_mbps', 'flood rate (Mbit/s)']]

export function mount (root) {
  let cat; let grids = []; let cluster = {}; let info = null; let card = null; let study = false; let varied = ''; let values = ''; let seeds = 5; let busy = false; let alive = true
  let f = BASE(); let events = []; let attacks = []; let ranks = null
  const cards = h('div', { class: 'cps-cards' }); const form = h('div'); const status = h('div', { role: 'status' })
  root.replaceChildren(section('Ready-made scenarios', cards), section('New experiment', form, status))

  const label = (text, control, help) => h('label', { class: 'cps-f', title: help }, h('span', null, text), control, help ? h('small', null, help) : null)
  const number = (o, k, step, dflt, on) => h('input', { type: 'number', step: 'any', 'data-step': step, value: o[k] ?? '', placeholder: dflt === undefined ? 'automatic' : String(dflt), oninput: (e) => { o[k] = e.target.value === '' ? null : Number(e.target.value); if (on) on() } })
  const select = (o, k, options, on) => { const s = h('select', { onchange: () => { o[k] = s.value; if (on) on() } }, options.map(([v, t]) => h('option', { value: v }, t))); s.value = o[k]; return s }
  const check = (o, k, text) => h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: o[k], onchange: (e) => { o[k] = e.target.checked } }), ' ' + text)
  const busSelect = (o, k, list, auto) => {
    const s = h('select', { onchange: () => { o[k] = s.value === '' ? null : Number(s.value) } }, auto ? h('option', { value: '' }, 'automatic') : null, (list || []).map((b) => h('option', { value: b }, String(b))))
    if (!auto && !(list || []).includes(o[k])) o[k] = (list || [])[0] ?? null
    s.value = o[k] ?? ''; return s
  }
  const buses = (o, k) => h('input', { value: (o[k] || []).join(', '), placeholder: 'automatic, or e.g. 16, 17', oninput: (e) => { const v = e.target.value.split(/[\s,;-]+/).filter(Boolean).map(Number); o[k] = v.length ? v : null } })

  async function loadGrid () {
    info = null
    try { info = await api('/api/grids/' + encodeURIComponent(f.grid)) } catch (e) { status.replaceChildren(failed(e)) }
    draw()
  }
  function pick (s) {
    card = s.title
    const x = JSON.parse(JSON.stringify(s.scenario)); const b = BASE()
    events = [x.event, ...(x.more_events || [])].filter(Boolean); attacks = [x.attack, ...(x.more_attacks || [])].filter(Boolean)
    f = { ...b, ...x, pmu: { ...b.pmu, ...x.pmu }, network: { ...b.network, ...x.network }, control: { ...b.control, ...x.control } }
    for (const k of ['event', 'attack', 'more_events', 'more_attacks']) delete f[k]
    status.replaceChildren(); drawCards(); loadGrid()
    form.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }
  const drawCards = () => cards.replaceChildren(...cat.scenarios.map((s) => h('button', { class: 'cps-scard' + (card === s.title ? ' sel' : ''), type: 'button', 'aria-pressed': String(card === s.title), onclick: () => pick(s) },
    h('span', { class: 'cps-level ' + s.level }, s.level), h('b', null, s.title), h('span', null, s.text), h('small', null, 'Look for: ' + s.expect))))

  function eventRow (e, i) {
    const def = EVENTS[e.type]
    if (def[1] === 'line' && info && !info.lines.some((l) => l[0] === e.bus && l[1] === e.to) && info.lines.length) [e.bus, e.to] = info.lines[0]
    const line = () => { const s = h('select', { onchange: () => { [e.bus, e.to] = s.value.split('-').map(Number) } }, (info ? info.lines : []).map((l) => h('option', { value: l.join('-') }, l.join(' – ')))); s.value = `${e.bus}-${e.to}`; return s }
    return h('fieldset', { class: 'cps-item' }, h('legend', null, `Event ${i + 1}`), h('div', { class: 'cps-fields' },
      label('What happens', select(e, 'type', Object.entries(EVENTS).filter(([, d]) => !d[3] || d[3] === f.mode).map(([k, d]) => [k, d[0]]), draw)),
      def[1] === 'line' ? label('Line', line()) : label(def[1] === 'gen' ? 'Generator bus' : 'Bus', busSelect(e, 'bus', info ? (def[1] === 'gen' ? info.gens : info.bus_ids) : [])),
      def[2].map(([k, text, step, dflt]) => { if (e[k] === undefined) e[k] = dflt; return label(text, number(e, k, step, dflt)) }), label('At (s)', number(e, 't', 0.1, 4))),
    h('button', { class: 'cps-mini', type: 'button', onclick: () => { events.splice(i, 1); draw() } }, 'Remove'))
  }
  function attackRow (a, i) {
    const def = cat.attacks[a.type]
    const types = h('select', { onchange: () => { attacks[i] = { type: types.value, target: a.target ?? null, start: a.start, end: a.end }; draw() } }, cat.groups.map((g) => {
      const group = document.createElement('optgroup'); group.label = g
      group.append(...Object.entries(cat.attacks).filter(([, x]) => x.group === g).map(([k, x]) => h('option', { value: k }, x.name))); return group
    })); types.value = a.type
    if (['dos-flood', 'mitm'].includes(a.type)) f.network.topology = 'shared'
    const command = /^(cmd|fb)-|^coordinated/.test(a.type)
    return h('fieldset', { class: 'cps-item' }, h('legend', null, `Attack ${i + 1}`), h('div', { class: 'cps-line sub' }, `${def.text} ${def.expect}`), h('div', { class: 'cps-fields' }, label('Attack', types),
      def.fields.map((k) => {
        const d = cat.fields[k]
        const c = d.kind === 'bus' ? busSelect(a, k, info ? (command ? info.gens : info.bus_ids) : [], true) : d.kind === 'buses' ? buses(a, k)
          : d.kind === 'choice' ? (a[k] ??= d.default, select(a, k, d.choices.map((x) => [x, x]))) : number(a, k, d.step, d.default)
        return label(command && k === 'target' ? 'Generator bus' : d.label, c, d.help)
      }), label('From (s)', number(a, 'start', 0.1, 4)), label('To (s)', number(a, 'end', 0.1, 9))),
    h('button', { class: 'cps-mini', type: 'button', onclick: () => { attacks.splice(i, 1); draw() } }, 'Remove'))
  }
  function draw () {
    events = events.filter((e) => !EVENTS[e.type][3] || EVENTS[e.type][3] === f.mode)
    const loss = { pct: Math.round(1000 * f.network.loss) / 10 }; const slots = Math.max(1, cluster.mpi_slots || 1)
    const sh = f.network.topology === 'shared'
    fill(form, h('div', { class: 'cps-fgrid' },
      h('fieldset', null, h('legend', null, 'Experiment'), label('Name', h('input', { value: f.name, maxlength: 40, oninput: (e) => { f.name = e.target.value } })),
        label('Grid', select(f, 'grid', grids.map((g) => [g.id, `${g.name} (${g.buses} buses)`]), loadGrid)),
        label('Simulation', select(f, 'mode', [['qss', 'Power flow every 0.5 s (quasi-steady state)'], ['dynamic', 'Dynamic: generators, frequency, faults']], draw)),
        label('Duration (s)', number(f, 'duration', 1, 10)), h('details', { class: 'cps-det' }, h('summary', null, 'More'), label('Random seed', number(f, 'seed', 1, 1)),
          label(`GridPACK MPI ranks (1–${slots})`, h('input', { type: 'number', min: 1, max: slots, value: ranks ?? '', placeholder: String(cluster.default_np || 1), oninput: (e) => { ranks = e.target.value === '' ? null : Number(e.target.value) } }), 'Small grids are fastest on 1 rank.'),
          check(f, 'qlim', 'generator reactive limits'), check(f, 'realtime', 'run at the speed of the clock'))),
      h('fieldset', null, h('legend', null, 'Network'), label('Layout', select(f.network, 'topology', [['private', 'Private link for every PMU'], ['shared', 'Shared: regional routers, one backbone']], draw)),
        label('Link latency (ms)', number(f.network, 'latency_ms', 1, 10)), label('Packet loss (%)', number(loss, 'pct', 0.5, 0, () => { f.network.loss = Math.min(0.9, Math.max(0, (loss.pct || 0) / 100)) })),
        sh ? label('Backbone rate (Mbit/s)', number(f.network, 'backbone_mbps', 5, 20)) : null, sh ? label('Regions', number(f.network, 'regions', 1, 4)) : null,
        label('Waiting time of the data concentrator (ms)', number(f.network, 'pdc_wait_ms', 5, 20))),
      h('fieldset', null, h('legend', null, 'PMUs and control center'), label('PMU placement', select(f.pmu, 'placement', [['minimum', 'minimum (fewest PMUs)'], ['redundant', 'redundant (every bus seen twice)']])),
        check(f.control, 'bdd', 'bad data detection'), check(f.control, 'voltage_control', 'voltage control'))),
    events.map(eventRow), attacks.map(attackRow),
    h('div', { class: 'cps-bar' }, h('button', { class: 'cps-mini', type: 'button', onclick: () => { events.push({ type: 'avr_fault', bus: null, t: 4 }); draw() } }, '+ Grid event'),
      h('button', { class: 'cps-mini', type: 'button', onclick: () => { attacks.push({ type: 'fdi-simple', target: null, start: 4, end: 9 }); draw() } }, '+ Attack')),
    h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: study, onchange: (e) => { study = e.target.checked; draw() } }), ' Batch study: repeat with different random seeds, and compare averages'),
    study ? h('div', { class: 'cps-fields' }, label('Runs per value', h('input', { type: 'number', min: 1, max: 50, value: seeds, oninput: (e) => { seeds = Number(e.target.value) } })),
      label('Also vary', (() => { const s = h('select', { onchange: () => { varied = s.value; draw() } }, VARY.map(([v, t]) => h('option', { value: v }, t))); s.value = varied; return s })(), varied.startsWith('attack.') ? 'Applies to attack 1.' : null),
      varied ? label('Values', h('input', { value: values, placeholder: 'e.g. 0, 0.02, 0.05', oninput: (e) => { values = e.target.value } })) : null) : null,
    h('div', { class: 'cps-factions' }, h('button', { class: 'cps-go', type: 'button', disabled: busy, onclick: run }, busy ? 'Sending…' : study ? 'Start study' : 'Run experiment'),
      h('button', { class: 'cps-mini', type: 'button', onclick: download }, 'Download as scenario file')))
  }
  function scenario () {
    const clean = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null && v !== undefined && v !== ''))
    const s = { ...clean(f), name: (f.name || 'experiment').replace(/[^A-Za-z0-9_-]+/g, '-').slice(0, 40), pmu: clean(f.pmu), network: clean(f.network), control: clean(f.control) }
    if (ranks) s.mpi_np = ranks
    if (events.length) { s.event = clean(events[0]); if (events.length > 1) s.more_events = events.slice(1).map(clean) }
    if (attacks.length) { s.attack = clean(attacks[0]); if (attacks.length > 1) s.more_attacks = attacks.slice(1).map(clean) }
    return s
  }
  async function run () {
    busy = true; draw(); status.replaceChildren()
    try {
      if (study) {
        const vals = varied ? values.split(/[,;\s]+/).filter(Boolean).map((v) => (Number.isNaN(Number(v)) ? v : Number(v))) : []
        const r = await api('/api/studies', 'POST', { name: scenario().name.slice(0, 30), scenario: scenario(), seeds, ...(varied ? { setting: varied, values: vals } : {}) })
        status.replaceChildren(h('div', { class: 'cps-ok' }, `Study started with ${r.runs} runs. `, h('a', { href: '/dashboard/results' }, 'See its table on the Results page')))
      } else {
        const jobs = await api('/api/scenarios', 'POST', { filename: 'dashboard form', content: JSON.stringify(scenario()), encoding: 'text' })
        status.replaceChildren(h('div', { class: 'cps-ok' }, `Queued: ${jobs.map((j) => j.request.name + ' on ' + j.grid).join(', ')}. `, h('a', { href: '/dashboard/live' }, 'Follow it on the Live page')))
      }
    } catch (e) { status.replaceChildren(failed(e)) }
    busy = false; draw()
  }
  function download () {
    const s = scenario()    // JSON is valid YAML
    const a = h('a', { href: URL.createObjectURL(new Blob(['# CPS testbed scenario. Upload it on the Experiments page.\n' + JSON.stringify(s, null, 2) + '\n'], { type: 'text/yaml' })), download: s.name + '.yaml' })
    a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000)
  }
  async function start () {
    try {
      [cat, grids, cluster] = await Promise.all([api('/api/catalog'), api('/api/grids'), api('/api/cluster')])
      if (!alive) return
      if (!grids.some((g) => g.id === f.grid) && grids.length) f.grid = grids[0].id
      drawCards(); await loadGrid()
    } catch (e) { form.replaceChildren(failed(e)); if (alive) setTimeout(start, 3000) }
  }
  start()
  // grids uploaded meanwhile appear in the list
  const timer = setInterval(async () => { try { const g = await api('/api/grids'); if (alive && cat && g.length !== grids.length) { grids = g; draw() } } catch (e) { /* next time */ } }, 5000)
  return () => { alive = false; clearInterval(timer) }
}
