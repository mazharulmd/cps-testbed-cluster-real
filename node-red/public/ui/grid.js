// One-line style drawing of the grid: buses coloured by voltage, PMUs, attacks, alarms and open
// lines marked. Click a bus to choose it.
import { h, num } from './core.js'

const LOW = [37, 125, 224]; const MID = [207, 216, 220]; const HIGH = [214, 69, 65]
const mix = (a, b, f) => `rgb(${a.map((x, i) => Math.round(x + (b[i] - x) * f)).join(',')})`

export function gridView (drawing, info, onPick) {
  // info: {vmin, vmax, pmus: [bus]}; update() gets the state of one moment
  const { vmin, vmax } = info; const mid = (vmin + vmax) / 2; const half = (vmax - vmin) / 2
  const n = drawing.buses.length
  const W = 1000; const H = n > 150 ? 760 : 560; const pad = 30; const r = n > 1000 ? 2.5 : n > 200 ? 5 : n > 60 ? 8 : 13
  const at = {}
  drawing.buses.forEach((b) => { at[b.id] = [pad + b.x * (W - 2 * pad), pad + b.y * (H - 2 * pad)] })
  const pmus = new Set(info.pmus)
  let show = 'true'; let state = null; let picked = null; let view = [0, 0, W, H]; let drag = null; let moved = false
  const lines = {}; const nodes = {}
  const g = h('svg', { viewBox: view.join(' '), class: 'cps-gridsvg', role: 'group', 'aria-label': 'Grid diagram' })
  for (const [a, b] of drawing.lines) g.append(lines[a + '-' + b] = h('line', { x1: at[a][0], y1: at[a][1], x2: at[b][0], y2: at[b][1], class: 'ln' }))
  for (const b of drawing.buses) {
    const [x, y] = at[b.id]
    const halo = h('circle', { cx: x, cy: y, r: r + 6, class: 'halo', visibility: 'hidden' })
    const shape = b.gen ? h('rect', { x: x - r, y: y - r, width: 2 * r, height: 2 * r, rx: 2, class: 'bus' }) : h('circle', { cx: x, cy: y, r, class: 'bus' })
    const pmu = pmus.has(b.id) ? h('circle', { cx: x + r, cy: y - r, r: Math.max(r * 0.42, 2), class: 'pmu' }) : null
    const label = n <= 150 ? h('text', { x, y: y + 4, 'text-anchor': 'middle', class: 'id', style: `font-size:${r > 10 ? 11 : 8}px` }, String(b.id)) : null
    const title = h('title', null, `bus ${b.id}`)
    const node = h('g', {
      class: 'node', tabindex: n <= 150 ? 0 : null, role: 'button', 'aria-label': `bus ${b.id}`, onclick: () => { if (!moved) pick(b.id) },
      onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(b.id) } }
    }, halo, shape, pmu, label, title)
    nodes[b.id] = { shape, halo, pmu, title, node }
    g.append(node)
  }
  function pick (bus) { picked = bus; paint(); if (onPick) onPick(bus) }
  function paint () {
    if (!state) return
    const attacked = new Set(state.attacked || []); const removed = new Set(state.removed || [])
    const out = new Set((state.linesOut || []).map((l) => [Math.min(l.from, l.to), Math.max(l.from, l.to)].join('-')))
    for (const [k, el] of Object.entries(lines)) el.setAttribute('class', 'ln' + (out.has(k) ? ' out' : ''))
    state.buses.forEach((bus, i) => {
      const e = nodes[bus]
      if (!e) return
      const t = state.true ? state.true[i] : null; const s = state.est ? state.est[i] : null
      const v = show === 'est' ? s : t
      const f = show === 'diff' ? Math.min(Math.abs((s ?? t) - t) / 0.02, 1) : Math.max(-1, Math.min(1, (v - mid) / half))
      e.shape.setAttribute('fill', v === null || v === undefined ? '#fff' : show === 'diff' ? mix(MID, [106, 76, 226], f) : f < 0 ? mix(MID, LOW, -f) : mix(MID, HIGH, f))
      const bad = show !== 'diff' && (v > vmax || v < vmin)
      e.halo.setAttribute('visibility', bad ? 'visible' : 'hidden')
      e.node.setAttribute('class', 'node' + (picked === bus ? ' picked' : ''))
      if (e.pmu) e.pmu.setAttribute('class', 'pmu' + (removed.has(bus) ? ' removed' : attacked.has(bus) ? ' attacked' : ''))
      e.title.textContent = `bus ${bus}\ntrue ${num(t, 4)} pu\nseen by the control center ${num(s, 4)} pu` + (e.pmu ? '\nPMU' + (attacked.has(bus) ? ', attacked' : '') + (removed.has(bus) ? ', removed as bad data' : '') : '')
    })
  }
  const zoom = (f) => { const [x, y, w, hh] = view; view = [x + w * (1 - f) / 2, y + hh * (1 - f) / 2, w * f, hh * f]; g.setAttribute('viewBox', view.join(' ')) }
  g.addEventListener('pointerdown', (e) => { drag = [e.clientX, e.clientY, view[0], view[1]]; moved = false })
  g.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerType === 'touch') return
    const k = view[2] / g.clientWidth
    if (Math.abs(e.clientX - drag[0]) + Math.abs(e.clientY - drag[1]) > 5) moved = true
    if (moved) { view[0] = drag[2] - (e.clientX - drag[0]) * k; view[1] = drag[3] - (e.clientY - drag[1]) * k; g.setAttribute('viewBox', view.join(' ')) }
  })
  for (const ev of ['pointerup', 'pointerleave']) g.addEventListener(ev, () => { drag = null })
  g.addEventListener('wheel', (e) => { if (e.ctrlKey) { e.preventDefault(); zoom(e.deltaY > 0 ? 1.15 : 0.87) } }, { passive: false })
  const select = h('select', { 'aria-label': 'Colour buses by', onchange: () => { show = select.value; legend(); paint() } },
    h('option', { value: 'true' }, 'True voltage'), h('option', { value: 'est' }, 'Voltage the control center sees'), h('option', { value: 'diff' }, 'Difference between the two'))
  const scale = h('span', { class: 'cps-scale' })
  function legend () {
    scale.replaceChildren(...(show === 'diff'
      ? [h('span', null, '0'), h('i', { style: 'background:linear-gradient(90deg,#cfd8dc,#6a4ce2)' }), h('span', null, '≥ 0.02 pu')]
      : [h('span', null, vmin + ' pu'), h('i', { style: 'background:linear-gradient(90deg,#257de0,#cfd8dc,#d64541)' }), h('span', null, vmax + ' pu')]))
  }
  legend()
  const el = h('div', { class: 'cps-gridview' },
    h('div', { class: 'cps-bar' }, h('label', null, 'Colour by ', select), scale, h('span', { class: 'grow' }),
      h('button', { class: 'cps-mini', type: 'button', title: 'zoom in', 'aria-label': 'zoom in', onclick: () => zoom(0.75) }, '+'),
      h('button', { class: 'cps-mini', type: 'button', title: 'zoom out', 'aria-label': 'zoom out', onclick: () => zoom(1.33) }, '−'),
      h('button', { class: 'cps-mini', type: 'button', onclick: () => { view = [0, 0, W, H]; g.setAttribute('viewBox', view.join(' ')) } }, 'Whole grid')),
    g,
    h('div', { class: 'cps-legend' }, ['gen|Generator bus', 'load|Other bus', 'halo|Outside the voltage limits', 'pmu|PMU', 'attacked|PMU under attack', 'removed|PMU removed as bad data', 'out|Open line']
      .map((x) => { const [c, t] = x.split('|'); return h('span', { class: 'cps-key' }, h('i', { class: 'gk ' + c }), t) })),
    h('div', { class: 'cps-line sub' }, 'The grid files have no map positions; buses are placed by how closely they are connected. Click a bus to plot it.'))
  return { el, update (s) { state = s; paint() }, pick (bus) { picked = bus; paint() } }
}
