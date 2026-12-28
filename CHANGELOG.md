# Changelog

## Unreleased

### Changes to be aware of when updating

- **The services answer on the server itself only** unless `/etc/cps/cps.env` has `CPS_LISTEN=0.0.0.0`; in Docker `CPS_PUBLISH`. A warning is shown while no password is set.
- **Fix: dynamic runs with reactive limits started from a wrong operating point** when GridPACK's power flow had not converged (seen on IEEE 39 with the default settings). Dynamic results made before this fix should be repeated.
- `summary.json` and the run folder have new fields and files (`checks`, `cc_checks.csv`, `provenance.json`); existing ones keep their meaning.

### Added

- **One-command installation** on a new Ubuntu 24.04: `./install.sh` checks the machine first, shows its progress, goes on after an interruption, and ends with a PASS/FAIL list (`./verify.sh`, `sudo cps-verify`) and the next steps. The number of compile jobs follows the memory. The versions of the dashboard palettes are fixed.
- **Dynamic simulations** come first on the dashboard: ready-made scenarios for IEEE 39 and 118, and charts of rotor angles, speeds, power and voltage transients in *Live* and *Results*, with a statement whether the generators stay in step. New settings: integration step, inertia, damping, regulator gain, governors (`dynamics:` in scenario files; `--inertia`, `--damping`, `--avr-gain`, `--governors`). Studies can vary them and the fault clearing time. The defaults change nothing.
- Dashboard page **Guide** for new users, with a sample dynamic experiment to start by one click. It is the first tab and the start page.
- Dashboard page **Builder**: an experiment put together from blocks by drag and drop, checked while editing, saved in the browser or as a scenario file.
- `POST /api/scenarios/check` checks a scenario file without running it.

- Attacks: GPS time spoofing, random and intermittent dropout, sensor faults (bias, stuck, noise), falsified and dropped generator feedback, load altering, several events and attacks in one run; on a new shared network with regional routers and a backbone also flooding and man in the middle; false breaker status. Catalogue in `documentation/attacks.md`.
- Checks over time that find what the chi-square test misses: implausible load changes, repeated data, false breaker status.
- Dashboard: scenario cards with expected results, a form for all attacks, zoom and linked charts, time line, alarm list with acknowledgement, grid drawing, comparison, search, tags and notes, cancel, delete and repeat, ZIP, CSV and report, health and storage. Each browser tab has its own selection.
- Studies: many runs over attacks, settings and seeds, summarised with mean and spread. The queue survives a restart.
- PMU Monitor (`federates/pmu`): simulated, software (IEEE C37.118.2) and recorded PMUs with a registry, recording and playback. Monitoring only; the live lab PMU is not connected.
- `--realtime` runs an experiment at the speed of the clock.
- Every run records version, settings and seeds (`provenance.json`).
- End-to-end tests with real co-simulations (`CPS_E2E=1 pytest tests/e2e`).
- Documentation: architecture, results, attacks, PMU monitor, HTTPS.

### Earlier

- Dashboard: page tabs in a fixed header on every page replace the title bar and the side menu; a dot on *Live* shows a running experiment. The project branding is the top row of the same header.
- Dashboard: logos of the Cyber-Physical Systems Research Lab, North South University and BEPRC (EPRC) in the header of every page. The images are in `node-red/public`, which Node-RED serves at `/branding/`.
- Fix generators stuck at a reactive limit that no longer binds. Limit enforcement never switched a bus back, so a large violation could leave neighbouring generators at Qmin and create low voltages that do not exist (IEEE 118, AVR fault at generator 49: bus 46 at 0.919 pu instead of 1.005, V49 1.019 instead of 1.040). The built-in solver now releases such buses; steps where GridPACK does the same are solved again with corrected setpoints. Base cases are unchanged. That fault no longer violates 0.94-1.08 pu at base load. See `documentation/qlim.md`.
- Hold voltage control on final unobservable, pseudo-measurement, or alarmed estimates, including observability lost during BDD removal; retain existing alarm/summary meanings. Append `hold_reason` and `pseudo_measurements` to `cc_log.csv` and hold counts to the control-center summary.
- Route generator setpoint/Q telemetry and applied-command acknowledgements through reverse NS-3 UDP generator links. `--telemetry-s` / scenario `control.telemetry_s` defaults to 2 s; `--ack-timeout-s` / `control.ack_timeout_s` defaults to twice the expected maximum application round trip. The CC reconciles delivered state, retries once with the same command id, records unknown/forged acks, and prevents overlapping pending commands per generator. Append command lifecycle summary counters, NS-3 telemetry/ack packet counters, and applied-command ids; add `cc_commands.csv` and `cc_telemetry.csv`. Command drop/delay attacks remain forward-only. See `documentation/control_center.md` for timing, units, and accounting.

- Add noisy PMU replay, FDI ramps, command drop/delay/forgery, and coordinated command forgery with stealthy FDI to the CLI, scenario schema, API, and both dashboards. Existing attack defaults and NS-3 attack dictionaries are preserved; FDI `ramp_s: 0` retains the step.
- Replay records `[start - record_s, start)` and loops the recorded noisy phasors with current frame indices/timestamps during `[start, end)`. An explicit target selects observing PMUs; null/omitted selects all PMUs. Recording defaults to `min(start, end - start)` (> 0 and <= start). A recording window containing no sampled frames leaves those PMUs unchanged (zero replay count).
- Command attacks require an in-service generator bus, defaulting to `nearest_generators` for the default FDI target. Drop/delay intercept at network ingress inside `[start, end)`; delayed commands continue through the generator link even after the window ends. Forgery sends once at `start`, impersonating the control center through its existing UDP source socket, with `vset` default 1.12 pu (0.8–1.2). Normal generator delivery logs reason `attack: forged command`; WP4 adds reverse-link applied-setpoint telemetry and unexpected-ack detection at the CC.
- Coordinated attacks plan stealthy FDI at the operating point after the forged setpoint, displaying the pre-attack target voltage. Earlier AVR/load events are included in that planning point; stochastic load drift and closed-loop changes cannot be predicted by the offline plan. The existing adaptive reference tracks changing voltage when the target PMU is compromised.
- Append replay and command attack counters to NS-3 and experiment summaries, including explicit replay scope and generator targets. Command counters count intercepted/forged attempts, not acknowledgments; `commands_sent` includes intercepted drops and `commands_delivered` remains actual generator receptions. CSV column sets are unchanged.
- Add 14 short builtin-solver demonstrations each for IEEE 14 and IEEE 118, plus pure Python schema/config/API/summary regression coverage. NS-3 compilation and HELICS federation verification require the reviewer environment.
- Fix physically impossible generator reactive output in power flow: enforce in-service PV bus Qmin/Qmax by default (reference buses excluded). The built-in solver switches all violating buses to PQ each round; `solve_pf(qlim=False)`, experiment `--no-qlim`, or scenario/API `qlim: false` restores unconstrained behavior. GridPACK XML uses its integer `qlim` option (`1`/`0`). Existing scenario files default to enforcement. This changes operating points and experiment results.
- Append `q_limited` to `grid_steps.csv`, containing space-separated `bus:max` / `bus:min` entries for QSS power flows. See `documentation/qlim.md` for solver behavior, GridPACK evidence, and validation.
- Fix PMU bad-data detection calibration: derive the experiment's `se_sigma` from
  NS-3 polar noise, changing the effective default from 0.002 to 0.001. NS-3 noise
  defaults remain 0.001 for both magnitude and angle. Configure them with
  `--noise-mag` / `--noise-ang` (scenario `pmu.noise_mag` / `pmu.noise_ang`), or
  override estimation noise with `--se-sigma` (scenario `control.se_sigma`). The
  effective sigma is recorded in configs and `meta.json` / `summary.json` under
  `control_center.se_sigma`. Measured-magnitude estimator weighting is retained.
