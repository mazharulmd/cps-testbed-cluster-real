// Guide page: for somebody who sees the testbed for the first time.
import { h, fill, api, mine, failed, section } from './core.js'
import { start as send } from './scenario.js'

const page = (to, text) => h('a', { class: 'cps-mini', href: '/dashboard/' + to }, text)
const PARTS = [
  ['GridPACK', 'The power grid', 'Computes voltages, power, generator speeds and angles, like the real grid would show them.'],
  ['PMUs', 'The sensors', 'Phasor measurement units report voltage and current 30 times a second, all at the same instant.'],
  ['NS-3', 'The network', 'Carries the measurements and commands as packets. They can be late, lost, or changed by an attacker.'],
  ['Control Center', 'The operator', 'Works out the state of the grid from the measurements, looks for bad data, and corrects voltages.']]
const TABS = [
  ['experiments', 'Experiments', 'Choose a ready-made scenario or fill in the form, then start it.'],
  ['builder', 'Builder', 'Put an experiment together from blocks: grid, events, attacks, network.'],
  ['live', 'Live', 'Watch the running experiment: rotor angles, frequency, voltages, alarms, the grid drawing.'],
  ['inside', 'Inside', 'See how the parts of the testbed exchange data while an experiment runs.'],
  ['results', 'Results', 'Everything about finished experiments: charts, time line, comparison, reports, downloads.'],
  ['pmus', 'PMU Monitor', 'Look at PMU data streams: simulated, from software, or recorded.'],
  ['cluster', 'Cluster', 'The computers the simulations run on, their health and storage.'],
  ['console', 'IEEE 14 Console', 'The older page for the small IEEE 14 grid. New users do not need it.']]
const LOOK = [
  ['Short circuit (bus fault)', 'grid', 'The wires at a bus touch; the voltage there drops to zero until protection clears the fault.', 'Rotor angles swing. If they settle, the grid is stable. If one passes 180° the machines are out of step.', 'Short circuit'],
  ['Generator trip', 'grid', 'A power plant disconnects suddenly.', 'The frequency falls, governors stop the fall, and it settles below 60 Hz.', 'Loss of a power plant'],
  ['Voltage regulator fault', 'grid', 'A generator holds a wrong voltage.', 'The voltage rises over seconds; the control center sends commands to correct it.', 'Voltage regulator fault'],
  ['Line trip', 'grid', 'A line opens and its power takes other ways.', 'Small swings, and changed voltages near the line.', 'Hidden line outage'],
  ['False data injection (FDI)', 'attack', 'The attacker changes measurements on their way.', 'The estimated voltage (orange) leaves the true one (blue). Did an alarm come?', 'Stealthy attack hides a fault'],
  ['Delay', 'attack', 'Measurements arrive too late to be used.', 'Gaps in the estimate: the control center is blind and holds its commands.', 'Delay attack during a fault'],
  ['Packet loss', 'network', 'Some measurements never arrive, by accident or by attack.', 'The share of complete data falls; the estimate stops for moments.', 'Short circuit on a poor network']]
const STEPS = [
  ['Start it', ['Press ', h => h('b', null, 'Run the sample experiment'), ' below. It is a short circuit at bus 16 of the IEEE 39 grid (39 buses, 10 generators), cleared after 0.1 s.']],
  ['Watch it', ['Open ', h => page('live', 'Live'), '. The triangle with the dotted line marks the short circuit at 3 s; the blue diamonds are commands of the control center. Before it, all curves are flat.']],
  ['Read the rotor angle', ['Each curve is one generator. After the fault they swing up to about 90° and calm down: the generators stay ', h => h('b', null, 'in step'), '.']],
  ['Read frequency and voltage', ['The rotor speed returns to 60 Hz. The voltage at bus 16 falls to zero during the fault, overshoots, and comes back between the dashed limits.']],
  ['Open the results', ['When it has finished, open ', h => page('results', 'Results'), '. The boxes under “Dynamic response” give the numbers: largest angle, lowest frequency, voltages.']],
  ['Change one thing', ['On ', h => page('experiments', 'Experiments'), ' pick “Fault cleared too late” (0.2 s instead of 0.1 s) and compare: now a generator falls out of step.']]]
const WORDS = [['Bus', 'a node of the grid, where lines, loads and generators meet'], ['pu (per unit)', 'a value relative to normal; 1.0 pu is the rated voltage'], ['Rotor angle', 'how far a generator is ahead of the others'], ['Inertia', 'energy in the turning machines; it slows down every change of the frequency'],
  ['AVR', 'automatic voltage regulator of a generator'], ['Governor', 'adjusts the turbine when the speed changes'], ['Dynamic simulation', 'follows the machines in steps of milliseconds'], ['Quasi-steady state', 'calculates only the balance, every 0.5 s: quicker, but without swings'], ['HELICS', 'keeps the time of all simulators the same and passes data between them']]

export function mount (root) {
  let alive = true; let cat = null
  const status = h('div', { role: 'status' }); const first = h('button', { class: 'cps-go', type: 'button', disabled: true, onclick: async () => { first.disabled = true; try { await send({ ...cat.scenarios[0].scenario, name: 'my-first-experiment' }, status, 'guide') } finally { first.disabled = false } } }, 'Run the sample experiment')
  const look = h('div', { class: 'cps-cards' })
  const drawLook = () => fill(look, LOOK.map(([name, kind, what, see, card]) => h('div', { class: 'cps-gcard' }, h('span', { class: 'cps-level' + (kind === 'attack' ? ' advanced' : kind === 'network' ? ' medium' : '') }, { grid: 'grid event', attack: 'cyber attack', network: 'network condition' }[kind]), h('b', null, name), h('span', null, what), h('small', null, 'Look for: ' + see),
    card && cat && cat.scenarios.some((s) => s.title === card) ? h('a', { class: 'cps-mini', href: '/dashboard/experiments', onclick: () => mine.set('pick', card) }, 'Open this scenario') : null)))
  const node = ([n, role, text]) => h('div', { class: 'node' }, h('b', null, n), h('em', null, role), h('span', null, text))
  root.replaceChildren(
    section('What is this testbed?', h('p', { class: 'cps-lead' }, 'A safe copy of a power grid and its control system, in software. You can cause a fault, lose a power plant, or attack the network, and see what the grid does and whether the control center notices. Nothing here is connected to a real grid.'),
      h('div', { class: 'cps-gflow' }, PARTS.flatMap((p, i) => [i ? h('span', { class: 'arrow', 'aria-hidden': 'true' }) : null, node(p)])),
      h('div', { class: 'cps-loop' }, '↩ commands go back through the network to the generators'),
      h('div', { class: 'cps-hel' }, h('b', null, 'HELICS'), ' keeps all parts at the same simulated time and passes the data between them.')),
    section('Your first dynamic experiment', h('ol', { class: 'cps-steps' }, STEPS.map(([t, text]) => h('li', null, h('b', null, t), h('span', null, text.map((x) => (typeof x === 'function' ? x(h) : x)))))),
      h('div', { class: 'cps-factions' }, first, page('live', 'Go to Live'), page('experiments', 'All scenarios')), status),
    section('What the tabs do', h('div', { class: 'cps-cards' }, TABS.map(([to, name, text]) => h('a', { class: 'cps-gcard', href: '/dashboard/' + to }, h('b', null, name), h('span', null, text))))),
    section('Events and attacks: what to look for', look, h('p', { class: 'cps-line sub' }, 'The Builder lists all attacks with a short explanation.')),
    section('Words used here', h('dl', { class: 'cps-words' }, WORDS.map(([w, t]) => h('div', null, h('dt', null, w), h('dd', null, t))))))
  drawLook()
  const load = async () => { try { cat = await api('/api/catalog') } catch (e) { if (alive) { status.replaceChildren(failed(e)); setTimeout(load, 3000) } return } if (alive) { status.replaceChildren(); first.disabled = false; drawLook() } }
  load()
  return () => { alive = false }
}
