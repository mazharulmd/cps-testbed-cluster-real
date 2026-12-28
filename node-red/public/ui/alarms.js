// Operator alarm panel, in the style of a SCADA alarm list.
import { h, icon, num, api, table, failed } from './core.js'

export function alarmPanel () {
  const el = h('div', { class: 'cps-alarms' }); let run = null; let data = null; let all = false; let last = ''
  async function ack (ids) {
    try { await api(`/api/runs/${run}/alarms/ack`, 'POST', { ids }); await load(run) } catch (e) { el.prepend(failed(e)) }
  }
  function draw () {
    const now = data.running
    const rank = ['critical', 'high', 'medium', 'low']
    const list = data.alarms.filter((a) => all || !a.acknowledged).sort((a, b) => rank.indexOf(a.severity) - rank.indexOf(b.severity) || a.t - b.t)
    const open = data.alarms.filter((a) => !a.acknowledged)
    const count = rank.map((s) => [s, open.filter((a) => a.severity === s).length])
    el.replaceChildren(h('div', { class: 'cps-bar' },
      count.map(([s, n]) => h('span', { class: 'cps-sev ' + s + (n ? '' : ' none') }, icon(s), ` ${n} ${s}`)), h('span', { class: 'grow' }),
      h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: all, onchange: (e) => { all = e.target.checked; draw() } }), ' show acknowledged'),
      h('button', { class: 'cps-mini', type: 'button', disabled: !open.length, onclick: () => ack(open.map((a) => a.id)) }, 'Acknowledge all')),
    h('div', { class: 'cps-alist' }, table([
      { label: 'Severity', get: (a) => h('span', { class: 'cps-sev ' + a.severity }, icon(a.severity), ' ' + a.severity) },
      { label: 'Alarm', get: (a) => a.text + (a.value !== null ? ` (worst ${num(a.value, 3)} pu)` : '') },
      { label: 'Raised (s)', right: true, get: (a) => num(a.t, 2) },
      { label: 'Cleared (s)', right: true, get: (a) => a.end === null ? (now ? h('b', null, 'active') : 'at the end') : num(a.end, 2) },
      { label: '', get: (a) => a.acknowledged ? 'acknowledged' : h('button', { class: 'cps-mini', type: 'button', onclick: () => ack([a.id]) }, 'Acknowledge') }
    ], list.slice(0, 200), open.length || !data.alarms.length ? 'No alarms' : 'All alarms are acknowledged')),
    h('div', { class: 'cps-line sub' }, 'Raised only from what the control center knows. Critical: more than 0.03 pu outside the limits.',
      list.length > 200 ? ` Showing 200 of ${list.length}.` : ''))
  }
  async function load (id) {
    run = id
    try {
      const d = await api(`/api/runs/${id}/alarms`)
      if (run !== id) return
      const sig = JSON.stringify(d.alarms) + d.running + id
      if (sig === last) return
      last = sig; data = d; draw()
    } catch (e) { last = ''; el.replaceChildren(failed(e)) }
  }
  return { el, load }
}
