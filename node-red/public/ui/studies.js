// Batch studies: averages with 95 % confidence intervals.
import { h, num, api, chip, table, section, empty, failed } from './core.js'

export function studies () {
  const list = h('div'); const detail = h('div'); let open = null; let sig = ''; let measure = null
  const el = section('Batch studies', list, detail)
  function plot (s, key) {
    const rows = s.rows.filter((r) => r.measures[key].mean !== null)
    if (!rows.length) return empty('No finished runs with this measure yet')
    const W = 760; const H = 30 * rows.length + 40; const L = 130; const R = 110
    const lo = Math.min(...rows.map((r) => r.measures[key].mean - (r.measures[key].ci || 0))); const hi = Math.max(...rows.map((r) => r.measures[key].mean + (r.measures[key].ci || 0)))
    const pad = (hi - lo) * 0.05 || Math.abs(hi) * 0.05 || 1; const a = lo >= 0 && lo < (hi - lo) ? 0 : lo - pad; const b = hi + pad
    const X = (v) => L + (v - a) / (b - a) * (W - L - R)
    const g = h('svg', { viewBox: `0 0 ${W} ${H}`, class: 'cps-ciplot', role: 'img', 'aria-label': s.labels[key] + ' by value; the table below has the same numbers' })
    for (const v of [a, (a + b) / 2, b]) g.append(h('line', { x1: X(v), x2: X(v), y1: 6, y2: H - 28, class: 'grid' }), h('text', { x: X(v), y: H - 10, 'text-anchor': 'middle' }, num(v, 4)))
    rows.forEach((r, i) => {
      const m = r.measures[key]; const y = 20 + 30 * i
      g.append(h('text', { x: L - 12, y: y + 4, 'text-anchor': 'end' }, r.value === null ? 'all runs' : String(r.value)))
      if (m.ci) g.append(h('line', { x1: X(m.mean - m.ci), x2: X(m.mean + m.ci), y1: y, y2: y, class: 'ci' }))
      g.append(h('circle', { cx: X(m.mean), cy: y, r: 5, class: 'mean' }), h('text', { x: X(m.mean + (m.ci || 0)) + 10, y: y + 4 }, num(m.mean, 4) + (m.ci ? ' ± ' + num(m.ci, 4) : '')))
    })
    return g
  }
  async function show (id) {
    open = id
    try {
      const s = await api('/api/studies/' + id)
      if (open !== id) return
      const has = Object.keys(s.labels).filter((k) => s.rows.some((r) => r.measures[k].n))
      if (!has.includes(measure)) measure = has[0]
      const cell = (m) => m.n ? num(m.mean, 5) + (m.ci !== null ? ' ± ' + num(m.ci, 5) : '') : '–'
      const pick = h('select', { 'aria-label': 'Measure', onchange: () => { measure = pick.value; draw() } }, has.map((k) => h('option', { value: k }, s.labels[k])))
      const box = h('div'); const draw = () => box.replaceChildren(measure ? plot(s, measure) : empty('No finished runs yet'))
      if (measure) pick.value = measure
      draw()
      detail.replaceChildren(h('h3', null, s.name + (s.setting ? ` – ${s.setting}` : '')), h('div', { class: 'cps-bar' }, h('label', null, 'Show ', pick), h('span', { class: 'sub' }, 'Dot: mean. Bar: 95 % confidence interval of the mean.')), box,
        table([{ label: s.setting || 'Study', get: (r) => r.value === null ? 'all runs' : String(r.value) }, { label: 'Runs', right: true, get: (r) => `${r.done} of ${r.runs}${r.failed ? `, ${r.failed} failed` : ''}` },
          ...has.map((k) => ({ label: s.labels[k], right: true, get: (r) => cell(r.measures[k]) + (r.measures[k].n && r.measures[k].n < r.done ? ` (${r.measures[k].n} of ${r.done} runs)` : '') }))], s.rows))
    } catch (e) { detail.replaceChildren(failed(e)) }
  }
  async function refresh () {
    let data
    try { data = await api('/api/studies') } catch (e) { return }
    if (JSON.stringify(data) === sig) return
    sig = JSON.stringify(data); el.hidden = !data.length
    const act = (id, m, path = '') => async () => { if (m === 'DELETE' && !window.confirm('Delete the table of this study? Its runs stay.')) return; try { await api('/api/studies/' + id + path, m); if (m === 'DELETE') { open = null; detail.replaceChildren() } sig = ''; refresh() } catch (e) { detail.prepend(failed(e)) } }
    list.replaceChildren(table([{ label: 'Study', get: (s) => h('button', { class: 'cps-open' + (s.id === open ? ' sel' : ''), type: 'button', onclick: () => { show(s.id); sig = ''; refresh() } }, h('b', null, s.name)) }, { label: 'Varied', get: (s) => s.setting ? `${s.setting}: ${s.values.join(', ')}` : 'random seed only' },
      { label: 'Runs', right: true, get: (s) => `${s.done} of ${s.runs}` }, { label: 'State', get: (s) => s.open ? chip(`${s.open} to go`, 'run') : chip('finished', 'ok') },
      { label: '', get: (s) => s.open ? h('button', { class: 'cps-mini danger', type: 'button', onclick: act(s.id, 'POST', '/cancel') }, 'Cancel') : h('button', { class: 'cps-mini', type: 'button', onclick: act(s.id, 'DELETE') }, 'Delete') }], data))
    if (open) show(open)
  }
  el.hidden = true
  return { el, refresh }
}
