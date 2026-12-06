"""The build in progress, remembered on Google Drive, so a new molab session carries on with it by itself.

namma.driver keeps <backups>/_settings/last-build.json up to date: the videos, name and settings when a build starts,
the job (its id and job.json) once the videos are hashed, and how it ended (finished, failed). A session that ends
part-way (molab restarted, the sandbox was reclaimed, the process was killed) leaves it "running". The studio then
starts `python -m namma.driver --resume --automatic` by itself as soon as Google Drive is connected: once per session,
at most MAX_AUTO times per build, and only within MAX_AGE of the record's last change, so a build from days ago is
not picked up unasked. stop() ends a build and marks it stopped, so nothing carries on with it unasked.
A running driver re-saves the record every HEARTBEAT seconds (namma.driver), so a second session, such as the app
view opened elsewhere, leaves a live build alone and takes over only when it has gone quiet for STALE seconds.
Standard library only: it runs with the notebook's Python.
"""
import json
import os
import signal
import time
from pathlib import Path

from namma import backup, session
from namma.workspace import read_json, write_json

RECORD = "_settings/last-build.json"  # in the Drive backups folder, next to the remembered Cloudflare token
MAX_AUTO = 3
MAX_AGE = 48 * 3600
# A running driver re-saves its record every HEARTBEAT seconds with its owner (machine:pid:start). A record with an
# owner that was saved less than STALE seconds ago belongs to a build that is alive in some session, so no other
# session carries on with it; once it goes quiet that long, the next session that looks does. (Tests shorten both.)
HEARTBEAT = float(os.environ.get("NAMMA_HEARTBEAT_S", 120))
STALE = float(os.environ.get("NAMMA_STALE_S", 600))


def _path(remote_root, fs_spec):
    fs, prefix = backup.drive_fs(fs_spec)
    return fs, f"{prefix}{remote_root.strip('/')}/{RECORD}"


def read(remote_root, fs_spec="drive"):
    """The remembered build, or None. Raises when Drive cannot be reached."""
    fs, path = _path(remote_root, fs_spec)
    if not fs.exists(path):
        return None
    try:
        return json.loads(fs.cat_file(path))
    except ValueError:  # a damaged record is no record
        return None


def write(record, remote_root, fs_spec="drive"):
    fs, path = _path(remote_root, fs_spec)
    fs.makedirs(path.rsplit("/", 1)[0], exist_ok=True)
    if fs.exists(path):  # Drive keeps two files of the same name side by side; replace, never add
        fs.rm(path)
    with fs.open(path, "wb") as f:
        f.write(json.dumps({**record, "updated": time.time()}, indent=1).encode())


_asked = set()  # (jobs folder, backups folder) pairs this session has looked up
_again = {}     # the same pairs -> when to look again at a build that is alive in another session
elsewhere = None  # that build's record, for the studio to say so


def alive(record):
    """Is the build behind this record running in some session right now? Only a driver that keeps a heartbeat (it
    writes an owner) can tell; a record from an older driver is taken as stopped, as before."""
    return bool(record.get("owner")) and time.time() - record.get("updated", 0) < STALE


def due(jobs_root, remote_root, fs_spec="drive"):
    """The remembered build when this session should carry on with it by itself, else None.

    Cheap enough to ask on every refresh: Drive is read once per session, and only while no build runs here and
    this session has not finished, failed or stopped one. A build alive in another session is looked at again
    every HEARTBEAT seconds (module `elsewhere` holds it meanwhile), and carried on here only once it goes quiet."""
    global elsewhere
    key = (str(jobs_root), remote_root)
    if key in _asked or session.running("namma.driver") or time.time() < _again.get(key, 0):
        return None
    if read_json(Path(jobs_root) / "driver_status.json", {}).get("state") in ("finished", "failed", "stopped"):
        _asked.add(key)
        return None
    try:
        record = read(remote_root, fs_spec)
    except Exception:  # Drive not connected yet, or a passing error: ask again on the next refresh
        return None
    running = bool(record and record.get("videos") and record.get("state") == "running")
    if running and alive(record):
        elsewhere, _again[key] = record, time.time() + HEARTBEAT
        return None
    elsewhere = None
    _asked.add(key)
    if running and record.get("auto_resumes", 0) < MAX_AUTO and time.time() - record.get("updated", 0) < MAX_AGE:
        return record
    return None


def _driver(pid):
    """Is pid a live build driver leading its own process group (a stale pid must never kill anything else)?"""
    try:
        return os.getpgid(pid) == pid and b"driver" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except (OSError, ProcessLookupError):
        return False


def stop(jobs_root, remote_root, fs_spec="drive"):
    """Stop the build on this machine: the driver and its stage process (one process group). The Drive uploader
    finishes what is already queued. Finished stages and checkpoints stay, so Carry on or Build continues from them."""
    root = Path(jobs_root)
    status = read_json(root / "driver_status.json", {})
    pid = status.get("pid")
    if pid and _driver(pid):
        os.killpg(pid, signal.SIGTERM)
    write_json(root / "driver_status.json", {**status, "state": "stopped", "stopped_by_user": True,
                                             "step": "stopped", "updated": time.time()})
    _asked.add((str(jobs_root), remote_root))
    try:
        record = read(remote_root, fs_spec)
        if record and record.get("state") == "running":
            write({**record, "state": "stopped"}, remote_root, fs_spec)
    except Exception:  # without Drive the record cannot carry on by itself anyway
        pass
