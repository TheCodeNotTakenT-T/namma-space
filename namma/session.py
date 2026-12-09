"""This machine's state as the studio notebook shows it: GPU, Google Drive, the GPU environment's setup.

Standard library only: it runs with the notebook's own Python, as does namma.driver, which imports it.
"""
import os
import subprocess
import sys
from pathlib import Path

from namma.workspace import read_json

REPO = Path(__file__).resolve().parents[1]
# molab_setup.sh steps in the order they run; each finished one is a line in setup-logs/<run>/timings.tsv.
SETUP_STEPS = ("preflight", "python", "cuda-environment", "gsplat-source", "ppisp-source", "extensions", "moge",
               "viewer", "gpu-checks")


def running(pattern):
    """Is a process whose command line contains `pattern` alive (Linux /proc)?"""
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if pattern.encode() in cmdline.read_bytes():
                return True
        except OSError:
            continue
    return False


# The Google login, kept next to the studio notebook: molab keeps files there when it resets a sandbox, and it reset
# them six times on 8 Dec, each time asking for a new Google code. The user chose this (8 Dec): the copy stays in their
# own private notebook storage, readable only by whoever can open that notebook. Absent folder (a laptop) = not kept.
# molab brings back after a session reset only the notebook folder's files it already tracks (ones made or uploaded
# through its Files panel), with their newest contents; a file a program creates there is lost (9 Dec: the bundle came
# back updated, the dot-file login and marker files did not). So the kept login is a file made once in the Files
# panel, and it is rewritten in place, never replaced by a new file.
KEPT_LOGIN = Path(os.environ.get("NAMMA_KEPT_LOGIN", "/marimo/namma-drive-login.json"))


def keep_login(live=None, kept=None):
    """Mirror the Google login between pydata-google-auth's cache (`live`) and KEPT_LOGIN: a new or refreshed login is
    kept, and a fresh session without one gets the kept login back. True when a login is in place."""
    if live is None:
        try:
            import pydata_google_auth.cache
        except ImportError:
            return False
        live = pydata_google_auth.cache.READ_WRITE._path
    live, kept = Path(live), Path(kept or KEPT_LOGIN)
    try:
        if live.exists():
            data = live.read_bytes()
            if kept.exists() and kept.read_bytes() != data:
                with open(kept, "r+b") as f:  # same file, so molab keeps tracking it
                    f.write(data)
                    f.truncate()
            elif not kept.exists() and kept.parent.is_dir():
                kept.write_bytes(data)
                os.chmod(kept, 0o600)
            return True
        if kept.exists() and kept.stat().st_size:  # an empty file is a placeholder made in the Files panel
            live.parent.mkdir(parents=True, exist_ok=True)
            live.write_bytes(kept.read_bytes())
            os.chmod(live, 0o600)
            return True
    except OSError:
        return live.exists()
    return False


def drive_connected():
    """molab's Remote storage cell and the studio's sign-in cache the Google login in pydata-google-auth's credentials
    file; a login kept from an earlier session of this notebook is put back first (keep_login)."""
    return keep_login()


def ensure_gdrive_fork():
    """PyPI gdrive_fsspec lacks the multi-chunk resumable-upload fix that multi-GB checkpoints need."""
    import importlib.metadata
    commit = "dd9bb3025b26091d4a29ac4e81cc3d88910203bd"
    try:
        if commit in (importlib.metadata.distribution("gdrive_fsspec").read_text("direct_url.json") or ""):
            return "pinned gdrive_fsspec already installed"
    except importlib.metadata.PackageNotFoundError:
        pass
    spec = f"gdrive_fsspec @ git+https://github.com/marimo-team/gdrive-fsspec@{commit}"
    for cmd in ([sys.executable, "-m", "pip", "install", "--quiet", spec], ["uv", "pip", "install", "--python", sys.executable, spec]):
        try:
            if subprocess.run(cmd, capture_output=True, text=True).returncode == 0:
                return "installed pinned gdrive_fsspec"
        except FileNotFoundError:
            continue
    return "could not install the pinned gdrive_fsspec; large uploads may fail"


def gpu():
    """The GPU's name and memory, or None without an NVIDIA GPU."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.splitlines()[0] if out else None


def setup_state(repo=REPO):
    """state: ready | running | failed | missing, with the newest run's finished steps and log tail.
    Setup logs live in the checkout, which starts empty in every molab session, so a run listed here
    belongs to this session."""
    logs = Path(repo) / "setup-logs"
    runs = sorted(p for p in logs.glob("20*") if p.is_dir()) if logs.exists() else []
    active = running("molab_setup.sh")
    latest = (logs / "LATEST").read_text().strip() if (logs / "LATEST").exists() else None
    if not runs or (active and latest == runs[-1].name):  # nothing yet, or a new run has not made its folder
        return {"state": "running" if active else "missing", "done": [], "steps": SETUP_STEPS, "tail": []}
    run = runs[-1]
    timings = run / "timings.tsv"
    done = [line.split("\t")[0] for line in timings.read_text().splitlines()[1:]] if timings.exists() else []
    log = run / "setup.log"
    tail = log.read_text(errors="replace").splitlines()[-30:] if log.exists() else []
    if latest != run.name:
        state = "running" if active else "failed"  # stopped before finishing: restart, out of memory
    elif read_json(run / "report.json", {}).get("overall") == "pass" and (Path(repo) / ".venv/bin/python").exists():
        state = "ready"
    else:
        state = "failed"
    archive = logs / f"namma-setup-{run.name}.tar.gz"
    return {"state": state, "run": run.name, "done": done, "steps": SETUP_STEPS, "tail": tail,
            "archive": str(archive) if archive.exists() else None}


def start_setup(repo=REPO, rebuild=False):
    """Install the GPU environment in the background: compiled builds from Drive first (if connected), then
    molab_setup.sh. Its own session keeps it alive if the notebook kernel restarts."""
    if running("molab_setup.sh"):
        return
    repo = Path(repo)
    (repo / "setup-logs").mkdir(exist_ok=True)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in (str(repo), os.environ.get("PYTHONPATH", "")) if p)}
    pull = f'"{sys.executable}" -m namma.backup cache-pull; ' if drive_connected() else ""
    command = pull + "exec bash molab_setup.sh" + (" --rebuild" if rebuild else "")
    with open(repo / "setup-logs" / "launch.log", "ab") as log:
        subprocess.Popen(["bash", "-c", command], cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=log,
                         stderr=subprocess.STDOUT, start_new_session=True)
