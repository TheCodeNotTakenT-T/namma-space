"""Start or resume building a space from the studio notebook: one detached process per click.

Runs with the notebook's Python (it holds molab's Google Drive login) and drives the GPU venv:
  1. wait for the GPU environment if its setup is still installing,
  2. copy the videos from Drive (sessions start empty),
  3. create the job (named after the videos' content, so every session finds the same backups),
  4. restore whatever is already verified on Drive, then start one uploader per job,
  5. run the ~10 minute smoke test (first 20 s of the first video, tiny settings) unless it already passed,
  6. run or resume the full job: frames, cameras, depth, splats, collision, result, website,
  7. put the website online (namma.publish) when the studio passed a Cloudflare token (CLOUDFLARE_API_TOKEN).
Progress goes to <jobs-root>/driver_status.json; each job keeps its own status.json and publish.json.

    python -m namma.driver --videos "Namma/01_hall.mp4" "Namma/02_lab.mp4" --title "Gyan Mandir" \
        --venv-python .venv/bin/python
"""
import argparse
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

from namma import backup, publish, session
from namma.workspace import read_json, write_json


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


def _fetch(root, videos, fs_spec):
    """Copy the Drive videos into <jobs-root>/_incoming, numbered in walking order."""
    local = []
    for k, remote in enumerate(videos, 1):
        name = Path(remote).name

        def progress(done, total, k=k, name=name):
            _status(root, step=f"copying video {k} of {len(videos)} from Google Drive: {name}, "
                               f"{done / 2**20:,.0f} of {total / 2**20:,.0f} MB")
        local.append(backup.fetch_video(remote, root / "_incoming" / f"{k:02d}-{name}", fs_spec, progress)["video"])
    return local


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m namma.driver")
    parser.add_argument("--videos", nargs="+", required=True,
                        help="video paths on Google Drive in walking order (files on this machine with --local)")
    parser.add_argument("--title", help="the space's name, shown in the viewer")
    parser.add_argument("--jobs-root", default="/opt/namma-jobs")
    parser.add_argument("--remote-root", default="NammaSpaceBackups")
    parser.add_argument("--venv-python", required=True)
    parser.add_argument("--skip-smoke", action="store_true")
    parser.add_argument("--local", action="store_true", help="the videos are files on this machine")
    parser.add_argument("--fs", default="drive")
    parser.add_argument("--settings", help="JSON overrides for a new job")
    args = parser.parse_args(argv)
    token = os.environ.pop("CLOUDFLARE_API_TOKEN", "").strip()  # for publishing only; never passed to the GPU work
    repo = str(Path(__file__).resolve().parents[1])
    root = Path(args.jobs_root)
    root.mkdir(parents=True, exist_ok=True)
    write_json(root / "driver_status.json", {"state": "running", "step": "starting", "videos": args.videos,
                                             "title": args.title, "started": time.time(), "updated": time.time()})
    try:
        _wait_for_setup(root, repo)
        videos = args.videos if args.local else _fetch(root, args.videos, args.fs)
        _status(root, step="creating the job (hashing the videos)")
        cmd = [args.venv_python, "-m", "namma", "prepare", "--videos", *videos, "--jobs-root", str(root)]
        cmd += ["--title", args.title] if args.title else []
        cmd += ["--settings", args.settings] if args.settings else []
        prepared = subprocess.run(cmd, cwd=repo, env=venv_env(), capture_output=True, text=True)
        if prepared.returncode:
            raise RuntimeError("prepare failed:\n" + prepared.stdout[-2000:] + prepared.stderr[-4000:])
        info = json.loads(prepared.stdout.strip().splitlines()[-1])
        _status(root, job=info["job"], smoke_job=info["smoke_job"], job_id=info["job_id"], title=info["title"])
        jobs = [(info["smoke_job"], f"{args.remote_root}/{info['job_id']}-smoke"), (info["job"], f"{args.remote_root}/{info['job_id']}")]
        backup.ensure_folders([args.remote_root] + [remote for _, remote in jobs], args.fs)
        try:  # keep this session's compiled gsplat so the next session's setup skips compiling
            _status(root, step="saving the compiled GPU builds to Drive", cache=backup.cache_sync(
                "/opt/namma-cache", f"{args.remote_root}/_build-cache", "push", args.fs))
        except Exception as error:
            _status(root, cache_error=f"{type(error).__name__}: {error}")
        for job, remote in jobs:
            _status(root, step=f"restoring backups for {Path(job).name}")
            try:
                restored = backup.restore(job, remote, args.fs)
                _status(root, **{f"restored_{Path(job).name}": restored})
            except Exception as error:  # a failed restore only means more recomputation
                _status(root, **{f"restore_error_{Path(job).name}": f"{type(error).__name__}: {error}"})
            _uploader(job, remote, args.fs, repo)
        smoke_state = read_json(Path(info["smoke_job"]) / "status.json", {}).get("state")
        if not args.skip_smoke and smoke_state != "finished":
            _status(root, step="smoke test: the first 20 s of the first video through every stage, tiny settings")
            if _run_stage_process(args.venv_python, info["smoke_job"], repo, "driver-run.log"):
                error = read_json(Path(info["smoke_job"]) / "status.json", {}).get("error")
                raise RuntimeError(f"Smoke test failed, full run not started: {error}")
        _status(root, step="building the space")
        if _run_stage_process(args.venv_python, info["job"], repo, "driver-run.log"):
            error = read_json(Path(info["job"]) / "status.json", {}).get("error")
            raise RuntimeError(f"Reconstruction failed: {error}")
        if token:
            _status(root, step="putting the space online")
            try:
                publish.run(info["job"], token, jobs[1][1], args.fs)
            except Exception as error:  # the space is built; the studio shows this and offers to try again
                _status(root, publish_error=f"{type(error).__name__}: {error}")
        _status(root, state="finished", step="done; the last Drive uploads finish in the background")
        return 0
    except Exception as error:
        _status(root, state="failed", error=f"{type(error).__name__}: {error}", traceback=traceback.format_exc()[-4000:])
        return 1


if __name__ == "__main__":
    sys.exit(main())
