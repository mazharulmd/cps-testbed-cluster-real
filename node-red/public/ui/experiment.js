// Experiments page: scenario cards, and a form for one experiment or a batch study. Attacks and
// their settings come from the API's catalogue (webapp/catalog.py), so new ones appear by themselves.
import { h, fill, api, mine, failed, section, table } from './core.js'
import { EVENTS, BASE, FIRST_EVENT, fits, needsShared, label, number, select, check, percent, eventFields, attackFields, dynamicFields, toScenario, fromScenario, download, start as send } from './scenario.js'

const VARY = [['', 'nothing, only the random seed'], ['network.loss', 'packet loss (0-0.9)'], ['network.latency_ms', 'link latency (ms)'], ['network.pdc_wait_ms', 'waiting time of the concentrator (ms)'],
  ['network.backbone_mbps', 'backbone rate (Mbit/s)'], ['pmu.placement', 'PMU placement (minimum, redundant)'], ['pmu.noise_mag', 'PMU magnitude noise'], ['event.duration', 'fault clearing time (s)'], ['dynamics.inertia', 'inertia (times the machine data)'], ['dynamics.damping', 'added damping (pu)'], ['dynamics.avr_gain', 'regulator gain (times the data)'], ['event.vset', 'faulty setpoint (pu)'],
  ['attack.type', 'attack type'], ['attack.target', 'attack target bus'], ['attack.fake', 'voltage shown by the attacker (pu)'], ['attack.delay_ms', 'attack delay (ms)'], ['attack.drop_rate', 'share of frames dropped (0-1)'],
  ['attack.angle_deg', 'GPS angle error (degrees)'], ['attack.drift_deg_s', 'GPS drift (degrees/s)'], ['attack.load_pct', 'change of the loads (%)'], ['attack.flood_mbps', 'flood rate (Mbit/s)']]

export function mount (root) {
  let cat; let grids = []; let cluster = {}; let info = null; let card = null; let study = false; let varied = ''; let values = ''; let seeds = 5; let busy = false; let alive = true
  let f = BASE(); let events = [FIRST_EVENT()]; let attacks = []; let ranks = null; let machines = null; let showMachines = false
  const cards = h('div'); const form = h('div'); const status = h('div', { role: 'status' })
  root.replaceChildren(section('Ready-made scenarios', cards), section('New experiment', form, status))

  async function loadGrid () {
    info = null; machines = null
    try { info = await api('/api/grids/' + encodeURIComponent(f.grid)) } catch (e) { status.replaceChildren(failed(e)) }
    draw()
  }
  function pick (s, scroll = true) {
    card = s.title; ({ f, events, attacks } = fromScenario(s.scenario))
    status.replaceChildren(); drawCards(); loadGrid()
    if (scroll) form.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }
  const drawCards = () => fill(cards, [[true, 'Dynamic simulations', 'Generators, regulators and governors move in time: rotor angles, frequency and voltage transients.'], [false, 'Power flow every 0.5 s', 'Quasi-steady state: quicker, for studies of attacks and voltage control.']].map(([dynamic, title, text]) => [
    h('h3', { class: 'cps-group' }, title, h('span', { class: 'sub' }, ' ' + text)), h('div', { class: 'cps-cards' }, cat.scenarios.filter((s) => s.dynamic === dynamic).map((s) => h('button', { class: 'cps-scard' + (card === s.title ? ' sel' : ''), type: 'button', 'aria-pressed': String(card === s.title), onclick: () => pick(s) },
      h('span', null, h('span', { class: 'cps-level ' + s.level }, s.level), ' ', h('span', { class: 'cps-level' }, s.scenario.grid.replace('ieee', 'IEEE '))), h('b', null, s.title), h('span', null, s.text), h('small', null, 'Look for: ' + s.expect))))]))

  function eventRow (e, i) {
    return h('fieldset', { class: 'cps-item' }, h('legend', null, `Event ${i + 1}`), h('div', { class: 'cps-fields' },
      label('What happens', select(e, 'type', Object.entries(EVENTS).filter(([k]) => fits(k, f.mode)).map(([k, d]) => [k, d[0]]), draw)), eventFields(e, { info })),
    h('button', { class: 'cps-mini', type: 'button', onclick: () => { events.splice(i, 1); draw() } }, 'Remove'))
  }
  function attackRow (a, i) {
    const def = cat.attacks[a.type]
    const types = h('select', { onchange: () => { attacks[i] = { type: types.value, target: a.target ?? null, start: a.start, end: a.end }; draw() } }, cat.groups.map((g) => {
      const group = document.createElement('optgroup'); group.label = g
      group.append(...Object.entries(cat.attacks).filter(([k, x]) => x.group === g && !(k === 'load-alter' && f.mode === 'dynamic')).map(([k, x]) => h('option', { value: k }, x.name))); return group
    })); types.value = a.type
    if (needsShared(a.type)) f.network.topology = 'shared'
    return h('fieldset', { class: 'cps-item' }, h('legend', null, `Attack ${i + 1}`), h('div', { class: 'cps-line sub' }, `${def.text} ${def.expect}`), h('div', { class: 'cps-fields' }, label('Attack', types), attackFields(a, { info, cat })),
      h('button', { class: 'cps-mini', type: 'button', onclick: () => { attacks.splice(i, 1); draw() } }, 'Remove'))
  }
  function machineTable () {
    const box = h('div'); const det = h('details', { class: 'cps-det', open: showMachines }, h('summary', null, 'Machine data of this grid'), box)
    const show = () => fill(box, !machines ? h('div', { class: 'cps-empty' }, 'Loading …') : [h('div', { class: 'cps-line sub' }, `Source: ${machines.source}`), h('div', { class: 'cps-runs' }, table([{ label: 'Bus', right: true, get: (m) => m.bus }, { label: 'Power (MW)', right: true, get: (m) => Math.round(m.mw) }, { label: 'Rating (MVA)', right: true, get: (m) => Math.round(m.mva) }, { label: 'Inertia H (s)', right: true, get: (m) => Number(m.h.toFixed(2)) }, { label: 'Models', get: (m) => m.models.join(', ') + (m.typical ? ' (typical data)' : '') }], machines.machines))])
    det.addEventListener('toggle', async () => { showMachines = det.open; if (det.open && !machines) { show(); try { machines = await api('/api/grids/' + encodeURIComponent(f.grid) + '/machines') } catch (e) { fill(box, failed(e)); return } } show() })
    return det
  }
  function draw () {
    events = events.filter((e) => fits(e.type, f.mode)); if (f.mode === 'dynamic') attacks = attacks.filter((a) => a.type !== 'load-alter')
    const slots = Math.max(1, cluster.mpi_slots || 1)
    const sh = f.network.topology === 'shared'
    fill(form, h('div', { class: 'cps-fgrid' },
      h('fieldset', null, h('legend', null, 'Experiment'), label('Name', h('input', { value: f.name, maxlength: 40, oninput: (e) => { f.name = e.target.value } })),
        label('Grid', select(f, 'grid', grids.map((g) => [g.id, `${g.name} (${g.buses} buses)`]), loadGrid)),
        label('Simulation', select(f, 'mode', [['dynamic', 'Dynamic: generators, frequency, faults'], ['qss', 'Power flow every 0.5 s (quasi-steady state)']], draw)),
        label('Duration (s)', number(f, 'duration', 1, 10)), h('details', { class: 'cps-det' }, h('summary', null, 'More'), label('Random seed', number(f, 'seed', 1, 1)),
          label(`GridPACK MPI ranks (1–${slots})`, h('input', { type: 'number', min: 1, max: slots, value: ranks ?? '', placeholder: String(cluster.default_np || 1), oninput: (e) => { ranks = e.target.value === '' ? null : Number(e.target.value) } }), 'Small grids are fastest on 1 rank.'),
          check(f, 'qlim', 'generator reactive limits'), check(f, 'realtime', 'run at the speed of the clock'))),
      f.mode === 'dynamic' ? h('fieldset', { class: 'cps-dyn' }, h('legend', null, 'Dynamics of the machines'), dynamicFields(f.dynamics)) : null,
      h('fieldset', null, h('legend', null, 'Network'), label('Layout', select(f.network, 'topology', [['private', 'Private link for every PMU'], ['shared', 'Shared: regional routers, one backbone']], draw)),
        label('Link latency (ms)', number(f.network, 'latency_ms', 1, 10)), label('Packet loss (%)', percent(f.network, 'loss')),
        sh ? label('Backbone rate (Mbit/s)', number(f.network, 'backbone_mbps', 5, 20)) : null, sh ? label('Regions', number(f.network, 'regions', 1, 4)) : null,
        label('Waiting time of the data concentrator (ms)', number(f.network, 'pdc_wait_ms', 5, 20))),
      h('fieldset', null, h('legend', null, 'PMUs and control center'), label('PMU placement', select(f.pmu, 'placement', [['minimum', 'minimum (fewest PMUs)'], ['redundant', 'redundant (every bus seen twice)']])),
        check(f.control, 'bdd', 'bad data detection'), check(f.control, 'voltage_control', 'voltage control'))),
    f.mode === 'dynamic' ? machineTable() : null, events.map(eventRow), attacks.map(attackRow),
    h('div', { class: 'cps-bar' }, h('button', { class: 'cps-mini', type: 'button', onclick: () => { events.push(f.mode === 'dynamic' ? FIRST_EVENT() : { type: 'avr_fault', bus: null, t: 4 }); draw() } }, '+ Grid event'),
      h('button', { class: 'cps-mini', type: 'button', onclick: () => { attacks.push({ type: 'fdi-simple', target: null, start: 4, end: 9 }); draw() } }, '+ Attack')),
    h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: study, onchange: (e) => { study = e.target.checked; draw() } }), ' Batch study: repeat with different random seeds, and compare averages'),
    study ? h('div', { class: 'cps-fields' }, label('Runs per value', h('input', { type: 'number', min: 1, max: 50, value: seeds, oninput: (e) => { seeds = Number(e.target.value) } })),
      label('Also vary', (() => { const s = h('select', { onchange: () => { varied = s.value; draw() } }, VARY.map(([v, t]) => h('option', { value: v }, t))); s.value = varied; return s })(), varied.startsWith('attack.') ? 'Applies to attack 1.' : null),
      varied ? label('Values', h('input', { value: values, placeholder: 'e.g. 0, 0.02, 0.05', oninput: (e) => { values = e.target.value } })) : null) : null,
    h('div', { class: 'cps-factions' }, h('button', { class: 'cps-go', type: 'button', disabled: busy, onclick: run }, busy ? 'Sending…' : study ? 'Start study' : 'Run experiment'),
      h('button', { class: 'cps-mini', type: 'button', onclick: () => download(scenario()) }, 'Download as scenario file')))
  }
  const scenario = () => toScenario(f, events, attacks, ranks)
  async function run () {
    busy = true; draw(); status.replaceChildren()
    try {
      if (study) {
        const vals = varied ? values.split(/[,;\s]+/).filter(Boolean).map((v) => (Number.isNaN(Number(v)) ? v : Number(v))) : []
        const r = await api('/api/studies', 'POST', { name: scenario().name.slice(0, 30), scenario: scenario(), seeds, ...(varied ? { setting: varied, values: vals } : {}) })
        status.replaceChildren(h('div', { class: 'cps-ok' }, `Study started with ${r.runs} runs. `, h('a', { href: '/dashboard/results' }, 'See its table on the Results page')))
      } else {
        await send(scenario(), status, 'dashboard form')
      }
    } catch (e) { status.replaceChildren(failed(e)) }
    busy = false; draw()
  }
  async function start () {
    try {
      [cat, grids, cluster] = await Promise.all([api('/api/catalog'), api('/api/grids'), api('/api/cluster')])
      if (!alive) return
      if (!grids.some((g) => g.id === f.grid) && grids.length) f.grid = grids[0].id
      const wanted = mine.get('pick'); mine.set('pick', null)       // chosen on the Guide page
      const first = cat.scenarios.find((x) => x.title === wanted)
      if (first) { pick(first); return }
      card = cat.scenarios[0].title; ({ f, events, attacks } = fromScenario(cat.scenarios[0].scenario))
      drawCards(); await loadGrid()
    } catch (e) { form.replaceChildren(failed(e)); if (alive) setTimeout(start, 3000) }
  }
  start()
  // grids uploaded meanwhile appear in the list
  const timer = setInterval(async () => { try { const g = await api('/api/grids'); if (alive && cat && g.length !== grids.length) { grids = g; draw() } } catch (e) { /* next time */ } }, 5000)
  return () => { alive = false; clearInterval(timer) }
}
