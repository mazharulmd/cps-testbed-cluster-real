"""What produced a result: code version, program and package versions, input checksums.

Written to provenance.json in every run folder. Host names and user names are left out, so a run
folder can be shared as it is."""
import hashlib, importlib.metadata, json, os, platform, subprocess, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def sha256(path):
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def code_version(root=ROOT):
    """Commit of the testbed. An installed copy has no git history: the installer leaves VERSION.json."""
    try:
        with open(os.path.join(root, "VERSION.json")) as fh:
            v = json.load(fh)
        return {"commit": v.get("commit"), "modified": v.get("modified")}
    except (OSError, ValueError, AttributeError):
        pass
    if not os.path.exists(os.path.join(root, ".git")):
        return {"commit": None, "modified": None}

    def git(*args):
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=True, timeout=10).stdout
    try:
        return {"commit": git("rev-parse", "HEAD").strip(),
                "modified": bool(git("status", "--porcelain", "--", "federates", "cases", "gridpack", "ns3-scratch").strip())}
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "modified": None}


def package_versions(names=("helics", "numpy", "scipy", "PyYAML", "fastapi", "pydantic")):
    out = {}
    for name in names:
        try:
            out[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pass
    return out


def shared_options(argv, local=("--out", "--helics-port")):
    """The options that define the experiment, without the folder and port of this machine."""
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
        elif a in local:
            skip = True
        elif a.split("=", 1)[0] not in local:
            out.append(a)
    return out


def record(argv, programs, inputs, root=ROOT):
    """argv: the runner's own options; programs and inputs: {name: path}."""
    return {"testbed": code_version(root), "options": shared_options(argv),
            "python": platform.python_version(), "platform": f"{platform.system()} {platform.machine()}",
            "packages": package_versions(),
            "programs_sha256": {n: sha256(p) for n, p in programs.items()},
            "inputs_sha256": {n: sha256(p) for n, p in inputs.items()}}


if __name__ == "__main__":      # used by the installer: provenance.py <repository> > VERSION.json
    print(json.dumps(code_version(sys.argv[1] if len(sys.argv) > 1 else ROOT)))
