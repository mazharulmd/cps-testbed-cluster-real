// Shared pieces of the dashboard views: DOM building, API access, per-user settings.
// Text from the API always goes in as text nodes, never as HTML: run and grid names come from
// uploaded files.

export function h (tag, attrs, ...children) {
  const svg = /^(svg|g|line|path|rect|circle|text|title|polyline)$/.test(tag)
  const el = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag)
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v)
    else if (k === 'value' || k === 'checked' || k === 'disabled') el[k] = v
    else el.setAttribute(k, v === true ? '' : v)
  }
  for (const c of children.flat(Infinity)) if (c !== null && c !== undefined && c !== false) el.append(c)
  return el
}

// replace what is in an element; arrays are flattened and empty values left out, as in h()
export const fill = (el, ...children) => el.replaceChildren(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false))

export const num = (v, d = 2) => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v))) ? '–' : String(Number(Number(v).toFixed(d)))

// requests go through Node-RED (/cps/api/...), which adds the API login
const BASE = '/cps'
export const url = (path) => BASE + path
export async function api (path, method = 'GET', body) {
  const r = await fetch(url(path), {
    method, headers: { 'X-CPS': '1', ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body)
  })
  const data = await r.json().catch(() => null)
  if (!r.ok) {
    const d = data && data.detail
    throw new Error(typeof d === 'string' ? d : Array.isArray(d) ? d.map((x) => x.msg).join('; ') : `request failed (${r.status})`)
  }
  return data
}

// what this browser tab looks at; other users are not affected
export const mine = {
  get (k) { try { return JSON.parse(sessionStorage.getItem('cps.' + k)) } catch (e) { return null } },
  set (k, v) { try { sessionStorage.setItem('cps.' + k, JSON.stringify(v)) } catch (e) { /* private mode */ } }
}

export const COLOR = { true: '#257de0', est: '#f47230', c3: '#00b894', c4: '#f2a600', violet: '#6a4ce2', limit: '#546e7a' }
export const SERIES = ['#257de0', '#f47230', '#00b894', '#f2a600']      // runs in a comparison, in this order

// small drawn symbols, so they look the same whatever fonts a computer has
const SHAPE = {
  event: 'M1 3H13L7 13Z', attack: 'M7 1L13 13H1ZM6.2 5H7.8V9H6.2ZM6.2 10.2H7.8V11.8H6.2Z', violation: 'M2 2H12V12H2Z', alarm: 'M7 2A5 5 0 1 0 7 12A5 5 0 1 0 7 2Z',
  command: 'M7 1L13 7L7 13L1 7Z', recovery: 'M1 7.5L3 5.5L5.8 8.3L11.5 2.5L13 4.2L5.8 12Z', unacknowledged: 'M7 1L13 7L7 13L1 7ZM7 4L4 7L7 10L10 7Z',
  critical: 'M4.5 1H9.5L13 4.5V9.5L9.5 13H4.5L1 9.5V4.5Z', high: 'M7 1L13 13H1Z', medium: 'M7 1L13 7L7 13L1 7Z', low: 'M7 3A4 4 0 1 0 7 11A4 4 0 1 0 7 3Z'
}
export const shape = (kind, x, y, color) => h('path', { d: SHAPE[kind], 'fill-rule': 'evenodd', fill: color, transform: `translate(${x - 7} ${y - 7})` })
export const icon = (kind, color) => h('svg', { width: 12, height: 12, viewBox: '0 0 14 14', 'aria-hidden': 'true', class: 'cps-ic' }, h('path', { d: SHAPE[kind], 'fill-rule': 'evenodd', fill: color || 'currentColor' }))

export const kpi = (label, value, kind, hint) => h('div', { class: 'cps-kpi ' + (kind || ''), title: hint }, h('div', { class: 'v' }, value), h('div', { class: 'l' }, label))
export const chip = (text, kind) => h('span', { class: 'cps-chip ' + (kind || '') }, text)
export const section = (title, ...body) => h('section', { class: 'cps-card' }, h('h2', { class: 'cps-h' }, title), ...body)
export const empty = (text) => h('div', { class: 'cps-empty' }, text)
export const failed = (e) => h('div', { class: 'cps-err', role: 'alert' }, e.message || String(e))

export function table (cols, rows, none) {
  if (!rows.length) return empty(none || 'Nothing yet')
  return h('div', { class: 'cps-scroll' }, h('table', { class: 'cps-tbl' },
    h('thead', null, h('tr', null, cols.map((c) => h('th', { class: c.right ? 'r' : '' }, c.label)))),
    h('tbody', null, rows.map((r) => h('tr', null, cols.map((c) => {
      const v = c.get(r)
      return h('td', { class: c.right ? 'r' : '' }, v === null || v === undefined ? '' : v)
    }))))))
}
