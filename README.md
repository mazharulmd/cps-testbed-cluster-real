# CPS Testbed Cluster: Synchrophasor Co-Simulation on MPI

A remotely accessible cyber-physical system testbed for synchrophasor (PMU) monitoring and
control of a power grid, built for the NSU–PGCB project *Remotely Accessible Cyber-Physical
System Testbed and Open Architecture Synchrophasor Systems* (EPRC/58-2018-007-01).

The power grid (**GridPACK**, running in parallel with **MPI**, as a power flow or as a full
dynamic simulation of the generators), the communication network (**NS-3**) and the control
center are co-simulated under **HELICS**. They can run on one
server or spread over a cluster. Users work in a **Node-RED** dashboard: they upload grid
models and scenario files, follow running experiments live and study the results.

```
 GridPACK (MPI ranks) ──true phasors──▶ NS-3: PMUs ─▶ links ─▶ PDC ──aligned sets──▶ control center
        ▲                                                                              │
        └──── setpoint applied ◀──── NS-3: generator node ◀──── command ───────────────┘

 observer (HELICS) ──▶ live view          experiment API (8080) ◀──▶ Node-RED dashboard (1880)
```

| Part | Role | Code |
|---|---|---|
| **Grid** | GridPACK as a persistent MPI job partitioned over N ranks: a power flow every grid step (`pf_server`, quasi-steady state) or a dynamic simulation of generators, exciters and governors advanced every PMU frame (`dsf_server`); events, control commands; publishes the true phasors each PMU measures | `gridpack/`, `federates/grid_fed.py` |
| **Network** | NS-3: PMUs at the optimal buses send 30–60 frames/s over their own links (latency, jitter, loss) to a PDC with a wait window; attacks; commands travel back to the generators | `ns3-scratch/helicstest/` |
| **Control center** | PMU state estimation, chi-square bad data detection with removal of suspicious PMUs, checks over time, voltage limit checks, generator setpoint control | `federates/cc_fed.py` |
| **Observer** | Listens to the federation without slowing it and feeds the live view | `federates/observer_fed.py` |
| **Orchestration** | Places the HELICS broker and federates on nodes, one port per experiment, MPI slot-aware queue | `federates/run_experiment.py`, `federates/cpslib/cluster.py`, `webapp/app.py` |
| **PMU monitor** | Real-time view of simulated, software (IEEE C37.118) or recorded PMUs; monitoring only | `federates/pmu/` |
| **Dashboard** | Node-RED pages *Guide*, *Experiments*, *Builder*, *Live*, *Inside*, *Results*, *PMU Monitor*, *Cluster*, and the original IEEE 14 console | `node-red/flows.json`, `node-red/public/ui/` |

## Quick install on a new Ubuntu 24.04 machine

For a desktop or a server without a screen; x86-64, 4+ cores, 8 GB memory, 12 GB free disk,
internet access, and a user who may use `sudo`.

**1. Install** (on the new machine; copy the whole block):

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/mazharulmd/cps-testbed-cluster-real.git
cd cps-testbed-cluster-real
./install.sh
```

This installs everything: Ubuntu packages, GridPACK, HELICS, NS-3, Python, Node-RED, the dashboard
and two services that start at boot. The simulators are compiled, so the first time takes from 15 minutes
to over an hour. At the end a list shows **PASS** or **FAIL** for every part. If it stops
or the connection breaks, run `./install.sh` again: it goes on with the step that was not finished.

**2. Set the password** (user name `admin`):

```bash
sudo cps-passwd
```

**3. Connect.** On the machine itself skip this step. The testbed answers only there, so from **your own computer**
open a tunnel and leave the window open (replace `user` and `server`):

```bash
ssh -L 1880:localhost:1880 -L 8080:localhost:8080 user@server
```

*MobaXterm (Windows):* **Tunneling → New SSH tunnel → Local port forwarding**. Forwarded port
`1880`; SSH server: your server's address, your user, port `22`; remote server `localhost`, remote port
`1880`. Save, press ▶. The same once more with port `8080` for the API (the dashboard does not need it).

**4. Open** <http://localhost:1880/dashboard/guide>, log in as `admin`, and press **Run the sample experiment**.

### If something does not work

First run `sudo cps-verify` (or `./verify.sh`): it checks every part and says what to do about each **FAIL**.

| Problem | What to do |
|---|---|
| The installation stopped | Run `./install.sh` again. The whole output is in `/var/log/cps-install.log` |
| "Permission denied" for `./install.sh` | `bash install.sh` |
| `cps-verify`, `cps-passwd`: command not found | They are in `/usr/local/bin`: `sudo /usr/local/bin/cps-verify`. If the file is missing, the installation has not finished |
| The browser cannot connect | Is the tunnel window still open? On the server: `systemctl status cps-nodered cps-api` |
| The tunnel says "Address already in use" | Port 1880 is taken on *your* computer. Use another: `ssh -L 1881:localhost:1880 user@server`, then open `http://localhost:1881/dashboard/guide` |
| A port is taken on the server | `sudo ss -ltnp \| grep -E ':(1880\|8080) '` shows the program; stop it, then `sudo systemctl restart cps-api cps-nodered` |
| Old page, missing tabs or logos after an update | Reload without the cache: **Ctrl+Shift+R** (Mac: Cmd+Shift+R) |
| Compiler stops with "Killed" | Not enough memory: `./install.sh --jobs 1` |

Update later with `git pull && ./install.sh`.

## More about installing

GridPACK 3.5, HELICS 3.6.1 and NS-3.48 are built from source under `/opt/cps`. There are two ways,
built by the same scripts (`install/steps/`):

### A. Directly on Ubuntu 24.04 (no containers)

This is `./install.sh` from above. It creates the service user `cps`, writes the settings to
`/etc/cps/cps.env` and starts two systemd services, `cps-api` (port 8080) and `cps-nodered`
(port 1880). Results are in `/srv/cps`. For direct access without a tunnel see *HTTPS* in
[documentation/install.md](documentation/install.md).

For a cluster, run `./install.sh --role node` on each compute node, share
`/srv/cps` over NFS and list the nodes in `/etc/cps/cps.env` on the head. Details, logins and
service management: [documentation/install.md](documentation/install.md).

### B. Docker

```bash
docker build -f docker/Dockerfile -t cps-testbed-cluster .
docker compose -f docker/compose.yml up -d            # one container, single server
docker compose -f docker/compose.cluster.yml up -d    # head + 2 compute nodes on one machine
```

Instead of building, a published image can be used once the *Container image* workflow has run
(Actions → Container image → Run workflow, or push a `v*` tag):

```bash
docker pull ghcr.io/mazharulmd/cps-testbed-cluster:latest
CPS_IMAGE=ghcr.io/mazharulmd/cps-testbed-cluster:latest docker compose -f docker/compose.yml up -d
```

The same image runs every role on real machines too: [documentation/cluster.md](documentation/cluster.md).

## Use

1. **Experiments page.** In *New experiment*, pick one of the ready-made scenarios, each with what
   to look for, or set the grid, simulation mode, event, attack, network, duration and MPI ranks in the
   form, and press *Run experiment*. The form offers only the buses, generators and lines of
   the chosen grid, and can save the experiment as a scenario file. For many experiments at
   once, make a *study* (several attacks, settings and seeds, compared in one table) or upload
   scenario files; waiting experiments survive a restart and can be cancelled; grid models (MATPOWER `.m`) are uploaded here too.
2. **Live page.** Follow the running experiment second by second, with an alarm list and the grid as a
   drawing: the voltage of every bus as
   GridPACK computed it, as the PMUs delivered it and as the control center estimated it; true and
   estimated voltage over time at any bus; bad data alarms, PDC completeness, and every command
   from issue to delivery to application.
3. **Inside page.** What the three engines compute while the experiment runs: the HELICS
   federation (which federate runs on which node, the simulated time the broker granted each
   one, messages and bytes per topic); GridPACK (solver, MPI ranks and how the grid is split
   over them, the Newton-Raphson mismatch of every iteration or the integration steps of the
   dynamic simulation, time per step); NS-3 (frames sent, delivered, late, lost and attacked per
   PMU, latency, PDC sets, commands, simulator events); the control center (measurements,
   observability, chi-square test, removed PMUs, estimation time); and a log in plain words of
   every event, alarm and command.
4. **Results page.** Search, tags and notes; a time line of events, attacks, alarms and commands;
   comparison of runs; export as ZIP, CSV and printable report. Summary figures; the voltage of every bus at any moment of the run (true,
   received from the PMUs, estimated; step through the run with a slider); charts (voltages,
   chi-square test, GridPACK solve time per step, latency, PDC completeness, per-PMU delivery) and
   the command log of each run. Raw files are in `/srv/cps/runs/<run id>/`; the same voltage chart
   as a PNG for reports: `sudo -u cps /opt/cps/venv/bin/python /opt/cps/testbed/tools/plot_profile.py
   /srv/cps/runs/<run id> --t 9`.
5. **PMU Monitor page.** Simulated, software or recorded PMUs in real time: quality, frequency,
   state estimation, alarms, recording ([documentation/pmu.md](documentation/pmu.md)).
6. **Cluster page.** Health of the server, storage. The nodes and their state, and the cluster settings: default MPI ranks,
   experiments at the same time, compute nodes with their MPI slots, and the node of each
   federate. Saved settings apply to the next experiments, without a restart.

A scenario file:

```yaml
name: gen-fault-fdi
mode: qss                # qss (power flow every grid step) or dynamic
grid: ieee118            # ieee14 ... ieee300 or the id of an uploaded grid
duration: 10
mpi_np: 4                # GridPACK MPI ranks
network: {latency_ms: 20, loss: 0.02}
event:   {type: avr_fault, bus: 49, vset: 1.12, t: 4}
attack:  {type: fdi-stealthy, target: 49, start: 4, end: 9}
control: {bdd: true, voltage_control: true}
```

A dynamic simulation, with the published machine data of the IEEE 39-bus system:

```yaml
name: fault-39
grid: ieee39
mode: dynamic            # GridPACK integrates the machines every 4.8 ms, PMUs report every 1/30 s
event: {type: bus_fault, bus: 16, duration: 0.1, t: 3}     # or line_trip, gen_trip, avr_fault
```

All fields: [`webapp/scenario_template.yaml`](webapp/scenario_template.yaml). The same is
possible from scripts (`curl -F file=@scenario.yaml http://localhost:8080/api/scenarios/file`,
API documentation at `/docs`) and from the command line (`sudo -u cps cps-run --case 118
--duration 10 --mpi-np 4 ...`, `--help` lists all options).

## Features

- **Grids:** IEEE 14, 30, 39, 57, 118 and 300 built in; any MATPOWER case uploaded (tested up
  to the 10 000-bus ACTIVSg10k). Sparse network model, state estimation and PMU placement.
- **GridPACK on MPI:** one MPI job per experiment, the network read and partitioned once;
  agrees with the testbed's Newton-Raphson solver to 5×10⁻¹⁰ pu (IEEE 118, ACTIVSg2000).
- **Two grid modes:** quasi-steady state (a power flow every grid step) and **dynamic
  simulation** (GridPACK's full-Y dynamic simulation: GENROU/GENSAL/GENCLS machines, IEEET1,
  SEXS, ESST1A, EXDC1 exciters, TGOV1 and other governors). PMUs then see the electromechanical
  transients, and the dashboard shows rotor angles, speeds, power and voltage transients. Inertia,
  damping, regulator gain, governors and step size can be changed per experiment. IEEE 39 uses its published
  machine data; other grids use typical data, or their own PSS/E `.dyr` file
  (`dynamics.dyr` in the grid directory).
- **Optimal PMU placement** (integer linear program): minimum for full observability, or
  redundant (every bus seen by two PMUs).
- **Network:** per-link latency with spread, jitter, packet loss, PDC wait window, reporting rate;
  private links, or regional routers that share a backbone.
- **Attacks:** false data injection (simple, or stealthy across all channels of the target bus),
  replay, delay, dropout, GPS time spoofing, man in the middle, flooding, false breaker status,
  commands dropped, delayed or forged, falsified generator feedback, load altering, coordinated and
  multi-stage attacks; sensor faults for comparison. Each with purpose, settings and expected
  result: [documentation/attacks.md](documentation/attacks.md).
- **Defenses:** chi-square bad data detection with largest-normalized-residual PMU removal;
  checks over time that find stealthy attacks, replays and false breaker status;
  control held while bad data cannot be cleaned; redundant placement.
- **Grid events:** generator AVR setpoint fault, load step (quasi-steady state); three-phase
  bus fault, line trip, generator trip, AVR setpoint fault (dynamic).
- **Reproducible:** every run records the version, settings and seeds that produced it, and can be
  repeated from the dashboard; `--realtime` runs at the speed of the clock.
- **Cluster:** federates on any node, MPI ranks over a hostfile, parallel experiments on their
  own HELICS ports, queue that waits for free MPI slots.

## Example results (IEEE 118-bus, 10 s, AVR fault at generator 49 → 1.12 pu at t = 4 s)

Generator reactive limits are enforced by default. Generator 49 then stops at its limit, every
bus stays within 0.94–1.08 pu, and all the scenarios below have a violation time of 0 s without
any command. The table shows the fault with the limits switched off (`--no-qlim`, or
`qlim: false` in a scenario file), so that the control loop has a violation to correct:

| Scenario (`--no-qlim`) | Violation time | What happened |
|---|---|---|
| No control | 6.5 s | Violation persists to the end |
| Control on | 0.5 s | Control center lowers generator 49 setpoint within one grid step |
| 5% packet loss | 0.5–1.0 s | Only 18–23% of PDC sets complete (5 random seeds); the command waits for the first observable set, at most 0.73 s after the fault |
| Simple FDI on bus 49 | 5.5 s | Detected in the first falsified frame and PMU 49 removed, but without it the grid is not fully observable, so control holds until the attack ends |
| Same, redundant placement (`--placement 2`) | 0.5 s | Detected in 0.033 s; falsified PMU removed; the other PMUs still see bus 49 and control acts |
| Stealthy FDI on bus 49 | 0.5 s | Not detected by the chi-square test (2 PMUs compromised), but by the check of load changes; neighbour bus 48 still reveals the over-voltage |
| Delay attack (100 ms) on PMUs 45, 49 | 5.5 s | Frames miss the PDC window; bus 49 unobserved; violation missed until the attack ends |

Attacks run from t = 4 to 9 s. In the two 5.5 s attack rows control is blind until the attack
ends; the first command, applied at 9.5 s, then lowers the setpoint to 1.075 pu and removes the
violation at once. To reproduce a row:

```bash
sudo -u cps cps-run --case 118 --duration 10 --event avr:49:1.12:4 --no-qlim \
    --attack fdi-simple --target 49 --fake 1.02 --attack-start 4 --attack-end 9
```

With minimum placement some buses are observed through a single *critical measurement*;
falsifying it is invisible to bad data detection (e.g. IEEE 14 bus 8). Redundant placement
removes that blind spot. Measured cluster results and MPI timings: [documentation/cluster.md](documentation/cluster.md).

### Dynamic simulation (IEEE 39-bus, 15 s, published machine data)

| Event at t = 3 s | Lowest frequency | Violation time | What happened |
|---|---|---|---|
| Three-phase fault at bus 16, cleared after 0.1 s | 59.70 Hz | 3.6 s | Bus 16 falls to 0 and buses 15, 21 and 24 below 0.2 pu, the machines swing (angle spread 66° → 125°) and settle; exciter overshoot to 1.16 pu brings control commands |
| Generator 32 trip (650 MW) | 59.42 Hz at 9.4 s | 12 s | Governors arrest the decline; under-voltage near bus 32 remains |
| Line 16–17 trip | 59.96 Hz | 0 s | Small swing, no violation |
| AVR fault at generator 30 (setpoint 1.12), control off | 59.86 Hz | 11 s | Exciter raises the voltage over 2 s and it stays high |
| Same, control on | 59.91 Hz | 2.9 s | The control center lowers the setpoint; the exciter brings the voltage back |

GridPACK needs 6.6 ms per PMU frame for IEEE 39 on one rank and 152 ms (one rank) or 118 ms
(two ranks) for the 2000-bus ACTIVSg2000 grid; details in
[documentation/cluster.md](documentation/cluster.md).

## Repository layout

```
cases/           IEEE 14–300 bus inputs, topology and reference solutions
federates/       grid_fed.py, cc_fed.py, observer_fed.py, run_experiment.py
  cpslib/        network model, PMU placement, state estimation, attacks, GridPACK client,
                 uploaded grids, cluster placement
  pmu/           PMU monitor: IEEE C37.118, software PMUs, registry, recordings
config/          example of a PMU registry
gridpack/        persistent MPI GridPACK servers: pf_server (power flow), dsf_server (dynamic
                 simulation); patches applied to GridPACK 3.5 when it is built
ns3-scratch/     NS-3 network federate (multi-PMU mode and the legacy single-PMU mode)
webapp/          experiment API (FastAPI): queue, uploads, results, live state; scenario template
node-red/        dashboard flows, settings and logos (public/)
legacy/          original single-PMU IEEE 14 demo used by the Node-RED console
tools/           make_cases.py (MATPOWER → testbed cases)
install/         native installer, build steps shared with Docker, systemd units, settings
docker/          Dockerfile, entrypoint, compose files (single server, virtual cluster)
documentation/   complete guide (PDF/DOCX), runbook, guides and references
```

## Documentation

- **[System Description, Installation and User Guide](documentation/CPS_Testbed_Cluster_Description_Installation_User_Guide.pdf)** (PDF, 51 pages; editable [DOCX](documentation/CPS_Testbed_Cluster_Description_Installation_User_Guide.docx)): the complete guide to the testbed
  - why the testbed is needed and the key concepts (PMU, PDC, state estimation, bad data detection, false data injection, MPI, HELICS)
  - architecture: the closed loop, HELICS messages, single server and cluster, the GridPACK MPI servers `pf_server` and `dsf_server`
  - installation (native Ubuntu 24.04 and Docker), logins and services, and setting up a cluster
  - the dashboard page by page with screenshots: Guide, Experiments, Builder, Live, Inside, Results, PMU Monitor, Cluster, the IEEE 14 console, the Node-RED editor, the API and command line
  - output files, validation results (IEEE 118 on the cluster, 2000-bus Texas grid, GridPACK accuracy and MPI times, dynamic simulation), sizing, limitations and troubleshooting
- [documentation/RUNBOOK.md](documentation/RUNBOOK.md): step by step: install, first run with the IEEE 14 demo ([scenarios/demo-ieee14.yaml](scenarios/demo-ieee14.yaml)), results, cluster nodes, troubleshooting
- [documentation/architecture.md](documentation/architecture.md): the parts, how one step works, where the code is, how to add an attack
- [documentation/attacks.md](documentation/attacks.md): catalogue of all attacks and sensor faults
- [documentation/results.md](documentation/results.md): every result file, column and figure explained
- [documentation/pmu.md](documentation/pmu.md): PMU monitor, C37.118, registry, recordings, what is needed for the lab PMUs
- [documentation/install.md](documentation/install.md): installation on Ubuntu 24.04, settings, logins, services, cluster set-up
- [documentation/cluster.md](documentation/cluster.md): architecture of the cluster, what runs where, tested results and MPI timings

## Limitations

- Dynamic mode: loads are constant impedances (no load steps or load variation); machines
  without their own data use typical parameters; bus faults are bolted three-phase faults.
  GridPACK's EMT simulation is not used.
- In experiments PMU frames are JSON over the simulated network, not IEEE C37.118. The PMU monitor
  speaks C37.118, but only with software PMUs on the same computer: **no real PMU has been connected
  or tested**, and the live source is switched off.
- The check of load changes cannot tell a sudden real load change from falsified data.
- After a generator trip the control center goes on sending commands to that generator.
- PSS/E `.raw` files are not read directly; convert them with MATPOWER's `psse2mpc`.
- Tested on a virtual cluster (containers on one machine); not yet on separate machines.

## Team

Principal Investigator: Dr. Hafiz Abdur Rahman (North South University). Co-PIs: Dr. Jahangir
Hossain (University of British Columbia), Dr. Athula Kulatunga (Purdue University Northwest).
Research team: Dr. Shohana Rahman Deeba, Ms. Rummana Rahman (North South University).
Development: Md. Mazharul Islam. Funded by the Bangladesh Energy and Power Research Council
(EPRC), grant EPRC/58-2018-007-01.

## Licensing

The testbed builds and links third-party software under its own licenses: NS-3 (GPLv2),
HELICS (BSD-3-Clause), GridPACK (BSD-style), Global Arrays (BSD-style), PETSc (BSD-2-Clause),
OpenMPI (BSD-style) and Node-RED (Apache-2.0).
