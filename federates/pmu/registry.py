#!/usr/bin/env python3
"""The PMU registry: which PMUs exist, where they are and what their channels mean (C3).

A YAML file, see config/pmus.example.yaml:

    grid: ieee14              # optional: grid model the buses belong to; needed for state estimation
    nominal_hz: 60            # 50 or 60
    rate: 30                  # frames per second
    pmus:
      - id: 2                 # C37.118 ID code
        name: Substation 2
        bus: 2
        address: 127.0.0.1:4712
        channels:
          - {name: V2, kind: V, scale: 1.0}             # phasor * scale = per unit
          - {name: I2-1, kind: I, to: 1, scale: 1.0}    # current leaving bus 2 towards bus 1

Make one for a grid of the testbed:  python federates/pmu/registry.py ieee14 > my-pmus.yaml"""
import os
import sys
from typing import List, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RATES = {50: (10, 25, 50, 100), 60: (10, 12, 15, 20, 30, 60, 120)}      # C37.118.1, with the optional doubles


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Channel(Strict):
    name: str = Field(..., min_length=1, max_length=16)     # as in the PMU's configuration
    kind: Literal["V", "I"]
    to: Optional[int] = None                                # I: far end of the line
    scale: float = Field(1.0, gt=0)                         # raw value -> per unit

    @model_validator(mode="after")
    def _far_end(self):
        if (self.kind == "I") != (self.to is not None):
            raise ValueError("a current channel needs 'to' (the far end of its line), a voltage channel has none")
        return self


class Pmu(Strict):
    id: int = Field(..., ge=1, le=65534)
    name: str = Field(..., min_length=1, max_length=40)
    bus: int = Field(..., ge=1)
    address: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9.:\[\]_-]+:[0-9]{1,5}$")
    channels: List[Channel] = Field(..., min_length=1, max_length=64)

    @model_validator(mode="after")
    def _names(self):
        names = [c.name for c in self.channels]
        if len(set(names)) != len(names):
            raise ValueError(f"PMU {self.id}: channel names must differ")
        return self

    def scaled(self, frame):
        """The frame in per unit, with the channels of the registry only."""
        ph = {c.name: frame.phasors[c.name] * c.scale for c in self.channels if c.name in frame.phasors}
        return type(frame)(frame.pmu, frame.t, ph, frame.freq, frame.rocof, frame.quality)

    def voltage(self):
        return next((c.name for c in self.channels if c.kind == "V"), None)


class Registry(Strict):
    grid: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{1,48}$")
    nominal_hz: Literal[50, 60] = 60
    rate: int = Field(30, ge=1, le=120)
    pmus: List[Pmu] = Field(..., min_length=1, max_length=500)

    @model_validator(mode="after")
    def _check(self):
        for what in ("id", "bus"):
            seen = [getattr(p, what) for p in self.pmus]
            twice = {x for x in seen if seen.count(x) > 1}
            if twice:
                raise ValueError(f"{what} {min(twice)} is used by more than one PMU")
        if self.rate not in RATES[self.nominal_hz]:
            raise ValueError(f"{self.rate} frames/s is not a rate for {self.nominal_hz} Hz; "
                             f"use one of {', '.join(map(str, RATES[self.nominal_hz]))}")
        return self

    def by_id(self):
        return {p.id: p for p in self.pmus}


def parse(text):
    """Registry from YAML text; ValueError with a readable message."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ValueError(f"not valid YAML: {e}")
    if not isinstance(doc, dict):
        raise ValueError("the registry must be a mapping with a list 'pmus'")
    try:
        return Registry(**doc)
    except ValidationError as e:
        raise ValueError("; ".join(f"{'.'.join(map(str, x['loc'])) or 'registry'}: {x['msg']}" for x in e.errors()))


def for_grid(grid, topology, nominal_hz=60, rate=30, placement=1, base_port=14712):
    """A registry with the testbed's PMU placement for a grid, for the software PMUs on this computer."""
    from cpslib.network import Network
    from cpslib.placement import optimal_placement
    from cpslib.pmu import PmuLayout
    layout = PmuLayout(Network(topology), optimal_placement(Network(topology), placement)[0])
    pmus = []
    for p, pm in enumerate(layout.pmus):
        names, channels = layout.channel_names(p), []
        for k, (name, (kind, br, end)) in enumerate(zip(names, pm["channels"])):
            far = None
            if kind == "I":
                far = layout.net.bus_ids[layout.net.t[br] if end == "from" else layout.net.f[br]]
                name += "abcdefgh"[names[:k].count(name)] if names.count(name) > 1 else ""      # parallel lines
            channels.append(Channel(name=name, kind=kind, to=far))
        pmus.append(Pmu(id=pm["bus"], name=f"PMU {pm['bus']}", bus=pm["bus"], address=f"127.0.0.1:{base_port + p}", channels=channels))
    return Registry(grid=grid, nominal_hz=nominal_hz, rate=rate, pmus=pmus)


def dump(registry):
    return yaml.safe_dump(registry.model_dump(exclude_none=True), sort_keys=False, default_flow_style=None, width=110)


if __name__ == "__main__":
    import json
    from cpslib import grids
    grid = sys.argv[1] if len(sys.argv) > 1 else "ieee14"
    hz = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    print(f"# PMU registry for {grid}, made by federates/pmu/registry.py")
    print(dump(for_grid(grid, json.load(open(os.path.join(grids.grid_dir(grid), "topology.json"))), hz, 25 if hz == 50 else 30)), end="")
