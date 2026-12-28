"""The common form of a PMU measurement, whatever it comes from (C1)."""
from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class Quality:
    valid: bool = True          # the PMU trusts its data
    synced: bool = True         # its clock is locked to GPS (or another UTC source)
    time_error_s: float = 0.0   # largest clock error it reports

    @property
    def usable(self):
        return self.valid and self.synced and self.time_error_s <= 1e-3


@dataclass
class Frame:
    pmu: int                                    # ID code of the PMU
    t: float                                    # measurement time, seconds UTC since 1970
    phasors: Dict[str, complex]                 # channel name -> phasor
    freq: Optional[float] = None                # Hz
    rocof: Optional[float] = None               # Hz/s
    quality: Quality = field(default_factory=Quality)

    def to_json(self):
        q = self.quality
        return {"pmu": self.pmu, "t": round(self.t, 6), "ph": {k: [v.real, v.imag] for k, v in self.phasors.items()},
                "f": self.freq, "df": self.rocof, "q": [int(q.valid), int(q.synced), q.time_error_s]}

    @classmethod
    def from_json(cls, d):
        valid, synced, error = d.get("q", [1, 1, 0.0])
        return cls(int(d["pmu"]), float(d["t"]), {k: complex(*v) for k, v in d["ph"].items()}, d.get("f"), d.get("df"),
                   Quality(bool(valid), bool(synced), float(error)))
