// Experiment queue: what waits, runs and has finished; waiting and running ones can be cancelled.
import { h, api, chip, table, failed } from './core.js'

const KIND = { queued: 'q', running: 'run', done: 'ok', failed: 'bad', cancelled: '' }

export function mount (root) {
  let sig = ''; let alive = true
  const box = h('div'); root.replaceChildren(box)
  const time = (j) => j.started ? Math.round((j.finished || Date.now() / 1000) - j.started) + ' s' : ''
  async function cancel (j) {
    if (j.status === 'running' && !window.confirm(`Stop the running experiment "${j.request.name}"? Its results are lost.`)) return
    try { await api(`/api/jobs/${j.id}/cancel`, 'POST'); sig = ''; await tick() } catch (e) { box.prepend(failed(e)) }
  }
  async function tick () {
    try {
      const jobs = await api('/api/jobs')
      if (!alive) return
      const s = JSON.stringify(jobs) + (jobs.some((j) => j.status === 'running') ? Date.now() : '')
      if (s === sig) return
      sig = s
      box.replaceChildren(table([
        { label: 'Experiment', get: (j) => [h('b', null, j.request.name), h('div', { class: 'sub' }, `${j.source || 'form'} · ${new Date(j.submitted * 1000).toLocaleTimeString('en-GB')}`)] },
        { label: 'Grid', get: (j) => j.grid }, { label: 'Attack', get: (j) => [j.request.attack, ...(j.request.also_attack || []).map((a) => a.type)].join(' + ') },
        { label: 'MPI ranks', right: true, get: (j) => j.request.solver === 'gridpack' ? j.request.mpi_np : 'builtin' },
        { label: 'Status', get: (j) => [chip(j.status, KIND[j.status]), j.waiting ? h('div', { class: 'sub' }, 'waiting ' + j.waiting) : null] }, { label: 'Time', right: true, get: time },
        { label: 'Log', get: (j) => ['running', 'failed'].includes(j.status) ? h('pre', { class: 'cps-log' }, (j.log_tail || '').trim().split('\n').slice(-4).join('\n')) : j.run_id || '' },
        { label: '', get: (j) => ['queued', 'running'].includes(j.status) ? h('button', { class: 'cps-mini danger', type: 'button', onclick: () => cancel(j) }, 'Cancel') : null }
      ], jobs, 'No experiments yet: use the form or upload a scenario file above.'))
    } catch (e) { sig = ''; box.replaceChildren(failed(e)) }
  }
  tick(); const timer = setInterval(tick, 2000)
  return () => { alive = false; clearInterval(timer) }
}
