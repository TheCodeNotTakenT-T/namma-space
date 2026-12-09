"""Start or resume building a space from the studio notebook: one detached process per click.

Runs with the notebook's Python (it holds molab's Google Drive login) and drives the GPU venv:
  1. copy the videos from Drive (sessions start empty), while the GPU environment may still be installing,
  2. create the job (named after the videos' content, so every session finds the same backups),
  3. restore whatever is already verified on Drive, then start one uploader per job,
  4. run the ~10 minute smoke test (first 20 s of the first video, tiny settings) unless it already passed,
  5. run or resume the full job: frames, cameras, depth, splats, collision, result, website,
  6. put the website online (namma.publish) when the studio passed a Cloudflare token (CLOUDFLARE_API_TOKEN).
The build is remembered on Drive (namma.resume). `--resume` carries on with it, in this session or a new one: when
the job's keyframes are already on Drive it restores the job without copying the videos again and skips the smoke
test. One driver runs per machine (a lock in the jobs folder).
Progress goes to <jobs-root>/driver_status.json; each job keeps its own status.json and publish.json.

    python -m namma.driver --videos "Namma/01_hall.mp4" "Namma/02_lab.mp4" --title "Gyan Mandir" \
        --venv-python .venv/bin/python
    python -m namma.driver --resume --venv-python .venv/bin/python
"""
import argparse
import fcntl
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from namma import backup, publish, resume, session
from namma.config import Config
from namma.workspace import Workspace, read_json, write_json

REPO = str(Path(__file__).resolve().parents[1])
OWNER = f"{socket.gethostname()}:{os.getpid()}:{int(time.time())}"  # this driver, in the build's record on Drive
_RECORD_LOCK = threading.Lock()  # one record write at a time (Drive replaces a file by deleting and re-creating it)


def _status(root, **fields):
    current = read_json(root / "driver_status.json", {})
    current.update(fields, updated=time.time())
    write_json(root / "driver_status.json", current)


def notebook_env(repo):
    """The notebook's own environment (Drive login, gdrive_fsspec) with this repository importable."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (repo, env.get("PYTHONPATH", "")) if p)
    return env


def venv_env():
    """molab sets PYTHONPATH/PYTHONSAFEPATH for its own Python; they break the GPU venv."""
    return {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSAFEPATH", "PYTHONHOME")}


def _uploader(job, remote, fs_spec, repo):
    log = open(Path(job) / "logs" / "uploader.log", "ab")
    return subprocess.Popen([sys.executable, "-m", "namma.backup", "upload", "--job", job, "--remote", remote, "--fs", fs_spec],
                            cwd=repo, env=notebook_env(repo), stdin=subprocess.DEVNULL, stdout=log,
                            stderr=subprocess.STDOUT, start_new_session=True)


def _run_stage_process(venv_py, job, repo, log_name):
    with open(Path(job) / "logs" / log_name, "ab") as log:
        return subprocess.run([venv_py, "-m", "namma", "run", "--job", job], cwd=repo, env=venv_env(),
                              stdout=log, stderr=subprocess.STDOUT).returncode


def _wait_for_setup(root, repo):
    while (state := session.setup_state(repo)["state"]) == "running":
        _status(root, step="waiting for the GPU environment to finish installing")
        time.sleep(15)
    if state != "ready":
        raise RuntimeError(f"The GPU environment is not ready (setup {state}); prepare it first")


# A single video file larger than this is refused before it is copied (8 Dec: a 5.15 GB Auditorium video reset the
# molab sandbox four times, each within minutes of its copy starting; clips of up to 2.7 GB, 8 GB in all, never did).
# NAMMA_MAX_VIDEO_GB overrides it on a machine with room to spare.
MAX_VIDEO_BYTES = int(float(os.environ.get("NAMMA_MAX_VIDEO_GB", "4")) * 1e9)


def check_video_sizes(sizes, limit=None):
    """Raise before anything is copied when a video is too large for this machine; sizes maps name -> bytes."""
    limit = MAX_VIDEO_BYTES if limit is None else limit
    big = {name: size for name, size in sizes.items() if size > limit}
    if big:
        listed = ", ".join(f"{name} ({size / 1e9:.1f} GB)" for name, size in big.items())
        raise RuntimeError(f"Too large to copy here: {listed}. Each video must be under {limit / 1e9:.0f} GB on this "
                           "machine: export it at 1080p or a lower bitrate, or split it into parts named in walking "
                           "order (01_a.mp4, 02_b.mp4, ...), then build again.")


def _fetch(root, videos, fs_spec):
    """Copy the Drive videos into <jobs-root>/_incoming, numbered in walking order."""
    fs, prefix = backup.drive_fs(fs_spec)
    check_video_sizes({Path(v).name: int(fs.info(prefix + v.strip("/"))["size"]) for v in videos})
    local = []
    for k, remote in enumerate(videos, 1):
        name = Path(remote).name

        def progress(done, total, k=k, name=name):
            _status(root, step=f"copying video {k} of {len(videos)} from Google Drive: {name}, "
                               f"{done / 2**20:,.0f} of {total / 2**20:,.0f} MB")
        local.append(backup.fetch_video(remote, root / "_incoming" / f"{k:02d}-{name}", fs_spec, progress)["video"])
    return local


def _remember(root, args, record):
    """Keep the build's record on Drive up to date (namma.resume). A build never fails for it."""
    problem = None
    with _RECORD_LOCK:
        for attempt in range(3):
            try:
                resume.write(dict(record), args.remote_root, args.fs)
                return
            except Exception as error:
                problem = f"{type(error).__name__}: {error}"
                time.sleep(3 * (attempt + 1))
    _status(root, record_error=problem)


def _heartbeat(root, args, record):
    """While this build runs, re-save its record every resume.HEARTBEAT seconds, so another session sees it alive and
    leaves it alone (namma.resume.due). It stops for good once the record on Drive is no longer this build's running
    record: the build ended here, someone pressed Stop, or another session's build took the record over. It writes
    only heartbeat.json locally (driver_status.json is the main thread's alone)."""
    def beat():
        while True:
            time.sleep(resume.HEARTBEAT)
            try:
                current = resume.read(args.remote_root, args.fs)
            except Exception:  # Drive unreachable for now: try again on the next beat
                continue
            with _RECORD_LOCK:
                mine = dict(record)
                if (mine.get("state") != "running" or not current or current.get("owner") != OWNER
                        or current.get("state") != "running"):
                    write_json(root / "heartbeat.json", {"state": "stopped", "time": time.time(),
                                                         "record_owner": (current or {}).get("owner")})
                    return
                try:
                    resume.write(mine, args.remote_root, args.fs)
                    write_json(root / "heartbeat.json", {"state": "beating", "time": time.time()})
                except Exception as error:
                    write_json(root / "heartbeat.json", {"state": "error", "time": time.time(),
                                                         "error": f"{type(error).__name__}: {error}"})
    threading.Thread(target=beat, name="heartbeat", daemon=True).start()


def _restore(root, job, remote, fs_spec):
    _status(root, step=f"restoring backups for {Path(job).name}")
    try:
        _status(root, **{f"restored_{Path(job).name}": backup.restore(job, remote, fs_spec)})
    except Exception as error:  # a failed restore only means more recomputation
        _status(root, **{f"restore_error_{Path(job).name}": f"{type(error).__name__}: {error}"})


def _carry_on(root, args, record):
    """A remembered build: when its keyframes are verified on Drive, restore the job and skip both the videos (an hour
    of footage is many GB to copy and hash again) and the smoke test (it reads the first video; the job got past it
    before, and the engine passed its GPU checks). Returns the job's info, or None to start from the videos."""
    job_id, job_json = record.get("job_id"), record.get("job")
    if not job_id or not job_json:
        return None
    job = root / job_id
    if not (job / "job.json").exists():
        write_json(job / "job.json", job_json)
    _status(root, job=str(job), smoke_job=str(root / f"{job_id}-smoke"), job_id=job_id, title=job_json.get("title"))
    remote = f"{args.remote_root}/{job_id}"
    backup.ensure_folders([args.remote_root, remote], args.fs)
    _restore(root, job, remote, args.fs)
    if not Workspace(job).is_done("frames", Config.from_dict(job_json["config"], stored=True).stage_hash("frames")):
        return None
    _uploader(str(job), remote, args.fs, REPO)
    return {"job_id": job_id, "job": str(job), "smoke_job": str(root / f"{job_id}-smoke"),
            "title": job_json.get("title"), "carried_on": True}


def _from_videos(root, args, record):
    """Copy the videos, create the job and its smoke test, restore both from Drive and start their uploaders."""
    videos = record["videos"] if record.get("local") else _fetch(root, record["videos"], args.fs)
    _wait_for_setup(root, REPO)
    _status(root, step="creating the job (hashing the videos)")
    cmd = [args.venv_python, "-m", "namma", "prepare", "--videos", *videos, "--jobs-root", str(root)]
    cmd += ["--title", record["title"]] if record.get("title") else []
    cmd += ["--settings", record["settings"]] if record.get("settings") else []
    prepared = subprocess.run(cmd, cwd=REPO, env=venv_env(), capture_output=True, text=True)
    if prepared.returncode:
        raise RuntimeError("prepare failed:\n" + prepared.stdout[-2000:] + prepared.stderr[-4000:])
    info = json.loads(prepared.stdout.strip().splitlines()[-1])
    _status(root, job=info["job"], smoke_job=info["smoke_job"], job_id=info["job_id"], title=info["title"])
    record.update(job_id=info["job_id"], job=read_json(Path(info["job"]) / "job.json"))
    _remember(root, args, record)
    jobs = [(info["smoke_job"], f"{args.remote_root}/{info['job_id']}-smoke"), (info["job"], f"{args.remote_root}/{info['job_id']}")]
    backup.ensure_folders([args.remote_root] + [remote for _, remote in jobs], args.fs)
    for job, remote in jobs:
        _restore(root, job, remote, args.fs)
        _uploader(job, remote, args.fs, REPO)
    return info


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m namma.driver")
    parser.add_argument("--videos", nargs="+",
                        help="video paths on Google Drive in walking order (files on this machine with --local)")
    parser.add_argument("--resume", action="store_true", help="carry on with the build remembered on Drive")
    parser.add_argument("--automatic", action="store_true", help="with --resume: the studio started it by itself")
    parser.add_argument("--title", help="the space's name, shown in the viewer")
    parser.add_argument("--jobs-root", default="/opt/namma-jobs")
    parser.add_argument("--remote-root", default="NammaSpaceBackups")
    parser.add_argument("--venv-python", required=True)
    parser.add_argument("--skip-smoke", action="store_true")
    parser.add_argument("--local", action="store_true", help="the videos are files on this machine")
    parser.add_argument("--fs", default="drive")
    parser.add_argument("--settings", help="JSON overrides for a new job")
    args = parser.parse_args(argv)
    if not args.resume and not args.videos:
        parser.error("give --videos, or --resume to carry on with the remembered build")
    token = os.environ.pop("CLOUDFLARE_API_TOKEN", "").strip()  # for publishing only; never passed to the GPU work
    root = Path(args.jobs_root)
    root.mkdir(parents=True, exist_ok=True)
    lock = open(root / "driver.lock", "a")  # held until this process ends, however it ends
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("A build is already running on this machine; its progress is in driver_status.json")
        return 0
    write_json(root / "driver_status.json", {"state": "running", "step": "starting", "pid": os.getpid(),
                                             "resumed": args.resume, "started": time.time(), "updated": time.time()})
    record = None
    try:
        if args.resume:
            record = resume.read(args.remote_root, args.fs)
            if not record or not record.get("videos"):
                raise RuntimeError("There is no build to carry on with: choose the videos and press Build")
            record["resumes"] = record.get("resumes", 0) + 1
            record["auto_resumes"] = record.get("auto_resumes", 0) + (1 if args.automatic else 0)
        else:
            record = {"videos": args.videos, "title": args.title, "settings": args.settings, "local": args.local,
                      "resumes": 0, "auto_resumes": 0, "first_started": time.time()}
        record.update(state="running", error=None, owner=OWNER)
        _status(root, videos=record["videos"], title=record.get("title"))
        _remember(root, args, record)
        _heartbeat(root, args, record)
        info = _carry_on(root, args, record) if args.resume else None
        if info:
            _status(root, carried_on=True)
            _wait_for_setup(root, REPO)
        else:
            info = _from_videos(root, args, record)
        try:  # keep this session's compiled gsplat so the next session's setup skips compiling
            _status(root, step="saving the compiled GPU builds to Drive", cache=backup.cache_sync(
                "/opt/namma-cache", f"{args.remote_root}/_build-cache", "push", args.fs))
        except Exception as error:
            _status(root, cache_error=f"{type(error).__name__}: {error}")
        smoke_state = read_json(Path(info["smoke_job"]) / "status.json", {}).get("state")
        if not args.skip_smoke and not info.get("carried_on") and smoke_state != "finished":
            _status(root, step="smoke test: the first 20 s of the first video through every stage, tiny settings")
            if _run_stage_process(args.venv_python, info["smoke_job"], REPO, "driver-run.log"):
                error = read_json(Path(info["smoke_job"]) / "status.json", {}).get("error")
                raise RuntimeError(f"Smoke test failed, full run not started: {error}")
        _status(root, step="building the space")
        if _run_stage_process(args.venv_python, info["job"], REPO, "driver-run.log"):
            error = read_json(Path(info["job"]) / "status.json", {}).get("error")
            raise RuntimeError(f"Reconstruction failed: {error}")
        if token:
            _status(root, step="putting the space online")
            try:
                publish.run(info["job"], token, f"{args.remote_root}/{info['job_id']}", args.fs)
            except Exception as error:  # the space is built; the studio shows this and offers to try again
                _status(root, publish_error=f"{type(error).__name__}: {error}")
        _status(root, state="finished", step="done; the last Drive uploads finish in the background")
        record.update(state="finished")
        _remember(root, args, record)
        return 0
    except Exception as error:
        _status(root, state="failed", error=f"{type(error).__name__}: {error}", traceback=traceback.format_exc()[-4000:])
        if record is not None:
            record.update(state="failed", error=f"{type(error).__name__}: {error}"[:2000])
            _remember(root, args, record)
        return 1


if __name__ == "__main__":
    sys.exit(main())
