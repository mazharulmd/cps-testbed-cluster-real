// Interactive line charts: exact values under the pointer, a cursor linked between charts,
// zoom by dragging, reset by double-click, and a table with the same numbers.
import { h, num, shape } from './core.js'

// charts that share a time axis move together
export class Sync {
  constructor () { this.range = null; this.cursor = null; this.members = new Set() }
  zoom (range) { this.range = range; this.members.forEach((m) => m.draw()) }
  point (t) { this.cursor = t; this.members.forEach((m) => m.mark()) }
  clear () { this.members.clear() }
}

export function ticks (lo, hi, n) {
  const raw = (hi - lo || 1) / n
  const mag = Math.pow(10, Math.floor(Math.log10(raw)))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => (hi - lo) / s <= n) || 10 * mag
  const out = []
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) out.push(Number(v.toFixed(10)))
  return out
}

function nearest (points, x) {
  let lo = 0; let hi = points.length - 1
  if (hi < 0) return null
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (points[m][0] <= x) lo = m; else hi = m }
  return Math.abs(points[lo][0] - x) <= Math.abs(points[hi][0] - x) ? points[lo] : points[hi]
}

export const EVENT = {
  event: ['#d35400', 'grid event'], attack: ['#c62828', 'attack'], violation: ['#ad1457', 'violation'],
  alarm: ['#6a4ce2', 'first alarm'], command: ['#1565c0', 'command'], recovery: ['#2e7d32', 'recovery'],
  unacknowledged: ['#8d6e00', 'no acknowledgement']
}

// o: title, unit, series [{name, color, points [[x, y]], dash, step}], bands [[x0, x1]], limits [{y, label}],
//    events [{t, kind, text}], sync, height, xunit, digits, ymin, xrange
export function chart (o) {
  const sync = o.sync || new Sync()
  const series = o.series.map((s) => ({ ...s, points: s.points.filter((p) => p[1] !== null && Number.isFinite(p[1])) }))
  const H = o.height || 230; const L = 58; const R = 12; const T = 18; const B = 28
  const digits = o.digits === undefined ? 4 : o.digits; const xunit = o.xunit === undefined ? 's' : o.xunit
  const box = h('div', { class: 'cps-plot', tabindex: 0, role: 'img', 'aria-label': o.title })
  const tip = h('div', { class: 'cps-tip', hidden: true })
  const tableBox = h('div', { class: 'cps-ptable', hidden: true })
  const all = series.flatMap((s) => s.points)
  let W = 0; let X; let Y; let x0; let x1; let lineEl; let selEl; let dragFrom = null

  function draw () {
    W = box.clientWidth
    if (!W || !all.length) return
    const full = o.xrange || [Math.min(...all.map((p) => p[0])), Math.max(...all.map((p) => p[0]))];
    [x0, x1] = sync.range || full
    if (x1 <= x0) x1 = x0 + 1
    const shown = all.filter((p) => p[0] >= x0 && p[0] <= x1).map((p) => p[1]).concat((o.limits || []).map((l) => l.y))
    let y0 = Math.min(...(shown.length ? shown : [0])); let y1 = Math.max(...(shown.length ? shown : [1]))
    if (o.ymin !== undefined) y0 = Math.min(y0, o.ymin)
    const pad = (y1 - y0) * 0.08 || Math.abs(y1) * 0.01 || 0.5
    if (o.ymin === undefined) y0 -= pad
    y1 += pad
    X = (x) => L + (x - x0) / (x1 - x0) * (W - L - R)
    Y = (y) => T + (y1 - y) / (y1 - y0) * (H - T - B)
    const g = h('svg', { width: W, height: H, 'aria-hidden': 'true' })
    const id = 'c' + Math.random().toString(36).slice(2)
    const clip = document.createElementNS('http://www.w3.org/2000/svg', 'clipPath')
    clip.id = id
    clip.append(h('rect', { x: L, y: 0, width: Math.max(W - L - R, 1), height: H - B }))
    g.append(clip)
    for (const [a, b] of o.bands || []) {
      const l = X(Math.max(a, x0)); const r = X(Math.min(b, x1))
      if (r > l) g.append(h('rect', { x: l, y: T, width: r - l, height: H - T - B, class: 'band' }))
    }
    for (const v of ticks(y0, y1, 4)) g.append(h('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: 'grid' }), h('text', { x: L - 6, y: Y(v) + 4, 'text-anchor': 'end' }, String(v)))
    for (const v of ticks(x0, x1, W > 700 ? 10 : 5)) g.append(h('text', { x: X(v), y: H - B + 17, 'text-anchor': 'middle' }, v + (xunit ? ' ' + xunit : '')))
    for (const l of o.limits || []) {
      g.append(h('line', { x1: L, x2: W - R, y1: Y(l.y), y2: Y(l.y), class: 'limit' }))
      if (l.label) g.append(h('text', { x: W - R - 2, y: Y(l.y) - 4, 'text-anchor': 'end' }, l.label))
    }
    const plot = h('g', { 'clip-path': `url(#${id})` })
    for (const s of series) {
      let d = ''
      s.points.forEach((p, i) => {
        const a = X(p[0]).toFixed(1); const b = Y(p[1]).toFixed(1)
        d += i === 0 ? `M${a} ${b}` : s.step ? `H${a}V${b}` : `L${a} ${b}`
      })
      if (s.line !== false) plot.append(h('path', { d, fill: 'none', stroke: s.muted ? '#b0bec5' : s.color, 'stroke-width': s.muted ? 1.2 : s.wide ? 5 : 2, opacity: s.wide ? 0.55 : null, 'stroke-linejoin': 'round', 'stroke-dasharray': s.dash ? '5 4' : null }))
      if (s.dots) for (const p of s.points) plot.append(h('circle', { cx: X(p[0]), cy: Y(p[1]), r: 4, fill: p[2] || s.color, stroke: '#fff' }))
    }
    g.append(plot)
    for (const e of o.events || []) {
      if (e.t < x0 || e.t > x1 || e.kind === 'violation' || e.kind === 'attack') continue
      const [color] = EVENT[e.kind]
      g.append(h('line', { x1: X(e.t), x2: X(e.t), y1: T, y2: H - B, stroke: color, 'stroke-dasharray': '2 3' }),
        h('g', null, shape(e.kind, X(e.t), 9, color), h('title', null, `${num(e.t, 3)} s: ${e.text}`)))
    }
    g.append(h('line', { x1: L, x2: W - R, y1: H - B, y2: H - B, class: 'axis' }))
    selEl = h('rect', { y: T, height: H - T - B, class: 'select', width: 0 })
    lineEl = h('line', { y1: T, y2: H - B, class: 'cursor', visibility: 'hidden' })
    g.append(selEl, lineEl)
    box.querySelector('svg')?.remove()
    box.prepend(g)
    mark()
  }

  function mark () {
    if (!X) return
    const t = sync.cursor
    if (t === null || t < x0 || t > x1) { lineEl.setAttribute('visibility', 'hidden'); tip.hidden = true; return }
    const at = nearest(series.reduce((a, s) => (s.points.length > a.length ? s.points : a), []), t)
    if (!at) return
    const px = X(at[0])
    lineEl.setAttribute('x1', px); lineEl.setAttribute('x2', px); lineEl.setAttribute('visibility', 'visible')
    tip.replaceChildren(h('div', { class: 'x' }, num(at[0], 3) + (xunit ? ' ' + xunit : '')), ...series.filter((s) => !s.muted).map((s) => {
      const p = nearest(s.points, at[0])
      return h('div', null, h('i', { style: `background:${s.color}` }), h('b', null, p ? num(p[1], digits) : '–'), ' ' + (s.name || o.unit || ''))
    }))
    tip.hidden = false
    tip.style.left = Math.min(Math.max(px + 10, 0), W - tip.offsetWidth - 4) + 'px'
    if (px + 10 + tip.offsetWidth > W) tip.style.left = Math.max(px - tip.offsetWidth - 10, 0) + 'px'
  }

  const at = (ev) => x0 + (Math.min(Math.max(ev.clientX - box.getBoundingClientRect().left, L), W - R) - L) / (W - L - R) * (x1 - x0)
  box.addEventListener('pointerdown', (ev) => { if (ev.button === 0 && X && ev.pointerType !== 'touch') { dragFrom = at(ev); box.setPointerCapture(ev.pointerId) } })
  box.addEventListener('pointermove', (ev) => {
    if (!X) return
    const t = at(ev)
    sync.point(t)
    if (dragFrom !== null) { selEl.setAttribute('x', X(Math.min(t, dragFrom))); selEl.setAttribute('width', Math.abs(X(t) - X(dragFrom))) }
  })
  box.addEventListener('pointerup', (ev) => {
    if (dragFrom === null) return
    const t = at(ev); const from = dragFrom
    dragFrom = null
    selEl.setAttribute('width', 0)
    if (Math.abs(X(t) - X(from)) > 8) sync.zoom([Math.min(t, from), Math.max(t, from)])
  })
  box.addEventListener('pointercancel', () => { dragFrom = null; selEl?.setAttribute('width', 0) })
  box.addEventListener('pointerleave', () => sync.point(null))
  box.addEventListener('dblclick', () => sync.zoom(null))
  box.addEventListener('keydown', (ev) => {
    if (!X) return
    const step = (x1 - x0) / 50
    if (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft') { ev.preventDefault(); sync.point(Math.min(Math.max((sync.cursor ?? x0) + (ev.key === 'ArrowRight' ? step : -step), x0), x1)) }
    if (ev.key === 'Escape') { sync.point(null); sync.zoom(null) }
  })
  const button = h('button', {
    class: 'cps-mini', type: 'button', 'aria-expanded': 'false', onclick: () => {
      tableBox.hidden = !tableBox.hidden
      button.setAttribute('aria-expanded', String(!tableBox.hidden))
      if (tableBox.hidden) return
      const base = series.reduce((a, s) => (s.points.length > a.length ? s.points : a), [])
      const rows = base.filter((_, i) => i % Math.max(1, Math.ceil(base.length / 200)) === 0)
      tableBox.replaceChildren(h('table', { class: 'cps-tbl' }, h('tr', null, h('th', { class: 'r' }, o.xname || 'time (s)'), series.map((s) => h('th', { class: 'r' }, s.name || o.unit))),
        rows.map((r) => h('tr', null, h('td', { class: 'r' }, num(r[0], 3)), series.map((s) => h('td', { class: 'r' }, num((nearest(s.points, r[0]) || [])[1], digits)))))))
    }
  }, 'Table')
  const el = h('figure', { class: 'cps-fig' + (o.wide ? ' wide' : '') },
    h('figcaption', null, h('span', null, o.title, o.unit ? h('small', null, ` (${o.unit})`) : null), button),
    all.length ? box : h('div', { class: 'cps-empty' }, 'No data'), tableBox,
    h('div', { class: 'cps-legend' }, series.filter((s) => s.name && !s.muted && series.length > 1).map((s) => h('span', { class: 'cps-key' }, h('i', { style: `background:${s.color}` }), s.name)),
      series.some((s) => s.muted) ? h('span', { class: 'cps-key' }, h('i', { style: 'background:#b0bec5' }), 'others: ' + series.filter((s) => s.muted).map((s) => s.name).join(', ')) : null,
      (o.bands || []).length ? h('span', { class: 'cps-key' }, h('i', { class: 'band' }), 'attack') : null))
  box.append(tip)
  const member = { draw, mark }
  sync.members.add(member)
  const watch = new ResizeObserver(() => { if (box.clientWidth !== W) draw() })
  watch.observe(box)
  return el
}
