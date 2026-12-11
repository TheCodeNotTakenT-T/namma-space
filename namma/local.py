"""Build a space on this machine from video files: no notebook, no Google Drive, no Molab. This is the one-command run
for a GPU machine we cannot log in to (the organisers'); build_space.sh installs the GPU environment and then calls it.

    python -m namma.local VIDEO_OR_FOLDER ... [--title NAME] [--out DIR] [--settings JSON] [--no-smoke]
                                              [--keep-low-score]

Videos join into one space in walking order: name them 01_..., 02_...; a folder gives its videos sorted by name
(02 before 10). The same videos always make the same job, so running the same command again carries on where it
stopped: finished stages are skipped and training resumes from its last checkpoint. One status line is printed per
stage and at most one a minute while a stage runs; each stage's full log is in <job>/logs. The website is
<job>/site (for any static host) and <job>/site.zip; with CLOUDFLARE_API_TOKEN set it also goes online
(namma.publish). The exit status is 0 only when the website was built.
"""
import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from namma.workspace import read_json

REPO = Path(__file__).resolve().parents[1]
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".m2ts", ".3gp"}
STATIONS = {"frames": "frames", "sfm": "cameras", "priors": "depth", "train": "splats", "mesh": "collision",
            "export": "result", "places": "places", "site": "website"}
TESTED_GPU_GIB = 96  # every full build so far ran on molab's RTX PRO 6000
POLL = 5.0           # seconds between looks at a running job's status.json


def _natural(name):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name.lower())]


def find_videos(paths):
    """Video files in walking order: files in the order given; a folder's videos sorted by name, numbers as numbers."""
    found = []
    for path in map(Path, paths):
        if path.is_dir():
            inside = sorted((p for p in path.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_SUFFIXES
                             and not p.name.startswith(".")), key=lambda p: _natural(p.name))
            if not inside:
                raise ValueError(f"No videos in {path} (looked for {', '.join(sorted(VIDEO_SUFFIXES))})")
            found += inside
        elif path.is_file():
            found.append(path)
        else:
            raise ValueError(f"Not found: {path}")
    resolved = [p.resolve() for p in found]
    if len(set(resolved)) != len(resolved):
        raise ValueError("The same video is listed twice")
    return resolved


def describe(status):
    """One line for a job's status.json: the station and what it is doing."""
    stage, message = status.get("stage"), (status.get("message") or "").strip()
    if status.get("state") == "finished":
        return "finished"
    if not stage:  # between stages, or the pipeline's own note
        return message or None
    station = STATIONS.get(stage, stage)
    return f"{station}: {message}" if message else station


def watch(proc, job, label, out=print, every=None, quiet=60.0):
    """Wait for proc, printing the job's status line when the stage changes, and at most every `quiet` seconds while
    only its numbers change. Status written before proc started (an earlier run's) is not shown. Returns the exit
    code."""
    every = POLL if every is None else every
    before = read_json(Path(job) / "status.json", {}).get("updated", 0)
    shown, shown_stage, shown_at = None, None, 0.0
    while True:
        code = proc.poll()
        status = read_json(Path(job) / "status.json", {})
        line = describe(status) if status.get("updated", 0) > before else None
        now = time.time()
        if line and line != shown and (status.get("stage") != shown_stage or now - shown_at >= quiet or code is not None):
            out(f"{time.strftime('%H:%M:%S')}  {label} · {line}")
            shown, shown_stage, shown_at = line, status.get("stage"), now
        if code is not None:
            return code
        time.sleep(every)


def run_job(job, label, command, env, out=print):
    """Run one job (`namma run`) in its own process group, its output in <job>/logs/local-run.log."""
    log_path = Path(job) / "logs" / "local-run.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab") as log:
        proc = subprocess.Popen(command(job), cwd=REPO, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return watch(proc, job, label, out)
        except BaseException:  # Ctrl-C or anything else: stop the whole stage (COLMAP, node, ...) with it
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(30)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            raise


def failed(out, job, headline):
    """Say what stopped the build, what to do about it, and where its logs are."""
    status = read_json(Path(job) / "status.json", {})
    out(f"FAILED  {headline}: {status.get('error') or 'see the log lines below'}")
    low = read_json(Path(job) / "train" / "low-score.json")
    if low:
        out(f"Training scored {low.get('psnr')} dB on held-out views, under the {low.get('min_psnr', 16):g} dB check. "
            f"Look at the training previews in {Path(job) / 'train'}; to finish the space anyway, run the same command "
            "again with --keep-low-score (the finished training is reused).")
    log = Path(job) / "logs" / "pipeline.log"
    if log.exists():
        out(f"Last lines of {log}:")
        for line in log.read_text(errors="replace").splitlines()[-25:]:
            out("  " + line)
    out(f"Run the same command again to carry on from where it stopped. Every stage's log: {Path(job) / 'logs'}")
    return 1


def summary(out, job, record=None):
    """The finished space: its scores, where the website is, how to look at it, and its live link."""
    job = Path(job)
    metrics = {s: (read_json(job / "stages" / f"{s}.json") or {}).get("metrics", {}) for s in ("sfm", "train", "mesh", "places", "site")}
    train, site = metrics["train"], metrics["site"]
    walking = site.get("walking") or {}
    out("")
    out(f"DONE  {site.get('title') or job.name}")
    if train:
        lpips = f" · LPIPS {train['lpips']:.3f}" if train.get("lpips") is not None else ""
        out(f"  held-out PSNR {train.get('psnr', 0):.1f} dB · SSIM {train.get('ssim', 0):.3f}{lpips} · "
            f"{train.get('gaussians', 0) / 1e6:.2f} M splats")
    if metrics["sfm"]:
        out(f"  {metrics['sfm'].get('registered', 0):,} camera views placed")
    coverage = metrics["mesh"].get("coverage") or {}
    if coverage:  # namma.mesh.surround_coverage: what the score cannot see
        out(f"  the space fills {coverage.get('on_path', 0):.0%} of views along the filmed path and "
            f"{coverage.get('surround', 0):.0%} of views turned away from it")
    if metrics["places"].get("places"):
        out(f"  {metrics['places']['places']} places found automatically (rename or delete them in the editor)")
    if walking:
        out(f"  walkable floor: {walking.get('walkableSquareMetres', 0):,} m² (scale estimated from "
            f"{walking.get('scaleSource', 'the depth model')}; not surveyed)")
    else:
        out("  no walking entrance was found: the site opens for free flight")
    for warning in site.get("warnings", []):
        out(f"  note: {warning}")
    out(f"  website folder (any static host): {job / 'site'}")
    archive = job / "site.zip"
    if archive.exists():
        out(f"  website as one file: {archive} ({archive.stat().st_size / 2**20:,.0f} MB)")
    out(f"  look at it on this machine: {sys.executable} -m http.server 8080 --directory '{job / 'site'}' "
        "and open http://localhost:8080")
    if record and record.get("url"):
        out(f"  live link: {record['url']}")
        if record.get("editor"):
            out(f"  editor link, to tag places (keep it private): {record['editor']}")


def gpu_note(out):
    """The GPU this runs on, and a warning when it is much smaller than the one the builds were tested on."""
    try:
        listed = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=30).stdout.strip().splitlines()
        name, mib = (part.strip() for part in listed[0].rsplit(",", 1))
        gib = int(float(mib)) / 1024
    except (OSError, IndexError, ValueError, subprocess.TimeoutExpired):
        out("WARNING nvidia-smi did not report a GPU")
        return
    out(f"GPU: {name}, {gib:.0f} GiB")
    if gib < 40:
        out(f"  note: full builds were tested on a {TESTED_GPU_GIB} GiB GPU. Training fits the splat count to this GPU by "
            "itself; if a stage still runs out of memory, run again with "
            "--settings '{\"priors\": {\"image_long_side\": 1920}}'")


def main(argv=None, command=None, out=None):
    out = out or (lambda line: print(line, flush=True))
    parser = argparse.ArgumentParser(prog="python -m namma.local", description=__doc__.split("\n\n")[0])
    parser.add_argument("videos", nargs="+", help="video files in walking order, or a folder of them")
    parser.add_argument("--title", help="the space's name, shown in the viewer (default: the first video's name)")
    parser.add_argument("--out", default=str(REPO / "spaces"), help="folder for the jobs (default: spaces/ here)")
    parser.add_argument("--settings", help='JSON overrides, e.g. {"train": {"steps": 40000}} (experts only)')
    parser.add_argument("--no-smoke", action="store_true", help="skip the 10-minute smoke test")
    parser.add_argument("--keep-low-score", action="store_true",
                        help="finish the space even if training scores under the 16 dB check")
    args = parser.parse_args(argv)
    token = os.environ.pop("CLOUDFLARE_API_TOKEN", "").strip()  # for publishing only; never passed to the GPU work
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSAFEPATH", "PYTHONHOME")}
    command = command or (lambda job: [sys.executable, "-m", "namma", "run", "--job", str(job)])
    try:
        videos = find_videos(args.videos)
        overrides = json.loads(args.settings) if args.settings else None
        if overrides is not None and not (isinstance(overrides, dict) and all(isinstance(v, dict) for v in overrides.values())):
            raise ValueError('--settings must look like {"section": {"name": value}}')
    except ValueError as error:
        out(f"ERROR {error}")
        return 2
    jobs_root = Path(args.out).resolve()
    jobs_root.mkdir(parents=True, exist_ok=True)
    lock = open(jobs_root / "local.lock", "a")  # held until this process ends
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        out(f"ERROR another build is running with the folder {jobs_root}")
        return 1

    out(f"{len(videos)} video(s), joined in this walking order:")
    for k, video in enumerate(videos, 1):
        out(f"  {k}. {video.name} ({video.stat().st_size / 2**20:,.0f} MB)")
    need = 50 * 2**30 + 3 * sum(v.stat().st_size for v in videos)
    free = shutil.disk_usage(jobs_root).free
    if free < need:
        out(f"WARNING {free / 2**30:,.0f} GiB free in {jobs_root}; a build like this can use about "
            f"{need / 2**30:,.0f} GiB (frames, depth maps, checkpoints). Free some space or pass --out elsewhere.")
    gpu_note(out)
    out("Preparing the job (reading and copying the videos) ...")
    from namma import pipeline
    try:
        info = pipeline.prepare([str(v) for v in videos], jobs_root, args.title, overrides)
    except Exception as error:
        out(f"ERROR could not create the job: {type(error).__name__}: {error}")
        return 1
    job, smoke = Path(info["job"]), Path(info["smoke_job"])
    out(f"Job {info['job_id']} ({info['title']}) in {job}")

    if not args.no_smoke and read_json(smoke / "status.json", {}).get("state") != "finished":
        out("Smoke test: the first 20 s of the first video through every stage with tiny settings (about 10 min) ...")
        if run_job(smoke, "smoke test", command, env, out):
            return failed(out, smoke, "The smoke test failed, so the full build was not started")
        out("Smoke test passed.")
    if args.keep_low_score:
        (job / "train").mkdir(parents=True, exist_ok=True)
        (job / "train" / "keep-low-score").touch()
    out("Building the space: frames, cameras, depth, splats, collision, result, website. Hours for a long walk; "
        "the training line shows the time left.")
    if run_job(job, "build", command, env, out):
        return failed(out, job, "The build stopped")

    record = None
    if token:
        out("Putting the space online (Cloudflare Pages) ...")
        try:
            from namma import publish
            record = publish.run(job, token)
        except Exception as error:  # the space is built either way
            out(f"WARNING not online: {error}. The website is built; to try again: "
                f"CLOUDFLARE_API_TOKEN=<token> {sys.executable} -m namma.publish --job '{job}'")
    summary(out, job, record)
    return 0


if __name__ == "__main__":
    sys.exit(main())
