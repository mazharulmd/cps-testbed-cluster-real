# PMU monitor

The *PMU Monitor* page (and `federates/pmu/`) receives synchrophasors in real time, aligns them
by their time stamps, estimates the grid state and raises alarms. It is separate from the
experiments and **only monitors**: it is not connected to any control, and the only messages it
sends are the C37.118 commands that ask a PMU for its configuration and start or stop its data.

| Source | What it is | State |
|---|---|---|
| Simulated | A power flow of a grid of the testbed, with slowly changing load, a wandering frequency and 0.1 % noise | works |
| Software PMU (C37.118) | The same data, sent by software PMUs as IEEE C37.118.2 streams over TCP on this computer | works |
| Recorded | A recording made with the monitor | works |
| Live lab PMU | The lab's devices | **not connected** |

The live source is switched off in the code: the dashboard shows it as not connected, the API
refuses it, and the C37.118 adapter and the software PMUs refuse every address that is not this
computer. No device of the lab has been contacted or tested.

## From the command line

```bash
cd federates/pmu
python registry.py ieee14 > my-pmus.yaml                      # PMUs of a grid; add 50 for a 50 Hz grid
python software_pmu.py --registry my-pmus.yaml &              # C37.118 servers on 127.0.0.1
python monitor.py --source software --registry my-pmus.yaml --record today.jsonl.gz --out /tmp/monitor
python monitor.py --source recorded --file today.jsonl.gz --speed 0 --out /tmp/monitor
```

`--out` receives `monitor.json`, renewed five times a second.

## The registry

A YAML file says which PMUs exist, on which bus, and what their channels mean
(`config/pmus.example.yaml`):

```yaml
grid: ieee14            # grid model for the state estimation
nominal_hz: 60          # 50 or 60; Bangladesh: 50
rate: 30                # frames/s; 10, 25, 50 or 100 on a 50 Hz grid
pmus:
  - id: 2               # ID code in the PMU's configuration
    name: PMU 2
    bus: 2
    address: 127.0.0.1:14712
    channels:
      - {name: V2, kind: V, scale: 1.0}
      - {name: I2-1, kind: I, to: 1, scale: 1.0}
```

`name` must be the channel name the PMU sends. `scale` turns its value into per unit: for a
positive-sequence voltage in volts to ground, `scale = 1.732 / rated line voltage`; for a
current in amperes, `scale = 1.732 * rated voltage / base power`. Currents count as leaving the
PMU's bus.

## What the monitor does

- **Alignment.** Frames with the same time stamp form a set. A set goes on when it is complete,
  or `--wait` ms (100) after its first frame; later frames count as *late*.
- **Quality.** Frames the PMU marks as invalid or not synchronised, or with a clock error over
  1 ms, are counted and not used for the estimate.
- **State estimation and bad data test**, as in the control center. The test is wrong in about
  1 % of the sets, so the alarm needs three failing sets in a row. With the minimum number of
  PMUs an error is detected, but the PMU named in the alarm can be the wrong one; naming it
  reliably needs a placement that sees every bus twice.
- **Checks over time**: implausible load changes and repeated (stuck) data.

## C37.118 support

CFG-1/CFG-2, data and command frames of IEEE C37.118.2 over TCP; floating point and 16-bit
integer, polar and rectangular phasors; several PMUs in one stream; analog and digital channels
are skipped. Not supported: CFG-3 and UDP. The frames are checked against the published CRC
value and against an independent implementation (`pip install synchrophasor`, then
`tests/test_pmu.py`; without the package that one test is skipped).

## Recordings

Gzip text: the first line holds the registry, every further line one frame with time, phasors
in per unit, frequency, rate of change of frequency and quality. The dashboard keeps them in
`runs/.pmu/recordings/`. One PMU with five phasors at 30 frames/s takes about 2 GB a week.

## Experiments in real time

`--realtime` (*run at the speed of the clock* on the dashboard, `realtime: true` in a scenario
file) makes a co-simulation advance no faster than the clock. If a grid is too large to be
solved in time, the run is slower than the clock and does not skip steps.

## Before connecting the lab's PMUs

This is a separate decision and needs a change of the code. To be known first: make and model;
whether they send C37.118 over TCP or through a concentrator (OpenPDC); frame rate and 50 or
60 Hz; IP addresses, port and ID codes; channel names and scaling; and whether the computer may
be on that network. Use a separate, read-only network path to the devices.
