// How the grid responds in a dynamic simulation: rotor angles, speeds, power and the bus voltages
// that move most. Up to four curves have a colour, chosen with the buttons; the others stay grey.
import { h, fill, num, kpi, SERIES } from './core.js'
import { chart } from './chart.js'

export function verdict (D) {
  const m = D.measures; const at = (t) => ` at ${num(t, 2)} s`
  return h('div', { class: 'cps-kpis' },
    m.in_step ? kpi('Generators', 'in step', 'good', 'No machine moved more than 180 degrees away from the others') : kpi('Generators, first at ' + num(m.lost_t, 2) + ' s', 'out of step', 'bad', 'A machine moved more than 180 degrees away from the others: synchronism is lost'),
    kpi('Largest rotor angle' + at(m.angle_max_t), num(m.angle_max, 0) + '°', m.angle_max > 180 ? 'bad' : m.angle_max > 120 ? 'warn' : 'good', 'Against the centre of inertia'),
    kpi('Lowest frequency' + at(m.f_low_t), num(m.f_low, 2) + ' Hz', Math.abs(m.f_low - D.nominal_hz) > 1 ? 'bad' : Math.abs(m.f_low - D.nominal_hz) > 0.3 ? 'warn' : 'good'),
    kpi('Fastest change of frequency', num(m.rocof, 2) + ' Hz/s', Math.abs(m.rocof) > 1 ? 'warn' : '', 'Measured over 0.1 s. It grows when inertia falls.'),
    kpi(`Lowest voltage (bus ${m.v_low_bus})` + at(m.v_low_t), num(m.v_low, 3) + ' pu', m.v_low < D.vmin ? 'warn' : 'good'),
    kpi(`Highest voltage (bus ${m.v_high_bus})` + at(m.v_high_t), num(m.v_high, 3) + ' pu', m.v_high > D.vmax ? 'warn' : 'good'),
    kpi('Voltages within the limits for good', m.v_outside_s === 0 ? 'always' : m.v_settled_t === null ? 'not yet' : 'from ' + num(m.v_settled_t, 2) + ' s', m.v_settled_t === null ? 'bad' : 'good', `${num(m.v_outside_s, 2)} s outside in all`))
}

// chosen: names of the generators in colour (kept by the caller, so it survives a redraw)
export function responseCharts (D, base, chosen, redraw) {
  if (!chosen.length) {
    const swing = (g) => { const v = g.angle.map((p) => p[1]).filter((x) => x !== null); return Math.max(...v) - Math.min(...v) }
    chosen.push(...[...D.generators].filter((g) => g.angle.some((p) => p[1] !== null)).sort((a, b) => swing(b) - swing(a)).slice(0, 4).map((g) => g.name))
  }
  const color = (name) => SERIES[chosen.indexOf(name)]
  const lines = (key) => {
    const rest = D.generators.filter((g) => !chosen.includes(g.name)); const top = chosen.map((n) => D.generators.find((g) => g.name === n)).filter(Boolean)
    return [...rest.map((g) => ({ name: g.name, muted: true, points: g[key] })), ...top.map((g) => ({ name: g.name, color: color(g.name), points: g[key] }))]
  }
  const pick = h('div', { class: 'cps-tags', role: 'group', 'aria-label': 'Generators in colour' }, h('span', { class: 'sub' }, `In colour (up to 4)${D.shown < D.machines ? `; ${D.shown} of ${D.machines} machines, those that move most` : ''}: `),
    D.generators.map((g) => { const on = chosen.includes(g.name); return h('button', { class: 'cps-pickgen' + (on ? ' on' : ''), type: 'button', 'aria-pressed': String(on), disabled: !on && chosen.length >= 4, style: on ? `border-color:${color(g.name)}` : null, onclick: () => { on ? chosen.splice(chosen.indexOf(g.name), 1) : chosen.push(g.name); if (!chosen.length) chosen.push(g.name); redraw() } }, on ? h('i', { style: `background:${color(g.name)}` }) : null, g.name) }))
  const limits = [{ y: D.vmax, label: 'upper limit' }, { y: D.vmin, label: 'lower limit' }]
  const last = D.buses.map((b, i) => (i < 4 ? { name: 'bus ' + b.bus, color: SERIES[i], points: b.v } : { name: 'bus ' + b.bus, muted: true, points: b.v }))
  return [pick, h('div', { class: 'cps-figs cps-two' },
    chart({ ...base, title: 'Rotor angle against the centre of inertia', unit: 'degrees', digits: 1, height: 260, series: lines('angle') }),
    chart({ ...base, title: `Rotor speed (${D.nominal_hz} Hz = 1 pu)`, unit: 'Hz', digits: 3, height: 260, series: [...lines('speed'), { name: 'system frequency', color: '#263238', dash: true, points: D.coi }] }),
    chart({ ...base, title: 'Voltage of the buses that move most', unit: 'pu', digits: 3, height: 260, limits, series: [...last.filter((s) => s.muted), ...last.filter((s) => !s.muted)] }),
    chart({ ...base, title: 'Electrical power of the generators', unit: 'pu on the system base', digits: 2, height: 260, series: lines('power') }))]
}

// a panel that keeps the choice of generators while its data are renewed
export function responsePanel () {
  const el = h('div'); const chosen = []; let last = null
  const show = (D, base) => { last = [D, base]; const y = window.scrollY; if (base.sync) for (const m of mineOnly) base.sync.members.delete(m); const before = new Set(base.sync ? base.sync.members : []); fill(el, verdict(D), responseCharts(D, base, chosen, () => show(...last))); mineOnly = [...(base.sync ? base.sync.members : [])].filter((m) => !before.has(m)); mineOnly.forEach((m) => { m.keep = true }); if (window.scrollY !== y) window.scrollTo(0, y) }
  let mineOnly = []
  return { el, show, reset: () => { chosen.length = 0; mineOnly = []; el.replaceChildren() } }
}
