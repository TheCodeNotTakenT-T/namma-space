"""Videos -> frames -> camera poses -> depth/normal priors -> splat training -> collision mesh -> result -> website.

Several videos become one connected space when each starts where the previous one ended (docs/CAPTURE_SOP.md):
their frames are matched across the joins and solved together. Every stage writes a receipt when it
finishes; a rerun skips stages whose receipt matches the current settings and whose outputs exist, and
training resumes from its newest checkpoint. Finished stages and checkpoints are queued for the Drive
uploader (namma.backup).
"""
import copy
import hashlib
import json
import os
import re
import shutil
import threading
import time
import traceback
from pathlib import Path

from namma import backup, site
from namma.config import Config, smoke_config
from namma.workspace import STAGES, Workspace, sha256_file, write_json

SECTIONS = {"frames": ("frames",), "sfm": ("frames", "sfm"), "priors": ("frames", "sfm", "priors"),
            "train": ("frames", "sfm", "priors", "train"), "mesh": ("frames", "sfm", "priors", "train", "mesh"),
            "export": ("frames", "sfm", "priors", "train", "mesh"),
            "places": ("frames", "sfm", "priors", "train", "mesh", "places"),
            "site": ("frames", "sfm", "priors", "train", "mesh")}


def create_job(job_dir, job_id, title, videos, smoke=False, overrides=None):
    """The job's job.json with this build's settings: the code's defaults plus the build's overrides. A job made
    before keeps its id and creation time; stages whose settings are unchanged are reused (their receipts match) and
    the rest run again. Until 7 Dec an existing job.json was left as it was, so a second Build on the same machine
    silently ignored new Advanced settings. Carrying on a build (namma.driver --resume) does not come here."""
    ws = Workspace(job_dir)
    settings = (smoke_config() if smoke else Config()).to_dict()
    for section, values in (overrides or {}).items():
        settings[section].update(values)
    job = ws.job or {"job_id": job_id, "created": time.time()}
    job.update(title=title, videos=videos, smoke=smoke, config=Config.from_dict(settings).to_dict())
    write_json(ws.root / "job.json", job)
    return ws


def prepare(videos, jobs_root, title=None, overrides=None):
    """Bring the videos (walking order) into a job named after their content, and create its smoke test.

    The same videos always give the same job id, so a later session finds this session's Drive backups.
    Copies fetched from Drive (in <jobs_root>/_incoming) are moved; a user's own files are copied."""
    videos = [Path(v) for v in videos]
    if not videos:
        raise ValueError("Choose at least one video")
    hashes = [sha256_file(v) for v in videos]
    # One video keeps the id it had before several were supported, so its earlier backups stay findable.
    digest = hashes[0] if len(hashes) == 1 else hashlib.sha256("".join(hashes).encode()).hexdigest()
    stem = re.sub(r"[^A-Za-z0-9]+", "-", videos[0].stem).strip("-")[:40] or "space"
    job_id = f"{stem}-{digest[:10]}"
    main = Workspace(Path(jobs_root) / job_id)
    incoming = (Path(jobs_root) / "_incoming").resolve()
    entries = []
    for k, (video, sha256) in enumerate(zip(videos, hashes), 1):
        target = main.input / f"v{k:02d}{video.suffix.lower()}"
        ours = incoming in video.resolve().parents
        if video.resolve() != target.resolve():
            if target.exists() and target.stat().st_size == video.stat().st_size:
                if ours:
                    video.unlink()
            elif ours:
                video.replace(target)
            else:
                shutil.copy2(video, target)
        entries.append({"name": video.name, "path": str(target), "sha256": sha256})
    title = (title or "").strip() or videos[0].stem
    create_job(main.root, job_id, title, entries, overrides=overrides)
    # The smoke test runs the first 20 s of the first video through every stage.
    smoke = create_job(Path(jobs_root) / f"{job_id}-smoke", f"{job_id}-smoke", title, entries[:1], smoke=True)
    return {"job_id": job_id, "job": str(main.root), "smoke_job": str(smoke.root), "title": title}


CLASSIC_FALLBACK = "classic-fallback.json"  # in train/: MCMC did not converge here, this stage trains with classic 3DGS


def _classic(cfg):
    """The same settings with classic 3DGS densification (gsplat's default strategy) in place of MCMC, growing to at
    most the splat count MCMC was allowed. The stage's settings hash is unchanged: the fallback is part of it."""
    fallback = copy.deepcopy(cfg)
    fallback.train.strategy = "default"
    fallback.train.max_gaussians = min(fallback.train.max_gaussians, fallback.train.cap_max)
    return fallback


def _stage(ws, cfg, name, repair=False):
    from namma import export, frames, mesh, places, priors, sfm, trainer
    if name == "frames":
        return frames.run(ws, cfg, ws.job["videos"]), [ws.frames / "images", ws.frames / "frame_metrics.csv"]
    if name == "sfm":
        return sfm.run(ws, cfg), [ws.sfm / "sparse", ws.sfm / "undistorted" / "sparse", ws.sfm / "undistorted" / "images"]
    if name == "priors":
        return priors.run(ws, cfg, repair=repair), [ws.dataset / "sparse", ws.dataset / "images", ws.priors]
    if name == "train":
        def on_checkpoint(path, step):
            _safe_commit(ws, "checkpoint", files=[path], meta={"step": step, "settings": cfg.stage_hash("frames", "sfm", "priors", "train")})

        def on_saved(path):  # a finished whole-space model or part of a large space, restored into the same folder
            _safe_commit(ws, "train-saved", files=[path], meta={"dest": str(Path(path).parent.relative_to(ws.root))})
        marker = ws.train / CLASSIC_FALLBACK
        if cfg.train.strategy == "mcmc" and marker.exists():  # an earlier run of this stage already fell back
            return trainer.run(ws, _classic(cfg), on_checkpoint=on_checkpoint, on_saved=on_saved)
        try:
            return trainer.run(ws, cfg, on_checkpoint=on_checkpoint, on_saved=on_saved)
        except RuntimeError as error:
            if (cfg.train.strategy != "mcmc" or "did not converge" not in str(error)
                    or (ws.train / "keep-low-score").exists()):
                raise
            ws.log(f"WARNING train: MCMC did not converge ({error}); training again with classic 3DGS densification, "
                   "which held where MCMC collapsed on a 33-minute multi-room walk (10 Dec: 21.5 dB against 15.8)")
            shutil.rmtree(ws.train, ignore_errors=True)
            ws.train.mkdir(parents=True)
            marker.write_text(json.dumps({"reason": str(error)[:500], "time": time.time()}))
            _safe_commit(ws, "train-fallback", files=[marker])
            return trainer.run(ws, _classic(cfg), on_checkpoint=on_checkpoint, on_saved=on_saved)
    if name == "mesh":
        return mesh.run(ws, cfg)
    if name == "export":
        return export.run(ws, cfg)
    if name == "places":
        return places.run(ws, cfg)
    if name == "site":
        return site.run(ws, cfg)
    raise KeyError(name)


def _free_videos(ws):
    """Once the keyframes are taken the job's copies of the videos are not needed again (the originals stay on Drive
    or wherever they came from, and a new session's Build fetches them again), so a long capture does not keep tens
    of GB of video on the machine through the later stages."""
    freed = 0
    for video in ws.input.glob("v*.*"):
        freed += video.stat().st_size
        video.unlink()
    if freed:
        ws.log(f"frames: removed the job's copies of the videos ({freed / 2**30:.1f} GB); the originals are unchanged")


def _safe_commit(ws, stage, **kwargs):
    """A failed backup must not fail a finished stage; the work is still on local disk."""
    try:
        backup.commit(ws, stage, **kwargs)
    except Exception as error:
        ws.log(f"WARNING could not queue {stage} for Drive backup: {type(error).__name__}: {error}")


def _broken_solve(ws, name):
    """A camera solve saved before 30 Nov whose rejected refinement replaced it anyway (namma.sfm._refine) has an
    absurd mean reprojection error (Gyan Mandir: 1.2e149 px). It is solved again, like a changed setting; its
    database is continued, so only the mapping runs again."""
    if name != "sfm":
        return False
    error = ((ws.receipt("sfm") or {}).get("metrics") or {}).get("mean_reprojection_error")
    if error is None or error < 10:  # NaN fails this test too
        return False
    ws.log(f"sfm: the saved camera solve is broken (mean reprojection error {error:.3g} px); solving it again")
    return True


def _resources(ws):
    """Memory (the container's own limit when it has one), disk and load in one line."""
    parts = []
    cgroup = Path("/sys/fs/cgroup")
    if (cgroup / "memory.current").exists():
        used = int((cgroup / "memory.current").read_text()) / 2**30
        limit = (cgroup / "memory.max").read_text().strip()
        parts.append(f"memory {used:.1f}" + (f" of {int(limit) / 2**30:.0f} GiB" if limit.isdigit() else " GiB"))
        events = dict(line.split() for line in (cgroup / "memory.events").read_text().splitlines() if line.strip())
        if int(events.get("oom_kill", 0)):
            parts.append(f"{events['oom_kill']} processes killed for memory so far")
    else:
        info = {k: int(v.split()[0]) for k, v in (line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())}
        parts.append(f"memory {(info['MemTotal'] - info['MemAvailable']) / 2**20:.1f} of {info['MemTotal'] / 2**20:.0f} GiB")
    parts.append(f"disk {shutil.disk_usage(ws.root).free / 2**30:,.0f} GiB free")
    quota = (cgroup / "cpu.max").read_text().split() if (cgroup / "cpu.max").exists() else ["max"]
    cpus = int(quota[0]) / int(quota[1]) if quota[0] != "max" else os.cpu_count()
    parts.append(f"load {os.getloadavg()[0]:.1f} on {cpus:g} CPUs")
    return ", ".join(parts)


def _watch_resources(ws, every=600):
    """Log _resources every 10 minutes, so a session that dies part-way leaves a trace of how full it was."""
    def loop():
        while True:
            try:
                ws.log("resources: " + _resources(ws))
            except Exception:  # a trace is a nicety; never let it disturb the job
                pass
            time.sleep(every)
    threading.Thread(target=loop, daemon=True, name="resources").start()


def run(job_dir, until=None):
    ws = Workspace(job_dir)
    job = ws.job
    if not job:
        raise RuntimeError(f"{job_dir} has no job.json; create the job first")
    cfg = Config.from_dict(job["config"], stored=True)
    ws.status(state="running", started=time.time(), error=None)
    ws.log(f"Job {job['job_id']} ({'smoke test' if job.get('smoke') else 'full run'})")
    _watch_resources(ws)
    try:
        for name in STAGES:
            settings = cfg.stage_hash(*SECTIONS[name])
            if name == "site":  # a newer web viewer (rebuilt here when the code changed) remakes the website
                site.ensure_viewer(ws)
                settings += "-" + site.viewer_build()
            if ws.is_done(name, settings) and not _broken_solve(ws, name):
                ws.log(f"{name}: already done, skipping")
                continue
            # Priors can be rebuilt from a restored scale file without changing the reconstruction, so
            # later stages stay valid; any other re-run makes them stale.
            repair = name == "priors" and (ws.receipt(name) or {}).get("settings") == settings
            if not repair:
                if ws.receipt("train") and STAGES.index(name) <= STAGES.index("train"):
                    # "Keep this result" was pressed for the finished training that is now being replaced, not for the
                    # next one (7 Dec: the marker kept for the collapsed church would have let a new training through).
                    (ws.train / "keep-low-score").unlink(missing_ok=True)
                ws.invalidate_from(name)
            started = time.time()
            ws.status(stage=name, message="starting", progress=None)
            ws.log(f"{name}: starting")
            result = _stage(ws, cfg, name, repair)
            metrics, outputs = result if isinstance(result, tuple) else (result, [])
            ws.finish(name, settings, outputs, metrics, started)
            _safe_commit(ws, name, files=[p for p in outputs if Path(p).is_file()] if name == "train" else (),
                         tar_paths=backup.STAGE_FILES.get(name, ()))
            if name == "frames" and not job.get("smoke"):  # the smoke test reads the first video; it has run by now
                _free_videos(ws)
            if name == "export":  # the result as plain files, downloadable straight from Drive
                _safe_commit(ws, "download", files=sorted(p for p in (ws.export / "DOWNLOAD_THIS").rglob("*") if p.is_file()))
            if name == "site":  # the website as one zip, also straight from Drive
                _safe_commit(ws, "website", files=[ws.root / "site.zip"])
            ws.log(f"{name}: done in {time.time() - started:.0f} s")
            if name == until:
                break
        ws.status(state="finished" if until in (None, STAGES[-1]) else "paused", stage=None, message="done", progress=1.0)
        return 0
    except Exception as error:
        ws.log("FAILED: " + "".join(traceback.format_exception(error))[-4000:])
        ws.status(state="failed", error=f"{type(error).__name__}: {error}", traceback=traceback.format_exc()[-6000:])
        return 1
