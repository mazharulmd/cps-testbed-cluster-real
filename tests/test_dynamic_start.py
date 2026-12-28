"""The dynamic simulation starts from the testbed's own power flow, limits included."""
import json

import numpy as np
import pytest

from cpslib import gridpack
from cpslib.network import Network


@pytest.mark.parametrize("case", [14, 30, 39, 57, 118, 300])
def test_gridpack_start_reproduces_the_limited_power_flow(case, repo_root, tmp_path, monkeypatch):
    """GridPACK's one-way limit switching diverges on IEEE 39, so it must be off and the
    setpoints it gets must give the limited operating point without it."""
    folder = repo_root / "cases" / f"ieee{case}"
    topo = json.loads((folder / "topology.json").read_text())
    before = json.dumps(topo)
    net = Network(topo)
    written = {}
    monkeypatch.setattr(gridpack, "write_raw", lambda path, t, **kw: written.update(topo=t))
    monkeypatch.setattr(gridpack.GridPackDynamicSolver, "_start", lambda *a, **k: None)
    solver = gridpack.GridPackDynamicSolver(net, topo, str(tmp_path), str(folder), 1.0, 1 / 30)
    assert "<qlim>0</qlim>" in (tmp_path / "input.xml").read_text()
    expected, _, ok = net.solve_pf(qlim=True)
    assert ok
    start, _, ok = Network(written["topo"]).solve_pf(qlim=False)
    assert ok and np.max(np.abs(start - expected)) < 1e-6
    assert np.allclose(solver.V0, expected)
    for bus, vset in solver.vg0.items():      # exciter references are relative to this voltage
        assert vset == pytest.approx(abs(expected[net.idx[bus]]), abs=1e-6)
    assert json.dumps(topo) == before
