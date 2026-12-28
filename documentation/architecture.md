# Architecture

```
 browser ──▶ Node-RED (1880): pages, and a proxy /cps/api/* to the API
                 │
                 ▼
 experiment API (8080, webapp/app.py): queue, results, studies, grids, PMU monitor
                 │ one process group per experiment
                 ▼
 federates/run_experiment.py: plans the run, writes the configurations, starts the federation,
                 │            computes summary.json
     ┌───────────┼──────────────┬────────────────┬───────────────┐
     ▼           ▼              ▼                ▼               ▼
 helics_broker  grid_fed.py    helicstest       cc_fed.py       observer_fed.py
                GridPACK/MPI   NS-3             control center   live view, alarms

 separate, monitoring only:  federates/pmu/  simulated · software C37.118 · recorded PMUs
```

## One round of the loop

1. **Grid.** `grid_fed.py` applies commands and events due, lets GridPACK solve the step and
   publishes the true phasors at every PMU (HELICS topic `grid/meas`).
2. **Network.** The NS-3 federate samples them at the PMU rate, adds measurement noise, applies
   the attacks and sends every frame through the simulated network. The PDC collects the frames
   of one time stamp and passes the set on when it is complete or its wait is over.
3. **Control center.** `cc_fed.py` estimates all bus voltages, tests for bad data, removes
   suspicious PMUs, runs the checks over time and decides on a command. It holds back while the
   grid is not observable or an alarm is not cleared.
4. **Return.** The command travels through NS-3 to the generator, which acknowledges it; it is
   applied at the next grid step.

HELICS keeps the simulated time common: no program goes ahead of one it depends on. The
observer only listens. Runs with the same settings and seed give the same results; `--realtime`
only slows them to the clock.

## Communication networks

- **private** (default): a link of its own from each PMU to the PDC.
- **shared**: PMUs of a region send to a regional router; all regions share one backbone to the
  control center. Flooding and the man in the middle need it, as they attack shared links.

## Where things are

| Path | Contents |
|---|---|
| `federates/cpslib/network.py`, `estimation.py`, `placement.py` | grid model and power flow, state estimation, PMU placement |
| `federates/cpslib/attack.py`, `wan.py` | attack plans, regions of the shared network |
| `federates/cpslib/detectors.py`, `alarms.py`, `control.py` | checks over time, alarm list, voltage control |
| `federates/cpslib/timeline.py`, `layout.py`, `inside.py` | data for the timeline, the grid drawing and the *Inside* page |
| `federates/pmu/` | PMU monitor ([pmu.md](pmu.md)) |
| `webapp/` | `app.py` API; `scenario.py` scenario files; `catalog.py` attack catalogue and ready-made scenarios; `studies.py` batches; `report.py` report; `health.py` server state |
| `node-red/flows.json` | pages and tab bar |
| `node-red/public/ui/*.js` | the views on the pages, plain JavaScript modules served at `/branding/ui/` |
| `runs/.queue.json`, `.studies/`, `.pmu/` | waiting experiments, studies, PMU recordings |

A page's Node-RED node only loads its module; the module asks the API through the proxy, so
each browser tab has its own selection. The proxy adds the API's login, passes on only the
paths the dashboard needs, and requires the header `X-CPS` for changes, which other web sites
cannot send.

## Dynamic simulations

`cpslib/dynamics.py` makes the machine data (`.dyr`) for GridPACK: the grid's own file, or typical
values. The experiment's `dynamics:` settings are applied there (`tuned`), so GridPACK needs no change.
`cpslib/response.py` turns speeds, rotor angles and voltages into the curves and figures of the
dashboard, for the live view (from the observer) and for finished runs (`/api/runs/<id>/dynamics`) alike.
A machine counts as out of step when it is more than 180° away from the centre of inertia.

## The Builder page

The testbed always runs one loop: grid, PMUs, network, control center, and back. Free wiring as in
Node-RED's editor would therefore allow many pictures that mean nothing. The Builder
(`node-red/public/ui/builder.js`) has fixed stages instead; blocks are dragged into them, ordered,
switched off and configured. The result is an ordinary scenario file: `scenario.js` makes it for the
form and the Builder, `POST /api/scenarios/check` checks it as before a run, `POST /api/scenarios` runs it.

## Adding an attack

1. Plan and counters: `run_experiment.py` (option, `build_configs`) and the behaviour in
   `ns3-scratch/helicstest/helicstest.cc` (or `grid_fed.py` for attacks on the grid).
2. Fields and checks of scenario files: `webapp/scenario.py`, `scenario_template.yaml`.
3. An entry in `webapp/catalog.py`: the dashboard's form, cards and list follow from it. Then
   `python webapp/catalog.py > documentation/attacks.md`.
4. A test in `tests/`, and a real run in `tests/e2e/`.

## Tests

`pytest` runs the unit tests without HELICS, NS-3 or GridPACK. With an installed testbed,
`CPS_E2E=1 pytest tests/e2e` runs real co-simulations (`CPS_NS3_BIN` selects another NS-3
program than the installed one).
