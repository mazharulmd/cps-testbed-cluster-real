// Builder page: an experiment put together from blocks. The testbed always runs one loop (grid, PMUs,
// network, control center and back), so blocks go into the stages of that loop instead of being wired
// freely; what the blocks say becomes a normal scenario file for the same runner as the form.
import { h, fill, api, mine, failed, section } from './core.js'
import { EVENTS, BASE, DYNAMICS, fits, needsShared, label, number, select, check, percent, eventFields, attackFields, dynamicFields, toScenario, fromScenario, download, start as send } from './scenario.js'

const STAGES = [
  ['grid', 'Grid model', 'what is simulated'], ['event', 'Grid events', 'what happens in the grid'], ['attack', 'Cyber attacks', 'what an attacker does'],
  ['net', 'PMUs and network', 'how data travel'], ['control', 'Control center', 'how the grid is watched']]
const WAIT = 'waits for late frames'
// blocks other than events and attacks: stage, title, text, the settings they own, and their values when added
const PARTS = {
  grid: ['grid', 'Grid and simulation', 'The grid, dynamic or quasi-steady, and how long.', null, null],
  machines: ['grid', 'Machine dynamics', 'Inertia, damping, regulators, governors, step size.', 'dynamics', { inertia: 0.5 }],
  loss: ['net', 'Packet loss', 'Frames get lost at random.', 'network', { loss: 0.05 }],
  latency: ['net', 'Slow links', 'Longer delay on every link.', 'network', { latency_ms: 40 }],
  wait: ['net', 'Data concentrator', 'How long it ' + WAIT + '.', 'network', { pdc_wait_ms: 60 }],
  shared: ['net', 'Shared network', 'Regional routers and one backbone.', 'network', { topology: 'shared', regions: 4, backbone_mbps: 20 }],
  placement: ['net', 'More PMUs', 'Every bus is seen twice.', 'pmu', { placement: 'redundant' }],
  noise: ['net', 'Noisy PMUs', 'Less exact measurements.', 'pmu', { noise_mag: 0.003, noise_ang: 0.003 }],
  control: ['control', 'Control center', 'Bad data detection and voltage control.', 'control', null]
}
const FIXED = ['grid', 'control']       // every experiment has these
const clone = (x) => JSON.parse(JSON.stringify(x))
const shelf = { get () { try { return JSON.parse(localStorage.getItem('cps.pipelines')) || {} } catch (e) { return {} } }, set (v) { try { localStorage.setItem('cps.pipelines', JSON.stringify(v)); return true } catch (e) { return false } } }

export function mount (root) {
  let cat; let grids = []; let info = null; let alive = true; let nextId = 1; let picked = null; let dragged = null; let checkTimer = null; let checkNo = 0; let gridNo = 0
  let name = 'my-pipeline'; let base = BASE(); let blocks = []
  const palette = h('div', { class: 'cps-pal' }); const canvas = h('div', { class: 'cps-lanes' }); const time = h('div'); const inspector = h('div', { class: 'cps-insp' })
  const verdict = h('div', { role: 'status' }); const status = h('div', { role: 'status' }); const top = h('div', { class: 'cps-bar' }); const go = h('button', { class: 'cps-go', type: 'button', onclick: run }, 'Run this pipeline')
  root.replaceChildren(section('Build an experiment', h('div', { class: 'cps-line sub' }, 'Drag blocks from the palette into the pipeline, or click them to add them. Click a block in the pipeline to change its settings.'), top,
    h('div', { class: 'cps-builder' }, palette, h('div', { class: 'cps-work' }, canvas, h('div', { class: 'cps-loop' }, '↩ commands of the control center go back through the network to the generators'), time, inspector, verdict, h('div', { class: 'cps-factions' }, go, h('button', { class: 'cps-mini', type: 'button', onclick: () => download(scenario()) }, 'Download as scenario file')), status))))

  const block = (kind, type, v) => ({ id: nextId++, kind, type, on: true, v: v || {} })
  const one = (type) => blocks.find((b) => b.type === type)
  const stageOf = (b) => (b.kind === 'part' ? PARTS[b.type][0] : b.kind)
  const title = (b) => (b.kind === 'part' ? PARTS[b.type][1] : b.kind === 'event' ? EVENTS[b.type][0] : cat.attacks[b.type].name)
  const grid = () => one('grid').v
  const active = (kind) => blocks.filter((b) => b.kind === kind && b.on)

  // blocks -> settings, and the other way round
  function scenario () {
    const f = clone(base); Object.assign(f, grid(), { name })
    for (const b of blocks) if (b.on && b.kind === 'part' && PARTS[b.type][3]) Object.assign(f[PARTS[b.type][3]], b.v)
    return toScenario(f, active('event').map((b) => ({ type: b.type, ...b.v })), active('attack').map((b) => ({ type: b.type, ...b.v })))
  }
  function load (s) {
    const x = fromScenario(s); const f = x.f; const d = BASE(); base = f; name = f.name || 'my-pipeline'; blocks = []; picked = null
    blocks.push(block('part', 'grid', { grid: f.grid, mode: f.mode, duration: f.duration, seed: f.seed, realtime: f.realtime }))
    for (const [type, [, , , group, start]] of Object.entries(PARTS)) {
      if (!group || type === 'control') continue
      const keys = Object.keys(type === 'machines' ? DYNAMICS : start); const usual = type === 'machines' ? DYNAMICS : { noise_mag: 0.001, noise_ang: 0.001, ...d[group] }
      const keep = Object.fromEntries(keys.map((k) => [k, f[group][k] ?? usual[k]]))
      const differs = type === 'shared' ? f.network.topology === 'shared' : keys.some((k) => keep[k] !== usual[k])
      if (differs) blocks.push(block('part', type, keep))
      for (const k of keys) base[group][k] = usual[k]           // the block owns these; without it they are as usual
    }
    for (const { type, ...v } of x.events) if (type !== 'none') blocks.push(block('event', type, v))
    for (const { type, ...v } of x.attacks) if (type !== 'none') blocks.push(block('attack', type, v))
    blocks.push(block('part', 'control', { bdd: f.control.bdd, voltage_control: f.control.voltage_control }))
    picked = blocks[0].id; loadGrid()
  }
  async function loadGrid () {
    const no = ++gridNo; info = null; draw()
    try { const got = await api('/api/grids/' + encodeURIComponent(grid().grid)); if (no === gridNo && alive) { info = got; draw() } } catch (e) { if (no === gridNo) fill(verdict, failed(e)) }
  }

  // where a new event or attack fits in time
  function add (kind, type, before) {
    if (kind === 'part' && one(type)) { picked = one(type).id; one(type).on = true; draw(); return }
    const v = kind === 'part' ? { ...(type === 'machines' ? DYNAMICS : {}), ...PARTS[type][4] } : kind === 'event' ? { t: 3 } : { start: 3, end: Math.max(4, Math.min(9, (grid().duration || 10) - 1)) }
    if (kind === 'event') { if (type === 'bus_fault' && grid().grid === 'ieee39') v.bus = 16; for (const [k, , , dflt] of EVENTS[type][2]) v[k] = dflt }
    const b = block(kind, type, v); put(b, before)
    if (kind === 'attack' && needsShared(type) && !(one('shared') && one('shared').on)) add('part', 'shared')
    picked = b.id; status.replaceChildren(); draw()
  }
  function put (b, before) { const i = blocks.findIndex((x) => x.id === before); if (i < 0) blocks.push(b); else blocks.splice(i, 0, b) }
  function shift (b, by) { const same = blocks.filter((x) => stageOf(x) === stageOf(b)); const other = same[same.indexOf(b) + by]; if (!other) return; const i = blocks.indexOf(b); const j = blocks.indexOf(other); blocks[i] = other; blocks[j] = b; draw(); focus(b.id) }
  const focus = (id) => { const el = canvas.querySelector(`[data-id="${id}"] .name`); if (el) el.focus() }

  // problems that can be named at a block, some with a way out
  function problem (b) {
    const g = grid(); const T = g.duration
    if (!b.on) return null
    if (b.kind === 'event') {
      if (!fits(b.type, g.mode)) return ['Needs the ' + (EVENTS[b.type][3] === 'dynamic' ? 'dynamic' : 'quasi-steady') + ' simulation.', () => { g.mode = EVENTS[b.type][3] }]
      if (b.v.t >= T) return [`Starts after the end of the experiment (${T} s).`]
    }
    if (b.kind === 'attack') {
      if (b.type === 'load-alter' && g.mode === 'dynamic') return ['Needs the quasi-steady simulation.', () => { g.mode = 'qss' }]
      if (needsShared(b.type) && !(one('shared') && one('shared').on)) return ['Needs the shared network.', () => add('part', 'shared')]
      if (b.v.end <= b.v.start) return ['Ends before it starts.']
      if (b.v.start >= T) return [`Starts after the end of the experiment (${T} s).`]
    }
    if (b.type === 'machines' && g.mode !== 'dynamic') return ['Has no effect in the quasi-steady simulation.', () => { g.mode = 'dynamic' }]
    return null
  }
  function describe (b) {
    const v = b.v; const pct = (x) => Math.round(1000 * x) / 10 + '%'
    if (b.kind === 'event') return [b.type === 'line_trip' ? `line ${v.bus ?? '?'} – ${v.to ?? '?'}` : `bus ${v.bus ?? '?'}`, b.type === 'bus_fault' ? `cleared after ${v.duration} s` : b.type === 'avr_fault' ? `${v.vset} pu` : b.type === 'load_step' ? `${v.pct}%` : null, `at ${v.t} s`].filter(Boolean).join(', ')
    if (b.kind === 'attack') return `${v.target ? 'bus ' + v.target + ', ' : ''}${v.start} to ${v.end} s`
    return { grid: () => `${(grids.find((g) => g.id === v.grid) || { name: v.grid }).name}, ${v.mode === 'dynamic' ? 'dynamic' : 'quasi-steady'}, ${v.duration} s`,
      machines: () => Object.entries({ inertia: 'inertia ×', damping: 'damping +', avr_gain: 'AVR gain ×', step_ms: 'step (ms) ' }).filter(([k]) => v[k] !== DYNAMICS[k]).map(([k, t]) => t + v[k]).concat(v.governors ? [] : ['no governors']).join(', ') || 'as in the machine data',
      loss: () => pct(v.loss), latency: () => v.latency_ms + ' ms', wait: () => WAIT + ' ' + v.pdc_wait_ms + ' ms', shared: () => `${v.regions} regions, ${v.backbone_mbps} Mbit/s`,
      placement: () => v.placement, noise: () => `magnitude ${pct(v.noise_mag)}, angle ${v.noise_ang} rad`, control: () => `bad data detection ${v.bdd ? 'on' : 'off'}, voltage control ${v.voltage_control ? 'on' : 'off'}` }[b.type]()
  }

  function drawTop () {
    const saved = shelf.get(); const names = Object.keys(saved).sort()
    const from = h('select', { 'aria-label': 'Start from', onchange: () => { const [k, i] = [from.value[0], from.value.slice(1)]; if (k === 'e') load({ ...BASE(), name: 'my-pipeline' }); else if (k === 'c') load(cat.scenarios[Number(i)].scenario); else load(shelf.get()[i]); status.replaceChildren(); drawTop() } }, h('option', { value: '' }, 'Start from …'), h('option', { value: 'e' }, 'an empty pipeline'))
    const group = (text, items) => { const g = document.createElement('optgroup'); g.label = text; g.append(...items); from.append(g) }
    if (names.length) group('Saved in this browser', names.map((n) => h('option', { value: 's' + n }, n)))
    group('Ready-made scenarios', cat.scenarios.map((s, i) => h('option', { value: 'c' + i }, s.title)))
    const file = h('input', { type: 'file', accept: '.yaml,.yml,.json', hidden: true, onchange: async () => {
      const f = file.files[0]; if (!f) return
      try { const r = await api('/api/scenarios/check', 'POST', { filename: f.name, content: await f.text(), encoding: 'text' }); load(r.scenarios[0]); status.replaceChildren(h('div', { class: 'cps-ok' }, r.scenarios.length > 1 ? `The file has ${r.scenarios.length} scenarios; this is the first.` : 'Opened.')); drawTop() } catch (e) { status.replaceChildren(failed(e)) }
      file.value = ''
    } })
    const nameBox = h('input', { class: 'cps-search', style: 'width:200px', 'aria-label': 'Name of the experiment', value: name, maxlength: 40, oninput: (e) => { name = e.target.value; keep() } })
    fill(top, nameBox, from, h('button', { class: 'cps-mini', type: 'button', onclick: () => { const s = scenario(); const all = shelf.get(); all[s.name] = s; const ok = shelf.set(all); status.replaceChildren(ok ? h('div', { class: 'cps-ok' }, `Saved as ${s.name} in this browser. Blocks that are off are not saved.`) : failed({ message: 'This browser does not allow saving; download the file instead.' })); drawTop() } }, 'Save'),
      names.includes(name) ? h('button', { class: 'cps-mini danger', type: 'button', onclick: () => { const all = shelf.get(); delete all[name]; shelf.set(all); drawTop(); status.replaceChildren(h('div', { class: 'cps-ok' }, `Removed ${name} from this browser.`)) } }, 'Forget saved') : null,
      h('button', { class: 'cps-mini', type: 'button', onclick: () => file.click() }, 'Open a scenario file'), file)
  }
  function drawPalette () {
    const item = (kind, type, name, text) => h('button', { class: 'cps-block k-' + (kind === 'part' ? PARTS[type][0] : kind), type: 'button', draggable: 'true', title: text, onclick: () => add(kind, type),
      ondragstart: (e) => { dragged = { kind, type }; e.dataTransfer.setData('text/plain', type); e.dataTransfer.effectAllowed = 'copy'; mark(true) }, ondragend: () => { dragged = null; mark(false) } }, name)
    const group = (name, items, open) => h('details', { open }, h('summary', null, name), items)
    fill(palette, h('b', null, 'Palette'),
      group('Grid model', ['machines'].map((k) => item('part', k, PARTS[k][1], PARTS[k][2])), true),
      group('Grid events', Object.entries(EVENTS).map(([k, d]) => item('event', k, d[0].replace(' (wrong setpoint)', ''), d[4])), true),
      cat.groups.map((g) => group((g === 'Sensor faults' ? '' : 'Attacks: ') + g, Object.entries(cat.attacks).filter(([, a]) => a.group === g).map(([k, a]) => item('attack', k, a.name, `${a.text} ${a.expect}`)), g === 'Measurements')),
      group('PMUs and network', Object.entries(PARTS).filter(([, p]) => p[0] === 'net').map(([k, p]) => item('part', k, p[1], p[2])), true))
  }
  const stageOfDrag = () => (dragged ? dragged.id ? stageOf(blocks.find((b) => b.id === dragged.id)) : dragged.kind === 'part' ? PARTS[dragged.type][0] : dragged.kind : null)
  const mark = (on) => { const s = on ? stageOfDrag() : null; canvas.classList.toggle('dragging', on); for (const l of canvas.children) l.classList.toggle('target', l.dataset.stage === s) }
  // a block dropped anywhere on the pipeline goes to its stage; on a block of that stage, before it
  canvas.addEventListener('dragover', (e) => { if (dragged) e.preventDefault() })
  canvas.addEventListener('drop', (e) => {
    if (!dragged) return
    e.preventDefault(); const d = dragged; const on = e.target.closest('.cps-blk'); const stage = stageOfDrag(); dragged = null
    const at = on && blocks.find((b) => b.id === Number(on.dataset.id)); const before = at && stageOf(at) === stage ? at.id : undefined
    if (d.id) { if (d.id !== before) { const b = blocks.find((x) => x.id === d.id); blocks.splice(blocks.indexOf(b), 1); put(b, before); picked = b.id } draw() } else add(d.kind, d.type, before)
  })

  function drawCanvas () {
    fill(canvas, STAGES.map(([stage, name, sub]) => {
      const mineHere = blocks.filter((b) => stageOf(b) === stage)
      return h('div', { class: 'cps-lane k-' + stage, 'data-stage': stage }, h('div', { class: 'head' }, h('b', null, name), h('small', null, sub)), mineHere.map((b, i) => {
        const bad = problem(b); const fixed = FIXED.includes(b.type); const tool = (text, aria, fn, off) => h('button', { type: 'button', class: 'tool', 'aria-label': `${aria}: ${title(b)}`, title: aria, disabled: off, onclick: (e) => { e.stopPropagation(); fn() } }, text)
        return h('div', { class: 'cps-blk' + (b.on ? '' : ' off') + (picked === b.id ? ' sel' : '') + (bad ? ' bad' : ''), 'data-id': b.id, draggable: String(!fixed), onclick: () => { picked = b.id; draw() },
          ondragstart: (e) => { dragged = { id: b.id }; e.dataTransfer.setData('text/plain', String(b.id)); e.dataTransfer.effectAllowed = 'move'; mark(true) }, ondragend: () => { dragged = null; mark(false) } },
        h('button', { class: 'name', type: 'button', 'aria-pressed': String(picked === b.id), onclick: (e) => { e.stopPropagation(); picked = b.id; draw(); focus(b.id) } }, title(b)), h('small', { class: 'what' }, b.on ? describe(b) : 'off'),
        bad ? h('small', { class: 'why' }, bad[0], ' ', bad[1] ? h('button', { class: 'cps-mini', type: 'button', onclick: (e) => { e.stopPropagation(); bad[1](); draw() } }, 'Fix') : null) : null,
        fixed ? null : h('div', { class: 'tools' }, tool(b.on ? 'Turn off' : 'Turn on', b.on ? 'Turn off' : 'Turn on', () => { b.on = !b.on; draw() }), mineHere.length > 1 && stage !== 'grid' ? [tool('↑', 'Move up', () => shift(b, -1), i === 0), tool('↓', 'Move down', () => shift(b, 1), i === mineHere.length - 1)] : null,
          tool('×', 'Remove', () => { blocks = blocks.filter((x) => x !== b); if (picked === b.id) picked = grid() && one('grid').id; draw() })))
      }), mineHere.length ? null : h('div', { class: 'none' }, { event: 'No event: the grid stays calm.', attack: 'No attack.', net: 'Usual: private links, 10 ms, no loss, fewest PMUs.' }[stage] || ''))
    }))
  }
  function drawTime () {
    const T = Number(grid().duration) || 10; const at = (t) => Math.max(0, Math.min(100, 100 * t / T))
    const rows = [...active('event').map((b) => [b, b.v.t, b.type === 'bus_fault' ? b.v.t + b.v.duration : b.v.t]), ...active('attack').map((b) => [b, b.v.start, b.v.end])]
    fill(time, rows.length ? h('div', { class: 'cps-time' }, rows.map(([b, a, z]) => h('div', { class: 'row' }, h('span', null, title(b)), h('div', { class: 'track' }, h('i', { class: 'k-' + b.kind, style: `left:${at(a)}%;width:max(6px, ${at(z) - at(a)}%)`, title: describe(b) })))), h('div', { class: 'row' }, h('span'), h('div', { class: 'ends' }, h('span', null, '0 s'), h('span', null, T + ' s')))) : null)
  }
  // on: called while typing; the fields themselves stay, so the cursor does too
  function drawInspector () {
    const b = blocks.find((x) => x.id === picked); if (!b) { inspector.replaceChildren(); return }
    const on = () => { drawCanvas(); drawTime(); keep() }; const v = b.v; const c = { info, cat, on }
    let text = b.kind === 'part' ? PARTS[b.type][2] : b.kind === 'event' ? EVENTS[b.type][4] : `${cat.attacks[b.type].text} ${cat.attacks[b.type].expect}`
    let body
    if (b.kind !== 'part') {
      const e = b.kind === 'event' ? Object.assign(v, { type: b.type }) : v; if (b.kind === 'attack') v.type = b.type
      body = !info ? h('div', { class: 'cps-empty' }, 'Loading the grid …') : b.kind === 'event' ? eventFields(e, c) : attackFields(v, c)
      if (blocks.filter((x) => x.kind === b.kind && x.on)[0] === b && active(b.kind).length > 1) text += ` The results measure the first ${b.kind === 'event' ? 'event' : 'attack'}: this one.`
    } else {
      body = { grid: () => [label('Grid', select(v, 'grid', grids.map((g) => [g.id, `${g.name} (${g.buses} buses)`]), loadGrid)), label('Simulation', select(v, 'mode', [['dynamic', 'Dynamic: generators, frequency, faults'], ['qss', 'Power flow every 0.5 s (quasi-steady state)']], draw)),
        label('Duration (s)', number(v, 'duration', 1, 10, on)), label('Random seed', number(v, 'seed', 1, 1, on)), check(v, 'realtime', 'run at the speed of the clock', on)],
      machines: () => dynamicFields(v, on), loss: () => label('Packet loss (%)', percent(v, 'loss', on)), latency: () => label('Link latency (ms)', number(v, 'latency_ms', 1, 10, on)), wait: () => label('Waiting time (ms)', number(v, 'pdc_wait_ms', 5, 20, on)),
      shared: () => [label('Regions', number(v, 'regions', 1, 4, on)), label('Backbone rate (Mbit/s)', number(v, 'backbone_mbps', 5, 20, on))], placement: () => label('PMU placement', select(v, 'placement', [['redundant', 'redundant (every bus seen twice)'], ['minimum', 'minimum (fewest PMUs)']], on)),
      noise: () => [label('Magnitude noise (relative)', number(v, 'noise_mag', 0.001, 0.001, on)), label('Angle noise (rad)', number(v, 'noise_ang', 0.001, 0.001, on))], control: () => [check(v, 'bdd', 'bad data detection', on), check(v, 'voltage_control', 'voltage control', on)] }[b.type]()
    }
    fill(inspector, h('fieldset', { class: 'cps-item' }, h('legend', null, 'Settings: ' + title(b)), h('div', { class: 'cps-line sub' }, text), h('div', { class: 'cps-fields' }, body)))
  }
  function draw () { if (!alive) return; drawInspector(); drawCanvas(); drawTime(); keep() }

  // remember the pipeline in this tab, and let the server check it as it would before a run
  function keep () {
    mine.set('pipeline', { name, base, blocks, picked, nextId })
    const bad = blocks.filter((b) => problem(b) && b.type !== 'machines').length; const no = ++checkNo; clearTimeout(checkTimer)
    go.disabled = !!bad
    if (bad) { fill(verdict, h('div', { class: 'cps-err' }, `${bad} block${bad > 1 ? 's need' : ' needs'} attention (marked in red).`)); return }
    if (!info) return
    checkTimer = setTimeout(async () => {
      try { await api('/api/scenarios/check', 'POST', { filename: 'builder', content: JSON.stringify(scenario()), encoding: 'text' }); if (no === checkNo) fill(verdict, h('div', { class: 'cps-ok' }, 'Ready to run.')) } catch (e) { if (no === checkNo) { go.disabled = true; fill(verdict, failed(e)) } }
    }, 350)
  }
  async function run () { go.disabled = true; try { await send(scenario(), status, 'builder') } finally { go.disabled = false } }

  async function start () {
    try { [cat, grids] = await Promise.all([api('/api/catalog'), api('/api/grids')]) } catch (e) { fill(status, failed(e)); if (alive) setTimeout(start, 3000); return }
    if (!alive) return
    status.replaceChildren(); drawPalette()
    const was = mine.get('pipeline')
    if (was && was.blocks && was.blocks.length && was.blocks.every((b) => b.kind === 'part' ? PARTS[b.type] : b.kind === 'event' ? EVENTS[b.type] : cat.attacks[b.type]) && grids.some((g) => g.id === (was.blocks.find((b) => b.type === 'grid') || { v: {} }).v.grid)) { ({ name, base, blocks, picked, nextId } = was); loadGrid() } else load({ ...cat.scenarios[0].scenario, name: 'my-pipeline' })
    drawTop()
  }
  start()
  return () => { alive = false; clearTimeout(checkTimer) }
}
