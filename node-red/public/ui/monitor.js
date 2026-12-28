// PMU Monitor page: phasors from a simulated, software (C37.118) or recorded source in real time.
// It only shows what arrives; nothing on this page controls anything.
import { h, fill, num, api, url, mine, kpi, chip, table, section, empty, failed, COLOR } from './core.js'
import { chart, Sync } from './chart.js'

export function mount (root) {
  let alive = true; let info = null; let grids = []; let recs = []; let shown = mine.get('monitor.pmu'); let sync = new Sync(); let busy = false
  const o = { source: 'simulated', grid: 'ieee14', registry: '', recording: '', speed: 1, loop: false, record: false }
  const pick = h('div'); const status = h('div', { role: 'status' }); const now = h('div', { class: 'cps-stack' }); const list = h('div')
  root.replaceChildren(section('PMU source', pick, status), now, section('Recordings', list))

  function drawPick () {
    const cards = Object.entries(info.sources).map(([id, s]) => h('button', { class: 'cps-scard' + (o.source === id ? ' sel' : ''), type: 'button', disabled: !s.available, 'aria-pressed': String(o.source === id), onclick: () => { o.source = id; drawPick() } },
      s.available ? null : h('span', { class: 'cps-level' }, 'not connected'), h('b', null, s.name), h('span', null, s.text)))
    const field = (text, el, help) => h('label', { class: 'cps-f' }, h('span', null, text), el, help ? h('small', null, help) : null)
    const select = (k, opts) => { const s = h('select', { onchange: () => { o[k] = s.value } }, opts.map(([v, t]) => h('option', { value: v }, t))); s.value = o[k]; return s }
    const box = (k, text) => h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: o[k], onchange: (e) => { o[k] = e.target.checked } }), ' ' + text)
    const area = h('textarea', { rows: 10, spellcheck: 'false', class: 'cps-code', placeholder: 'Empty: the PMUs of the chosen grid', oninput: (e) => { o.registry = e.target.value } }); area.value = o.registry
    fill(pick, h('div', { class: 'cps-cards' }, cards), o.source === 'recorded'
      ? h('div', { class: 'cps-fields' }, field('Recording', select('recording', [['', recs.length ? 'choose …' : 'none yet'], ...recs.map((r) => [r.name, r.name])])), field('Speed', select('speed', [[1, 'real time'], [2, '2 times'], [10, '10 times'], [0, 'as fast as possible']])), box('loop', 'start again at the end'))
      : [h('div', { class: 'cps-fields' }, field('Grid', select('grid', grids.map((g) => [g.id, g.name]))), box('record', 'record everything received')),
          h('details', { class: 'cps-det', open: !!o.registry }, h('summary', null, 'PMU registry: addresses, channels, scaling'), h('div', { class: 'cps-line sub' }, 'YAML. Which PMUs exist, on which bus, and how their raw values become per unit.'), area,
            h('button', { class: 'cps-mini', type: 'button', onclick: async () => { try { o.registry = await (await fetch(url('/api/monitor/registry?grid=' + o.grid))).text(); drawPick() } catch (e) { status.replaceChildren(failed(e)) } } }, 'Fill in the PMUs of the grid'))],
    h('div', { class: 'cps-factions' }, h('button', { class: 'cps-go', type: 'button', disabled: busy, onclick: start }, info.running ? 'Restart with this source' : 'Start monitoring'),
      info.running ? h('button', { class: 'cps-mini danger', type: 'button', onclick: stop }, 'Stop') : null))
  }
  async function start () {
    busy = true; status.replaceChildren(); drawPick()
    try {
      await api('/api/monitor/start', 'POST', { source: o.source, grid: o.grid, record: o.record && o.source !== 'recorded', speed: Number(o.speed), loop: o.loop, ...(o.registry.trim() ? { registry: o.registry } : {}), ...(o.source === 'recorded' ? { recording: o.recording || null } : {}) })
      shown = null; await tick()
    } catch (e) { status.replaceChildren(failed(e)) }
    busy = false; drawPick()
  }
  async function stop () { try { await api('/api/monitor/stop', 'POST') } catch (e) { status.replaceChildren(failed(e)) } await tick(); drawPick(); loadRecs() }

  function draw () {
    const s = info.state
    if (!s) { fill(now, info.running ? section('Now', empty('Starting …')) : info.log ? section('Now', failed({ message: info.log.trim().split('\n').pop() })) : null); return }
    const e = s.estimate; const p = s.pmus.find((x) => x.id === s.shown); const bad = s.pmus.filter((x) => !x.receiving).length; const share = s.sets ? 100 * s.complete / s.sets : null
    const cols = [{ label: 'PMU', get: (x) => h('button', { class: 'cps-open' + (x.id === s.shown ? ' sel' : ''), type: 'button', onclick: () => { shown = x.id; mine.set('monitor.pmu', x.id); tick() } }, h('b', null, x.name)) }, { label: 'Bus', right: true, get: (x) => x.bus },
      { label: 'State', get: (x) => !x.receiving ? chip('no data', 'bad') : !x.valid ? chip('invalid data', 'bad') : !x.synced ? chip('clock not synchronised', 'warn') : chip('good', 'ok') },
      { label: 'Voltage (pu)', right: true, get: (x) => x.v === null ? '–' : x.v.toFixed(4) }, { label: 'Frequency (Hz)', right: true, get: (x) => x.freq === null ? '–' : x.freq.toFixed(3) }, { label: 'Delay (ms)', right: true, get: (x) => info.source === 'recorded' ? '' : num(x.delay_ms, 1) },
      { label: 'Frames', right: true, get: (x) => x.frames }, { label: 'Missing', right: true, get: (x) => x.missing }, { label: 'Unusable', right: true, get: (x) => x.bad }]
    const old = now.querySelector('.cps-runs'); const top = old ? old.scrollTop : 0
    const line = (i) => p.series.map((q) => [q[0], q[i]]); const g = (i) => s.grid_series.map((q) => [q[0], q[i]])
    if (now.querySelector('.cps-figs:hover')) return               // keep the charts still while someone reads them
    sync.clear()
    fill(now, section('Now', h('div', { class: 'cps-tags' }, chip(s.name, 'tag'), s.grid ? chip(s.grid, 'tag') : null, info.running ? chip('receiving', 'run') : chip('ended', ''), s.recording ? chip(`recording: ${s.recording.frames} frames`, 'warn') : null),
      h('div', { class: 'cps-kpis' }, kpi('PMUs with data', `${s.pmus.length - bad} of ${s.pmus.length}`, bad ? 'bad' : 'good'), kpi('Complete sets', num(share, 1) + ' %', share > 99 ? 'good' : 'warn'), kpi('Rate', `${s.rate} frames/s, ${s.nominal_hz} Hz grid`), kpi('Late frames', String(s.late), s.late ? 'warn' : 'good'),
        e && e.observable ? [kpi('Highest voltage', `${num(e.max_v, 3)} pu (bus ${e.max_bus})`, e.max_v > s.vmax ? 'bad' : 'good'), kpi('Lowest voltage', `${num(e.min_v, 3)} pu (bus ${e.min_bus})`, e.min_v < s.vmin ? 'bad' : 'good'), kpi('Bad data test, J / threshold', `${num(e.J, 1)} / ${num(e.thr, 1)}`, e.alarm ? 'bad' : 'good')]
          : kpi('State estimation', s.grid ? 'not observable' : 'no grid model', s.grid ? 'warn' : ''))),
    section('PMUs', h('div', { class: 'cps-runs' }, table(cols, s.pmus))),
    section(`Charts: ${p.name}`, h('div', { class: 'cps-figs' }, chart({ sync, title: 'Voltage magnitude', unit: 'pu', series: [{ name: 'voltage', color: COLOR.true, points: line(1) }] }), chart({ sync, title: 'Frequency', unit: 'Hz', digits: 4, series: [{ name: 'frequency', color: COLOR.true, points: line(3) }] }),
      chart({ sync, title: `Voltage angle relative to ${s.pmus[0].name}`, unit: 'degrees', digits: 2, series: [{ name: 'angle', color: COLOR.true, points: line(2) }] }),
      s.grid_series.length ? chart({ sync, title: 'Bad data test (chi-square)', unit: 'J', digits: 1, series: [{ name: 'J', color: COLOR.violet, points: g(1) }, { name: 'alarm threshold', color: COLOR.limit, dash: true, points: g(2) }] }) : null)),
    section('Alarms', h('div', { class: 'cps-runs' }, table([{ label: 'Severity', get: (a) => h('span', { class: 'cps-sev ' + a.severity }, a.severity) }, { label: 'Alarm', get: (a) => a.text }, { label: 'From (s)', right: true, get: (a) => num(a.t, 1) }, { label: 'To (s)', right: true, get: (a) => a.end === null ? 'active' : num(a.end, 1) }], [...s.alarms].reverse(), 'No alarms'))),
    s.notes.length ? section('Connection', h('pre', { class: 'cps-log' }, s.notes.slice(-8).map((n) => new Date(n.t * 1000).toLocaleTimeString('en-GB') + '  ' + n.text).join('\n'))) : null)
    const fresh = now.querySelector('.cps-runs'); if (fresh) fresh.scrollTop = top
  }
  async function tick () {
    try {
      const was = info && info.running
      info = await api('/api/monitor' + (shown ? '?pmu=' + shown : ''))
      if (!alive) return
      if (was !== info.running) { drawPick(); loadRecs() }
      draw()
    } catch (e) { fill(now, failed(e)) }
  }
  async function loadRecs () {
    try {
      recs = await api('/api/recordings')
      const del = (r) => async () => { if (!window.confirm(`Delete the recording ${r.name}? This cannot be undone.`)) return; try { await api('/api/recordings/' + r.name, 'DELETE'); loadRecs() } catch (e) { status.replaceChildren(failed(e)) } }
      fill(list, table([{ label: 'Recording', get: (r) => r.name }, { label: 'Size (MB)', right: true, get: (r) => r.mb }, { label: '', get: (r) => [h('button', { class: 'cps-mini', type: 'button', onclick: () => { Object.assign(o, { source: 'recorded', recording: r.name }); drawPick() } }, 'Play'), ' ', h('a', { class: 'cps-mini', href: url('/api/recordings/' + r.name) }, 'Download'), ' ', h('button', { class: 'cps-mini danger', type: 'button', onclick: del(r) }, 'Delete')] }], recs, 'None yet: tick "record everything received" before you start.'))
      if (o.source === 'recorded') drawPick()
    } catch (e) { fill(list, failed(e)) }
  }
  async function begin () {
    try { grids = await api('/api/grids'); await tick(); if (info) drawPick(); loadRecs() } catch (e) { fill(pick, failed(e)); if (alive) setTimeout(begin, 3000) }
  }
  begin()
  const timer = setInterval(() => { if (info && (info.running || !info.state)) tick() }, 1000)
  return () => { alive = false; clearInterval(timer) }
}
