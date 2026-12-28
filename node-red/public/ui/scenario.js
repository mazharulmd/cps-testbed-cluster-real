// One experiment as the dashboard edits it, shared by the form and the builder: defaults, the fields
// of events and attacks, and the scenario file it becomes.
import { h, api, mine, failed } from './core.js'

// type: label, what it needs, settings, simulation mode it is limited to
export const EVENTS = {
  bus_fault: ['Three-phase short circuit', 'bus', [['duration', 'Fault clearing time (s)', 0.01, 0.1]], 'dynamic', 'The voltage at a bus drops to zero until protection clears the fault.'],
  gen_trip: ['Generator trip', 'gen', [], 'dynamic', 'A power plant disconnects; the frequency falls.'],
  line_trip: ['Line trip', 'line', [], 'dynamic', 'A line opens and its power takes other ways.'],
  avr_fault: ['Voltage regulator fault (wrong setpoint)', 'gen', [['vset', 'Faulty setpoint (pu)', 0.01, 1.12]], null, 'A generator drives its voltage to a wrong value.'],
  load_step: ['Load step', 'bus', [['pct', 'Change of the load (%)', 5, 20]], 'qss', 'The load at a bus jumps.']
}
export const fits = (type, mode) => !EVENTS[type][3] || EVENTS[type][3] === mode
export const needsShared = (type) => ['dos-flood', 'mitm'].includes(type)
export const DYNAMICS = { step_ms: 5, inertia: 1, damping: 0, avr_gain: 1, governors: true }
export const BASE = () => ({
  name: 'my-experiment', grid: 'ieee39', mode: 'dynamic', duration: 15, seed: 1, qlim: true, realtime: false, pmu: { placement: 'minimum' },
  network: { topology: 'private', latency_ms: 10, loss: 0, pdc_wait_ms: 20, regions: 4, backbone_mbps: 20 }, control: { bdd: true, voltage_control: true }, dynamics: { ...DYNAMICS }
})
export const FIRST_EVENT = () => ({ type: 'bus_fault', bus: 16, duration: 0.1, t: 3 })

export const label = (text, control, help) => h('label', { class: 'cps-f', title: help }, h('span', null, text), control, help ? h('small', null, help) : null)
export const number = (o, k, step, dflt, on) => h('input', { type: 'number', step: 'any', 'data-step': step, value: o[k] ?? '', placeholder: dflt === undefined ? 'automatic' : String(dflt), oninput: (e) => { o[k] = e.target.value === '' ? null : Number(e.target.value); if (on) on() } })
export const select = (o, k, options, on) => { const s = h('select', { onchange: () => { o[k] = s.value; if (on) on() } }, options.map(([v, t]) => h('option', { value: v }, t))); s.value = o[k]; return s }
export const check = (o, k, text, on) => h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: o[k], onchange: (e) => { o[k] = e.target.checked; if (on) on() } }), ' ' + text)
export function percent (o, k, on) { const x = { pct: Math.round(1000 * o[k]) / 10 }; return number(x, 'pct', 0.5, 0, () => { o[k] = Math.min(0.9, Math.max(0, (x.pct || 0) / 100)); if (on) on() }) }
function busSelect (o, k, list, auto, on) {
  const s = h('select', { onchange: () => { o[k] = s.value === '' ? null : Number(s.value); if (on) on() } }, auto ? h('option', { value: '' }, 'automatic') : null, (list || []).map((b) => h('option', { value: b }, String(b))))
  if (!auto && (list || []).length && !list.includes(o[k])) o[k] = list[0]
  s.value = o[k] ?? ''; return s
}
const buses = (o, k, on) => h('input', { value: (o[k] || []).join(', '), placeholder: 'automatic, or e.g. 16, 17', oninput: (e) => { const v = e.target.value.split(/[\s,;-]+/).filter(Boolean).map(Number); o[k] = v.length ? v : null; if (on) on() } })

// c: {info: grid, cat: catalogue, on: called after a change}
export function eventFields (e, c) {
  const def = EVENTS[e.type]; const info = c.info
  if (def[1] === 'line' && info && info.lines.length && !info.lines.some((l) => l[0] === e.bus && l[1] === e.to)) [e.bus, e.to] = info.lines[0]
  const line = () => { const s = h('select', { onchange: () => { [e.bus, e.to] = s.value.split('-').map(Number); if (c.on) c.on() } }, (info ? info.lines : []).map((l) => h('option', { value: l.join('-') }, l.join(' – ')))); s.value = `${e.bus}-${e.to}`; return s }
  return [def[1] === 'line' ? label('Line', line()) : label(def[1] === 'gen' ? 'Generator bus' : 'Bus', busSelect(e, 'bus', info ? (def[1] === 'gen' ? info.gens : info.bus_ids) : [], false, c.on)),
    def[2].map(([k, text, step, dflt]) => { if (e[k] === undefined) e[k] = dflt; return label(text, number(e, k, step, dflt, c.on)) }), label('At (s)', number(e, 't', 0.1, 4, c.on))]
}
export const isCommand = (type) => /^(cmd|fb)-|^coordinated/.test(type)
export function attackFields (a, c) {
  const info = c.info; const command = isCommand(a.type)
  return [c.cat.attacks[a.type].fields.map((k) => {
    const d = c.cat.fields[k]
    const el = d.kind === 'bus' ? busSelect(a, k, info ? (command ? info.gens : info.bus_ids) : [], true, c.on) : d.kind === 'buses' ? buses(a, k, c.on)
      : d.kind === 'choice' ? (a[k] ??= d.default, select(a, k, d.choices.map((x) => [x, x]), c.on)) : number(a, k, d.step, d.default, c.on)
    return label(command && k === 'target' ? 'Generator bus' : d.label, el, d.help)
  }), label('From (s)', number(a, 'start', 0.1, 4, c.on)), label('To (s)', number(a, 'end', 0.1, 9, c.on))]
}
export const dynamicFields = (d, on) => [
  label('Integration step (ms)', number(d, 'step_ms', 0.5, 5, on), '0.5 to 10. Smaller is slower; 5 is accurate for these grids.'),
  label('Inertia (times the machine data)', number(d, 'inertia', 0.1, 1, on), '0.1 to 5. Less inertia: the frequency changes faster.'),
  label('Added damping (pu)', number(d, 'damping', 1, 0, on), '0 to 50. More damping: swings die out sooner.'),
  label('Regulator (AVR) gain (times the data)', number(d, 'avr_gain', 0.1, 1, on), '0.1 to 3. How strongly generators correct their voltage.'),
  check(d, 'governors', 'speed governors (stop the fall of the frequency)', on)]

const clean = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null && v !== undefined && v !== ''))
export const fileName = (n) => (n || 'experiment').replace(/[^A-Za-z0-9_-]+/g, '-').slice(0, 40) || 'experiment'

// f: the settings (BASE), events and attacks -> content of a scenario file
export function toScenario (f, events, attacks, ranks) {
  const s = { ...clean(f), name: fileName(f.name), pmu: clean(f.pmu), network: clean(f.network), control: clean(f.control) }
  delete s.dynamics
  if (f.mode === 'dynamic') { const d = Object.fromEntries(Object.entries(clean(f.dynamics || {})).filter(([k, v]) => v !== DYNAMICS[k])); if (Object.keys(d).length) s.dynamics = d }
  if (ranks) s.mpi_np = ranks
  if (events.length) { s.event = clean(events[0]); if (events.length > 1) s.more_events = events.slice(1).map(clean) }
  if (attacks.length) { s.attack = clean(attacks[0]); if (attacks.length > 1) s.more_attacks = attacks.slice(1).map(clean) }
  return s
}
// the other way round, for the ready-made scenarios
export function fromScenario (scenario) {
  const x = JSON.parse(JSON.stringify(scenario)); const b = BASE()
  const f = { ...b, mode: 'qss', duration: 10, grid: 'ieee14', ...x }
  for (const k of ['pmu', 'network', 'control', 'dynamics']) f[k] = { ...b[k], ...x[k] }
  for (const k of ['event', 'attack', 'more_events', 'more_attacks']) delete f[k]
  return { f, events: [x.event, ...(x.more_events || [])].filter(Boolean), attacks: [x.attack, ...(x.more_attacks || [])].filter(Boolean) }
}
export function download (s) {    // JSON is valid YAML
  const a = h('a', { href: URL.createObjectURL(new Blob(['# CPS testbed scenario. Upload it on the Experiments page.\n' + JSON.stringify(s, null, 2) + '\n'], { type: 'text/yaml' })), download: s.name + '.yaml' })
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

// Queue a scenario and show in `box` what becomes of it, with the way to the live view and the results
export async function start (s, box, source) {
  box.replaceChildren(h('div', { class: 'cps-ok' }, 'Sending …'))
  let job
  try { [job] = await api('/api/scenarios', 'POST', { filename: source, content: JSON.stringify(s), encoding: 'text' }) } catch (e) { box.replaceChildren(failed(e)); return null }
  mine.set('live.job', job.id); mine.set('live.bus', null)          // Live follows this run, not another user's
  const link = (to, text) => h('a', { class: 'cps-mini', href: '/dashboard/' + to }, text)
  const tick = async () => {
    if (!box.isConnected) return
    try { job = (await api('/api/jobs')).find((j) => j.id === job.id) || job } catch (e) { setTimeout(tick, 2000); return }
    const st = job.status; const open = st === 'queued' || st === 'running'
    if (st === 'done' && job.run_id) mine.set('run', job.run_id)
    box.replaceChildren(st === 'failed' || st === 'cancelled' ? failed({ message: `${job.request.name}: ${st}. ${job.error || ''}` })
      : h('div', { class: 'cps-ok' }, h('b', null, job.request.name), { queued: ' waits for a free place. ', running: ' is running. ', done: ' has finished. ' }[st], st === 'done' ? link('results', 'Open the results') : link('live', 'Watch it live')))
    if (open) setTimeout(tick, 1000)
  }
  tick()
  return job
}
