"""Batch studies: one scenario repeated with different random seeds, for one or several values of
one setting. The result is the mean of each measure with its 95 % confidence interval."""
import json
import os
import re

import numpy as np
from scipy.stats import t as student

def _response(s):
    return (s.get("dynamics") or {}).get("response") or {}


MEASURES = {
    "violation_s": ("Outside the voltage limits (s)", lambda s: s["grid"]["true_violation_time_s"]),
    "chi2_rate": ("Frames with a chi-square alarm in the attack (%)", lambda s: s["attack"].get("detection_rate_pct")),
    "chi2_time": ("Time to detect, chi-square (s)", lambda s: s["attack"].get("time_to_detect_s")),
    "checks_time": ("Time to detect, checks over time (s)", lambda s: min((c["time_to_detect_s"] for c in s.get("checks", {}).values()
                                                                       if c["time_to_detect_s"] is not None), default=None)),
    "false_alarms": ("False alarms (%)", lambda s: s["control_center"]["false_alarm_rate_pct"]),
    "observable": ("Fully observable (%)", lambda s: s["control_center"]["observable_pct"]),
    "delivery": ("Frames delivered (%)", lambda s: 100 * s["network"]["delivery_ratio"]),
    "error": ("Mean estimation error (pu)", lambda s: s["control_center"]["se_mean_abs_err_pu"]),
    "f_min": ("Lowest frequency (Hz)", lambda s: (s.get("dynamics") or {}).get("f_min_hz")),
    "angle_max": ("Largest rotor angle (degrees)", lambda s: _response(s).get("angle_max")),
    "in_step": ("Runs with all generators in step (%)", lambda s: None if _response(s).get("in_step") is None else 100.0 * _response(s)["in_step"]),
    "rocof": ("Fastest change of frequency (Hz/s)", lambda s: None if _response(s).get("rocof") is None else abs(_response(s)["rocof"])),
}
SETTING = re.compile(r"^(network|attack|event|pmu|control|dynamics)\.[a-z_]+$|^(duration|grid_step)$")


def with_value(scenario, setting, value):
    """The scenario (nested dict) with one setting changed."""
    out = json.loads(json.dumps(scenario))
    at = out
    *path, last = setting.split(".")
    for k in path:
        at = at.setdefault(k, {})
    at[last] = value
    return out


def mean_ci(values):
    """Mean, half width of the 95 % confidence interval (None below two values), n."""
    v = np.array([x for x in values if x is not None], float)
    if not len(v):
        return {"mean": None, "ci": None, "n": 0}
    half = float(student.ppf(0.975, len(v) - 1) * v.std(ddof=1) / np.sqrt(len(v))) if len(v) > 1 else None
    return {"mean": round(float(v.mean()), 6), "ci": None if half is None else round(half, 6), "n": len(v)}


def result(study, results_dir):
    """Per value of the setting: how many runs are done, and each measure."""
    rows = []
    for value in study["values"]:
        cells = [c for c in study["cells"] if c["value"] == value]
        found = []
        for c in cells:
            try:
                with open(os.path.join(results_dir, c.get("run_id") or "-", "summary.json")) as fh:
                    found.append(json.load(fh))
            except (OSError, ValueError):
                pass
        rows.append({"value": value, "runs": len(cells), "done": len(found), "failed": sum(c["status"] in ("failed", "cancelled") for c in cells),
                     "measures": {k: mean_ci([f(s) for s in found]) for k, (_, f) in MEASURES.items()}})
    return dict(study, rows=rows, labels={k: v[0] for k, v in MEASURES.items()})
