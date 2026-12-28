"""Scenario files: a whole experiment described in one YAML or JSON file that users upload.

See scenario_template.yaml for every field. A file holds one scenario, or several under
`scenarios:` (each one is queued as its own experiment; fields given at the top level are
defaults for all of them).
"""
from typing import List, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Pmu(Strict):
    placement: Literal["minimum", "redundant"] = "minimum"
    rate: float = Field(30, ge=1, le=120)
    noise_mag: float = Field(0.001, ge=0, le=0.05)
    noise_ang: float = Field(0.001, ge=0, le=0.05)


class NetworkCfg(Strict):
    latency_ms: float = Field(10, ge=0.1, le=2000)
    latency_spread: float = Field(0.5, ge=0, le=0.95)
    jitter_ms: float = Field(2, ge=0, le=500)
    loss: float = Field(0, ge=0, le=0.9)
    pdc_wait_ms: float = Field(20, ge=1, le=2000)
    topology: Literal["private", "shared"] = "private"      # private links, or regional routers and one backbone
    regions: int = Field(4, ge=1, le=50)                    # shared
    backbone_mbps: float = Field(20, gt=0, le=10000)        # shared


DYNAMIC_EVENTS = ("bus_fault", "line_trip", "gen_trip")


class Event(Strict):
    type: Literal["none", "avr_fault", "load_step", "bus_fault", "line_trip", "gen_trip"] = "none"
    bus: Optional[int] = None                         # generator, load or fault bus; "from" bus of a line
    to: Optional[int] = None                          # line_trip: "to" bus
    vset: float = Field(1.12, ge=0.8, le=1.3)         # avr_fault
    pct: float = Field(20, ge=-90, le=500)            # load_step
    duration: float = Field(0.1, gt=0, le=5)          # bus_fault: seconds until it is cleared
    t: float = Field(4, ge=0)

    @model_validator(mode="after")
    def _bus(self):
        if self.type != "none" and self.bus is None:
            raise ValueError(f"event '{self.type}' needs a bus")
        if self.type == "line_trip" and self.to is None:
            raise ValueError("event 'line_trip' needs bus and to (the two ends of the line)")
        return self

    def option(self):
        """The runner's --event value."""
        if self.type == "avr_fault":
            return f"avr:{self.bus}:{self.vset}:{self.t}"
        if self.type == "load_step":
            return f"load:{self.bus}:{self.pct}:{self.t}"
        if self.type == "bus_fault":
            return f"fault:{self.bus}:{self.duration}:{self.t}"
        if self.type == "line_trip":
            return f"line:{self.bus}:{self.to}:{self.t}"
        if self.type == "gen_trip":
            return f"gen:{self.bus}:{self.t}"
        return "none"


AttackType = Literal["none", "fdi-simple", "fdi-stealthy", "delay", "drop", "replay",
                     "cmd-drop", "cmd-delay", "cmd-inject", "coordinated",
                     "gps-spoof",
                     "sensor-bias",
                     "sensor-stuck",
                     "sensor-noise",
                     "fb-fake",
                     "fb-drop",
                     "load-alter",
                     "dos-flood",
                     "mitm",
                     "status-fake"]


class Attack(Strict):
    type: AttackType = "none"
    target: Optional[int] = None
    fake: Optional[float] = Field(None, ge=0.5, le=1.5)
    start: float = Field(4, ge=0)
    end: float = Field(9, ge=0)
    delay_ms: float = Field(100, ge=0, le=5000)
    record_s: Optional[float] = Field(None, gt=0)
    ramp_s: float = Field(0, ge=0)
    vset: float = Field(1.12, ge=0.8, le=1.2)
    flood_mbps: float = Field(50, gt=0, le=500)          # dos-flood
    line: Optional[List[int]] = Field(None, min_length=2, max_length=2)      # status-fake
    status: Literal["open", "closed"] = "open"                      # status-fake
    switch_s: float = Field(0, ge=0, le=60)                # load-alter: on for this long, off for this long
    load_buses: Optional[List[int]] = Field(None, min_length=1, max_length=5000)      # load-alter; null = every load
    load_pct: float = Field(30, ge=-90, le=500)               # load-alter
    noise: float = Field(0.01, gt=0, le=0.5)                # sensor-noise
    bias: float = Field(0.02, ge=-0.5, le=0.5)              # sensor-bias
    burst_s: float = Field(0.5, gt=0, le=60)               # drop: bursts
    period_s: float = Field(0, ge=0, le=60)                # drop: bursts
    drop_rate: float = Field(1, gt=0, le=1)                # drop
    pmus: Optional[List[int]] = Field(None, min_length=1, max_length=1000)     # PMU attacks: these PMUs, not the target's
    drift_deg_s: float = Field(0, ge=-360, le=360)           # gps-spoof
    angle_deg: float = Field(5, ge=-180, le=180)             # gps-spoof

    @model_validator(mode="after")
    def _window(self):
        if self.type != "none" and self.end <= self.start:
            raise ValueError("attack end must be after attack start")
        if self.record_s is not None and self.record_s > self.start:
            raise ValueError("record_s must be <= attack start")
        if self.type == "replay" and self.start == 0:
            raise ValueError("replay record_s requires attack start > 0")
        if self.type == "replay" and self.record_s is None:
            self.record_s = min(self.start, self.end - self.start)
        return self


class Dynamics(Strict):
    """mode: dynamic. The defaults leave the machine data of the grid as they are."""
    step_ms: float = Field(5, ge=0.5, le=10)            # largest integration step
    inertia: float = Field(1, ge=0.1, le=5)             # factor on every inertia constant H
    damping: float = Field(0, ge=0, le=50)              # added to every machine, pu torque per pu speed
    avr_gain: float = Field(1, ge=0.1, le=3)            # factor on every voltage regulator's gain
    governors: bool = True                              # turbine speed governors


class Control(Strict):
    bdd: bool = True
    voltage_control: bool = True
    vmin: float = Field(0.94, ge=0.5, le=1.0)
    vmax: float = Field(1.08, ge=1.0, le=1.5)
    se_sigma: Optional[float] = Field(None, gt=0, allow_inf_nan=False)
    telemetry_s: float = Field(2.0, gt=0, allow_inf_nan=False)
    ack_timeout_s: Optional[float] = Field(None, gt=0, allow_inf_nan=False)


class Scenario(Strict):
    name: str = Field("scenario", pattern=r"^[A-Za-z0-9_-]{1,40}$")
    grid: str = Field("ieee14", pattern=r"^[A-Za-z0-9_-]{1,48}$")
    duration: float = Field(10, ge=1, le=120)
    mode: Literal["qss", "dynamic"] = "qss"
    grid_step: Optional[float] = Field(None, ge=0.005, le=5)
    solver: Literal["gridpack", "builtin"] = "gridpack"
    mpi_np: Optional[int] = Field(None, ge=1, le=1024)     # default: the cluster setting
    seed: int = Field(1, ge=1, le=10 ** 6)
    pmu: Pmu = Pmu()
    network: NetworkCfg = NetworkCfg()
    event: Event = Event()
    attack: Attack = Attack()
    more_events: List[Event] = Field([], max_length=20)      # multi-stage scenarios
    more_attacks: List[Attack] = Field([], max_length=20)
    control: Control = Control()
    dynamics: Dynamics = Dynamics()
    qlim: bool = True
    realtime: bool = False                                   # run at the speed of the clock

    @model_validator(mode="after")
    def _shared(self):
        for a in [self.attack] + self.more_attacks:
            if a.type in ("dos-flood", "mitm") and self.network.topology != "shared":
                raise ValueError(f"attack '{a.type}' needs network topology: shared (it attacks links that several PMUs share)")
        return self

    @model_validator(mode="after")
    def _mode(self):
        for event in [self.event] + self.more_events:
            if self.mode == "qss" and event.type in DYNAMIC_EVENTS:
                raise ValueError(f"event '{event.type}' needs mode: dynamic")
            if self.mode == "dynamic" and event.type == "load_step":
                raise ValueError("event 'load_step' is available with mode: qss only")
        if self.mode == "dynamic" and any(a.type == "load-alter" for a in [self.attack] + self.more_attacks):
            raise ValueError("attack 'load-alter' is available with mode: qss only")
        if self.mode == "dynamic" and self.solver != "gridpack":
            raise ValueError("mode: dynamic needs solver: gridpack")
        return self

    def run_args(self):
        """Fields of the experiment API's RunRequest."""
        return {
            "case": self.grid, "name": self.name, "duration": self.duration, "mode": self.mode,
            "grid_step": self.grid_step, "dyn_step": self.dynamics.step_ms / 1000, "inertia": self.dynamics.inertia,
            "damping": self.dynamics.damping, "avr_gain": self.dynamics.avr_gain,
            "governors": "on" if self.dynamics.governors else "off",
            "rate": self.pmu.rate, "solver": self.solver, "mpi_np": self.mpi_np,
            "placement": 1 if self.pmu.placement == "minimum" else 2,
            "latency": self.network.latency_ms, "latency_spread": self.network.latency_spread,
            "jitter": self.network.jitter_ms, "loss": self.network.loss, "pdc_wait": self.network.pdc_wait_ms,
            "network": self.network.topology, "regions": self.network.regions, "backbone_mbps": self.network.backbone_mbps,
            "attack": self.attack.type, "target": self.attack.target, "fake": self.attack.fake,
            "attack_start": self.attack.start, "attack_end": self.attack.end, "attack_delay": self.attack.delay_ms,
            "record_s": self.attack.record_s, "ramp_s": self.attack.ramp_s, "attack_vset": self.attack.vset,
            "flood_mbps": self.attack.flood_mbps,
            "attack_line": self.attack.line,
            "attack_status": self.attack.status,
            "load_switch": self.attack.switch_s,
            "load_buses": self.attack.load_buses,
            "load_pct": self.attack.load_pct,
            "sensor_noise": self.attack.noise,
            "sensor_bias": self.attack.bias,
            "drop_burst": self.attack.burst_s,
            "drop_period": self.attack.period_s,
            "drop_rate": self.attack.drop_rate,
            "attack_pmus": self.attack.pmus,
            "attack_drift": self.attack.drift_deg_s,
            "attack_angle": self.attack.angle_deg,
            "bdd": "on" if self.control.bdd else "off", "control": "on" if self.control.voltage_control else "off",
            "vmin": self.control.vmin, "vmax": self.control.vmax, "event": self.event.option(), "seed": self.seed,
            "also_event": [e.option() for e in self.more_events if e.type != "none"],
            "also_attack": [a.model_dump(exclude_none=True) for a in self.more_attacks if a.type != "none"],
            "noise_mag": self.pmu.noise_mag, "noise_ang": self.pmu.noise_ang,
            "se_sigma": self.control.se_sigma, "qlim": self.qlim, "realtime": self.realtime,
            "telemetry_s": self.control.telemetry_s, "ack_timeout_s": self.control.ack_timeout_s,
        }


def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def parse(text):
    """Scenario objects from the text of an uploaded file. Raises ValueError with a readable message."""
    try:
        doc = yaml.safe_load(text)          # YAML is a superset of JSON
    except yaml.YAMLError as e:
        raise ValueError(f"not valid YAML/JSON: {e}")
    if not isinstance(doc, dict):
        raise ValueError("the file must contain a scenario (a mapping of fields)")
    items: List[dict] = [doc]
    if "scenarios" in doc:
        common = {k: v for k, v in doc.items() if k != "scenarios"}
        if not isinstance(doc["scenarios"], list) or not doc["scenarios"]:
            raise ValueError("'scenarios' must be a non-empty list")
        if len(doc["scenarios"]) > 50:
            raise ValueError("at most 50 scenarios per file")
        items = [_merge(common, s or {}) for s in doc["scenarios"]]
    out = []
    for i, item in enumerate(items):
        try:
            out.append(Scenario(**item))
        except ValidationError as e:
            where = f"scenario {i + 1}: " if len(items) > 1 else ""
            msgs = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'scenario'}: {err['msg']}" for err in e.errors())
            raise ValueError(where + msgs)
        except TypeError as e:
            raise ValueError(str(e))
    return out
