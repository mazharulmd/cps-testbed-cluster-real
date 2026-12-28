// Event timeline: what happened, on one strip with the same time axis as the charts, and as a list.
import { h, icon, num, shape, table } from './core.js'
import { EVENT, ticks } from './chart.js'

const LANES = [['event', 'Grid events'], ['attack', 'Attacks'], ['violation', 'Outside limits'], ['alarm', 'First alarms'], ['command', 'Commands']]

export function timeline (items, duration, sync, list = true) {
  const box = h('div', { class: 'cps-strip' })
  const L = 110; const R = 12; const rowH = 24
  const lanes = LANES.map(([kind, label]) => [label, items.filter((e) => e.kind === kind || (kind === 'command' && ['recovery', 'unacknowledged'].includes(e.kind)))])
    .filter(([, rows]) => rows.length)
  let cursor = null; let W = 0; let X
  function draw () {
    W = box.clientWidth
    if (!W) return
    const [x0, x1] = sync.range || [0, duration]
    X = (t) => L + (t - x0) / (x1 - x0) * (W - L - R)
    const H = lanes.length * rowH + 24
    const g = h('svg', { width: W, height: H, role: 'img', 'aria-label': 'Event timeline; the list below has the same content' })
    lanes.forEach(([label, rows], i) => {
      const y = i * rowH
      g.append(h('text', { x: L - 8, y: y + 16, 'text-anchor': 'end' }, label), h('line', { x1: L, x2: W - R, y1: y + rowH, y2: y + rowH, class: 'grid' }))
      for (const e of rows) {
        const [color] = EVENT[e.kind]
        const title = h('title', null, `${num(e.t, 3)} s: ${e.text}`)
        if (e.kind === 'attack' || e.kind === 'violation') {
          const a = Math.max(X(e.t), L); const b = Math.min(X(e.end ?? x1), W - R)
          if (b > a) g.append(h('rect', { x: a, y: y + 5, width: Math.max(b - a, 3), height: rowH - 10, rx: 4, fill: color }, title))
        } else if (e.t >= x0 && e.t <= x1) g.append(h('g', null, shape(e.kind, X(e.t), y + 12, color), title))
      }
    })
    for (const v of ticks(x0, x1, W > 700 ? 10 : 5)) g.append(h('text', { x: X(v), y: H - 6, 'text-anchor': 'middle' }, v + ' s'))
    cursor = h('line', { y1: 0, y2: H - 20, class: 'cursor', visibility: 'hidden' })
    g.append(cursor)
    box.replaceChildren(g)
  }
  function mark () {
    if (!cursor) return
    const [x0, x1] = sync.range || [0, duration]
    const on = sync.cursor !== null && sync.cursor >= x0 && sync.cursor <= x1
    cursor.setAttribute('visibility', on ? 'visible' : 'hidden')
    if (on) { cursor.setAttribute('x1', X(sync.cursor)); cursor.setAttribute('x2', X(sync.cursor)) }
  }
  sync.members.add({ draw, mark })
  new ResizeObserver(() => { if (box.clientWidth !== W) draw() }).observe(box)
  if (!items.length) return h('div', { class: 'cps-empty' }, 'No events, attacks or commands')
  return h('div', null, box, list
    ? h('details', { class: 'cps-det', open: items.length <= 12 }, h('summary', null, `All ${items.length} entries`), table([
      { label: 'Time (s)', right: true, get: (e) => num(e.t, 3) + (e.end !== null && e.end !== undefined ? ' – ' + num(e.end, 3) : '') },
      { label: 'What', get: (e) => h('span', { style: `color:${EVENT[e.kind][0]};font-weight:600;white-space:nowrap` }, icon(e.kind), ' ', EVENT[e.kind][1]) },
      { label: 'Details', get: (e) => e.text }], items))
    : null)
}
