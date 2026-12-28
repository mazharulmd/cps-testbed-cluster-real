import hashlib
import json

from cpslib import provenance


def test_checksums_and_missing_files(tmp_path):
    f = tmp_path / "topology.json"
    f.write_bytes(b"grid")
    r = provenance.record(["--out", "/home/me/runs", "--case", "14", "--helics-port=5"], {"pf_server": str(tmp_path / "none")}, {"topology.json": str(f)}, str(tmp_path))
    assert r["inputs_sha256"] == {"topology.json": hashlib.sha256(b"grid").hexdigest()}
    assert r["programs_sha256"] == {"pf_server": None}
    assert r["options"] == ["--case", "14"] and r["packages"]["numpy"]
    assert r["testbed"] == {"commit": None, "modified": None}
    json.dumps(r)


def test_installed_copy_uses_the_version_file(tmp_path):
    (tmp_path / "VERSION.json").write_text('{"commit": "abc", "modified": false}')
    assert provenance.code_version(str(tmp_path)) == {"commit": "abc", "modified": False}
    (tmp_path / "VERSION.json").write_text("")
    assert provenance.code_version(str(tmp_path)) == {"commit": None, "modified": None}
