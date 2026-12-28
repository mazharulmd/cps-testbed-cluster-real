// Health of the server and the testbed's services, and storage used by results.
import { h, num, api, kpi, chip, section, failed } from './core.js'

export function mount (root) {
  let alive = true; let days = 30; const box = h('div'); const note = h('span', { class: 'sub', role: 'status' }); const gb = (b) => num(b / 1e9, 1)
  const clean = async () => {
    try {
      const plan = await api('/api/storage/cleanup', 'POST', { older_than_days: days })
      if (!plan.runs) { note.textContent = 'No such runs'; return }
      if (!window.confirm(`Delete ${plan.runs} runs (${plan.mb} MB) older than ${days} days? Runs with a tag or a note stay. This cannot be undone.`)) return
      const r = await api('/api/storage/cleanup', 'POST', { older_than_days: days, delete: true }); note.textContent = `${r.runs} runs deleted, ${r.mb} MB freed`; tick()
    } catch (e) { note.textContent = e.message }
  }
  root.replaceChildren(section('System health', box), section('Stored results', h('div', { class: 'cps-bar' }, h('label', null, 'Delete runs without tag or note older than ', h('input', { type: 'number', class: 'cps-tin', min: 0, value: days, oninput: (e) => { days = Number(e.target.value) } }), ' days '),
    h('button', { class: 'cps-mini danger', type: 'button', onclick: clean }, 'Delete old runs'), note), h('div', { class: 'cps-line sub' }, 'Nothing is deleted automatically. Give a run a tag on the Results page to keep it.')))
  async function tick () {
    try {
      const d = await api('/api/health')
      if (!alive) return
      const level = (p) => (p > 90 ? 'bad' : p > 75 ? 'warn' : 'good'); const mem = 100 * d.memory.used / d.memory.total; const disk = 100 * d.disk.used / d.disk.total
      box.replaceChildren(...(d.access.warning ? [h('div', { class: 'cps-warnbox', role: 'alert' }, d.access.warning)] : []), h('div', { class: 'cps-kpis' }, kpi('Processor use', d.cpu_pct === null ? '…' : num(d.cpu_pct, 0) + ' %', d.cpu_pct === null ? '' : level(d.cpu_pct)), kpi(`Load average (${d.cores} cores)`, num(d.load, 1), level(100 * d.load / d.cores)),
        kpi('Memory', `${gb(d.memory.used)} of ${gb(d.memory.total)} GB`, level(mem)), kpi('Disk', `${gb(d.disk.free)} GB free of ${gb(d.disk.total)}`, level(disk)), kpi('Stored runs', `${d.runs.count} (${num(d.runs.mb / 1000, 2)} GB)`)),
      h('div', { class: 'cps-tags' }, d.services.map((s) => chip(`${s.name}: ${s.state}`, s.state === 'active' ? 'ok' : s.state === 'unknown' ? '' : 'bad'))), h('div', { class: 'cps-line sub' }, d.version.commit ? `Testbed version ${d.version.commit.slice(0, 10)}${d.version.modified ? ' with local changes' : ''}` : 'Testbed version unknown'))
    } catch (e) { box.replaceChildren(failed(e)) }
  }
  tick(); const timer = setInterval(tick, 5000)
  return () => { alive = false; clearInterval(timer) }
}
