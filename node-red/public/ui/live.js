// Live page: the running experiment (or the last one). Run and bus are chosen per browser tab.
import { h, fill, num, api, mine, kpi, chip, table, section, empty, failed } from './core.js'
import { Sync } from './chart.js'
import { gridView } from './grid.js'
import { alarmPanel } from './alarms.js'
import { runCharts, profileChart } from './results.js'
import { responsePanel } from './dynamics.js'

export function mount (root) {
  let run = mine.get('live.run'); let bus = mine.get('live.bus'); let sig = ''; let timer = null; let alive = true
  let view = null; let shown = null; let busy = false; let sync = new Sync(); let alarmsAt = 0
  const head = h('div'); const alarms = alarmPanel(); const resp = responsePanel(); const respBox = section('Dynamic response', resp.el); respBox.hidden = true; const grid = h('div'); const prof = h('div'); const cmds = h('div'); const figs = h('div', { class: 'cps-figs' })
  const input = h('input', { type: 'number', min: 1, class: 'cps-tin', 'aria-label': 'Bus to plot', onchange: () => pick(Number(input.value)) })
  root.replaceChildren(section('Running experiment', head), respBox, section('Alarms', alarms.el), section('Grid now', grid, prof),
    section('Charts so far', h('div', { class: 'cps-bar' }, h('label', null, 'Voltage of bus ', input)), figs), section('Events and commands', h('div', { class: 'cps-runs' }, cmds)))
  const pick = (b) => { if (!b) return; bus = b; mine.set('live.bus', b); sig = ''; tick() }

  async function tick () {
    if (busy || !alive) return
    busy = true
    try {
      const job = mine.get('live.job')         // started in this tab; its run gets a name a moment later
      if (job) {
        const j = (await api('/api/jobs')).find((x) => x.id === job)
        if (j && j.run_id) { run = j.run_id; mine.set('live.run', run) }
        if (!j || j.run_id || !['queued', 'running'].includes(j.status)) mine.set('live.job', null)
      }
      const q = new URLSearchParams(); if (run) q.set('run', run); if (bus) q.set('bus', bus)
      const { live: L, active } = await api('/api/live?' + q)
      if (!alive) return
      if (!L || L.starting) { head.replaceChildren(empty(L ? 'Starting ' + L.run_id + ' …' : 'No experiment yet. Queue one on the Experiments page.')); return }
      if (run && active.length && !active.includes(run)) { run = null; mine.set('live.run', null) }
      const now = [L.run_id, L.t, L.sets, L.bus, L.done, active.join()].join('|')
      if (now === sig) return
      sig = now
      if (shown !== L.run_id) {
        sync = new Sync(); view = null; alarmsAt = 0; resp.reset()
        try {
          const meta = (await api('/api/runs/' + L.run_id + '/setup'))
          const drawing = await api('/api/grids/' + meta.grid + '/drawing')
          view = gridView(drawing, { ...L, pmus: meta.pmus }, pick); view.meta = meta
          grid.replaceChildren(view.el); shown = L.run_id
        } catch (e) { grid.replaceChildren(failed(e)) }
      }
      draw(L, active)
      if (Date.now() - alarmsAt > 1500 || L.done) { alarmsAt = Date.now(); alarms.load(L.run_id) }
    } catch (e) { head.replaceChildren(failed(e)) } finally { busy = false }
  }

  function draw (L, active) {
    const last = L.last || {}; const top = L.truth_max[L.truth_max.length - 1]; const f = L.freq && L.freq[L.freq.length - 1]
    if (document.activeElement !== input) input.value = L.bus
    fill(head, active.length > 1 ? h('div', { class: 'cps-tags' }, active.map((id) => h('button', { class: 'cps-runbtn' + (id === L.run_id ? ' sel' : ''), type: 'button', onclick: () => { run = id; mine.set('live.run', id); bus = null; mine.set('live.bus', null); sig = ''; tick() } }, id))) : '',
      h('div', { class: 'cps-title' }, L.name, ' ', h('span', { class: 'sub' }, `${L.grid} · ${L.run_id} `), L.done ? chip('finished', 'ok') : chip('running', 'run')),
      h('div', { class: 'cps-progress' }, h('div', { style: `width:${Math.min(100, 100 * L.t / L.duration).toFixed(1)}%` })),
      h('div', { class: 'cps-tags' }, [L.mode === 'dynamic' ? 'dynamic simulation' : 'quasi-steady state', 'attack ' + L.attack, 'event ' + L.event].map((t) => chip(t, 'tag'))),
      h('div', { class: 'cps-kpis' }, kpi('Simulated time', `${num(L.t)} / ${num(L.duration, 0)} s`),
        kpi('Highest true voltage', top ? `${num(top[1], 3)} pu (bus ${top[2]})` : '–', top && (top[1] > L.vmax || top[1] < L.vmin) ? 'bad' : 'good'),
        kpi('Highest voltage seen', last.max_v ? `${num(last.max_v, 3)} pu (bus ${last.max_bus})` : '–', last.viol ? 'warn' : ''),
        kpi('Bad data alarms', `${L.alarms} of ${L.sets} sets`, L.alarms ? 'warn' : 'good'), kpi('J / threshold', `${num(last.J, 1)} / ${num(last.thr, 1)}`, last.alarm ? 'bad' : ''),
        kpi('PMUs received', last.complete !== undefined ? num(100 * last.complete, 0) + '%' : '–', last.complete < 1 ? 'warn' : 'good'),
        kpi('Commands issued / applied', `${L.commands.filter((c) => c.issued_t != null).length} / ${L.commands.filter((c) => c.applied_t != null).length}`),
        f ? kpi('System frequency', num(f[1], 3) + ' Hz') : null))
    const p = L.profile
    if (p && p.true) {
      if (view) view.update({ ...p, attacked: view.meta.attacks.filter((x) => p.t >= x.window_s[0] && p.t < x.window_s[1]).flatMap((x) => x.compromised_pmus || []), linesOut: view.meta.lines_out.filter((l) => p.t >= l.t) })
      prof.replaceChildren(profileChart(p, L.vmin, L.vmax))
    }
    const events = L.events.map((e) => ({ t: e.applied_t, kind: 'event', text: e.reason.replace('event: ', '') })).concat(L.commands.filter((c) => c.applied_t != null).map((c) => ({ t: c.applied_t, kind: 'command', text: `generator ${c.gen_bus} set to ${c.vset} pu` })))
    if (!figs.matches(':hover') || L.done || !figs.childNodes.length) { sync.members = new Set([...sync.members].filter((m) => m.keep)); figs.replaceChildren(...runCharts(L, sync, events, [0, L.duration])) }
    respBox.hidden = !L.dynamics
    if (L.dynamics && (!resp.el.matches(':hover') || L.done || !resp.el.childNodes.length)) resp.show(L.dynamics, { sync, events, xrange: [0, L.duration], bands: L.attack_windows || [] })
    cmds.replaceChildren(table([{ label: 'Kind', get: (r) => r.kind }, { label: 'Generator', right: true, get: (r) => r.gen_bus }, { label: 'Setpoint (pu)', right: true, get: (r) => r.vset }, { label: 'Issued (s)', right: true, get: (r) => r.issued_t == null ? '' : num(r.issued_t, 3) },
      { label: 'Delivered (s)', right: true, get: (r) => r.delivered_t == null ? '' : num(r.delivered_t, 3) }, { label: 'Applied (s)', right: true, get: (r) => r.applied_t == null ? 'pending' : num(r.applied_t, 2) }, { label: 'Reason', get: (r) => r.reason }],
    L.events.map((e) => ({ ...e, kind: 'event' })).concat(L.commands.map((c) => ({ ...c, kind: 'command' }))), 'No events or commands yet'))
  }
  tick(); timer = setInterval(tick, 1000)
  return () => { alive = false; clearInterval(timer) }
}
