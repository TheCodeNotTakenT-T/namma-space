"""A build whose molab session dies part-way is carried on by the next session, by itself.

    python tests/test_driver_resume.py

No GPU and no molab: stand-in stages write each stage's outputs, and a plain folder stands in for Google Drive
(fsspec's local filesystem). It checks the plumbing around a restart:
  1. a build copies two videos, passes the smoke test and finishes its keyframes, which reach "Drive"; then the
     machine dies during the camera stage and /opt is wiped;
  2. a new session runs `namma.driver --resume --automatic`: it restores the job from Drive without copying the
     videos or running the smoke test again, runs only the remaining stages, and the record on Drive says finished;
  3. the studio side: resume.due() picks up only a recent unfinished build that has gone quiet, once per session and
     at most MAX_AUTO times; resume.stop() ends a running driver (never another process) and marks the build stopped;
     build_view offers Keep this result after the score check and the right button in each state;
  4. the heartbeat: a live driver keeps its record fresh, so another session leaves it alone; it never overwrites a
     record another build took over; once quiet for STALE seconds, the next session carries on with it.
Takes under a minute on a laptop CPU (Linux or WSL; needs fsspec, as the notebook's Python has). The heartbeat runs
every second and goes stale after six here (the studio: two and ten minutes).
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("NAMMA_HEARTBEAT_S", "1")  # read by namma.resume at import, here and in every driver started
os.environ.setdefault("NAMMA_STALE_S", "6")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
LATER = ["sfm", "priors", "train", "mesh", "export", "site"]


def fake_stage(ws, cfg, name, repair=False):
    """Stand-in for namma.pipeline._stage: writes what the stage's receipt and its Drive backup list."""
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(f"{ws.job['job_id']} {name}\n")
    if name == os.environ.get("FAKE_BLOCK_AT") and not ws.job.get("smoke"):
        Path(os.environ["FAKE_LOG"]).with_name("blocked").touch()
        time.sleep(3600)  # a long stage: the machine dies here
    if name == "frames":
        (ws.frames / "images").mkdir(parents=True, exist_ok=True)
        for k in range(3):
            (ws.frames / "images" / f"v01_{k:06d}.jpg").write_bytes(b"jpeg" * 100)
        (ws.frames / "frame_metrics.csv").write_text("t,sharp\n")
        return {"selected": 3}, [ws.frames / "images", ws.frames / "frame_metrics.csv"]
    if name == "sfm":
        outputs = [ws.sfm / "sparse", ws.sfm / "undistorted" / "sparse", ws.sfm / "undistorted" / "images"]
        for path in outputs:
            path.mkdir(parents=True, exist_ok=True)
        return {"registered": 3, "total": 3}, outputs
    if name == "priors":
        for path in (ws.dataset / "sparse", ws.dataset / "images"):
            path.mkdir(parents=True, exist_ok=True)
        return {"metric_scale": None}, [ws.dataset / "sparse", ws.dataset / "images", ws.priors]
    if name == "train":
        (ws.train / "final.ply").write_bytes(b"ply")
        (ws.train / "eval.json").write_text("{}")
        return {"psnr": 20.0, "gaussians": 1}, [ws.train / "final.ply", ws.train / "eval.json"]
    if name == "mesh":
        (ws.mesh / "room.glb").write_bytes(b"glb")
        return {"triangles": 1}, [ws.mesh / "room.glb"]
    if name == "export":
        (ws.export / "DOWNLOAD_THIS").mkdir(parents=True, exist_ok=True)
        return {}, [ws.export / "DOWNLOAD_THIS"]
    (ws.root / "site").mkdir(exist_ok=True)
    (ws.root / "site" / "index.html").write_text("<!doctype html>")
    (ws.root / "site.zip").write_bytes(b"PK")
    return {"walking": None}, [ws.root / "site"]


def fake_venv(argv):
    """What the driver runs as the GPU venv's python: `-m namma prepare` for real, `-m namma run` with stand-in stages."""
    assert argv[:2] == ["-m", "namma"], argv
    if argv[2] == "run":
        from namma import pipeline
        pipeline._stage = fake_stage
        return pipeline.run(argv[argv.index("--job") + 1])
    from namma.__main__ import main
    return main(argv[2:])


def driver(argv):
    """namma.driver as the studio starts it, with the GPU environment reported ready (no molab_setup.sh here)."""
    from namma import driver as namma_driver, session
    session.setup_state = lambda repo=None: {"state": "ready"}
    return namma_driver.main(argv)


def wait_for(check, seconds, what):
    deadline = time.time() + seconds
    while not check():
        if time.time() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.5)


def kill_uploaders(jobs):
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            text = cmdline.read_bytes()
            if b"namma.backup" in text and str(jobs).encode() in text:
                os.kill(int(cmdline.parent.name), signal.SIGKILL)
        except (OSError, ValueError):
            continue


def main():
    from namma import resume, studio
    from namma.workspace import read_json, write_json
    tmp = Path(tempfile.mkdtemp(prefix="namma-resume-"))
    drive, jobs, log = tmp / "drive", tmp / "jobs", tmp / "stages.log"
    remote, fs = "NammaSpaceBackups", f"local:{tmp / 'drive'}"
    try:
        (drive / "Footage").mkdir(parents=True)
        for k, name in enumerate(("01_hall.mp4", "02_kitchen.mp4")):
            (drive / "Footage" / name).write_bytes(os.urandom(200_000 + k))
        venv = tmp / "venv-python"
        venv.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).resolve()}" --fake-venv "$@"\n')
        venv.chmod(0o755)
        env = {**os.environ, "FAKE_LOG": str(log), "FAKE_BLOCK_AT": "sfm", "PYTHONPATH": str(REPO)}
        common = ["--jobs-root", str(jobs), "--remote-root", remote, "--venv-python", str(venv), "--fs", fs]

        # 1. First session: the keyframes reach Drive, then the machine dies during the camera stage.
        first = subprocess.Popen([sys.executable, __file__, "--driver", "--videos", "Footage/01_hall.mp4",
                                  "Footage/02_kitchen.mp4", "--title", "Library", *common], cwd=REPO, env=env,
                                 start_new_session=True)
        frames_on_drive = lambda: any(not p.parent.parent.name.endswith("-smoke")  # noqa: E731
                                      for p in drive.glob(f"{remote}/*/*-frames-*/VERIFIED.json"))
        wait_for(lambda: (tmp / "blocked").exists() and frames_on_drive(), 120, "keyframes on Drive, cameras running")
        os.killpg(first.pid, signal.SIGKILL)  # the driver and its stage process
        first.wait()
        kill_uploaders(jobs)
        record = resume.read(remote, fs)
        assert record["state"] == "running" and record["job_id"] and record["job"]["config"], record
        assert record["videos"] == ["Footage/01_hall.mp4", "Footage/02_kitchen.mp4"] and record["title"] == "Library"
        job_id = record["job_id"]
        first_run = log.read_text().splitlines()  # the whole smoke test, then the job up to the camera stage
        assert first_run == [f"{job_id}-smoke {s}" for s in ["frames"] + LATER] + [f"{job_id} frames", f"{job_id} sfm"], first_run
        ran_before = len(first_run)
        shutil.rmtree(jobs)  # a new molab session starts with an empty /opt

        # 2. New session: carried on from Drive, no videos copied, no smoke test, only the remaining stages.
        env.pop("FAKE_BLOCK_AT")
        second = subprocess.run([sys.executable, __file__, "--driver", "--resume", "--automatic", *common],
                                cwd=REPO, env=env, timeout=300)
        status = read_json(jobs / "driver_status.json", {})
        assert second.returncode == 0 and status.get("state") == "finished", status
        assert status.get("carried_on") and status.get("job_id") == job_id, status
        assert not (jobs / "_incoming").exists(), "the videos were copied again"
        assert not (jobs / f"{job_id}-smoke").exists(), "the smoke test ran again"
        ran = log.read_text().splitlines()
        assert ran.count(f"{job_id} frames") == 1, ran
        assert ran[ran_before:] == [f"{job_id} {stage}" for stage in LATER], ran[ran_before:]
        assert all((jobs / job_id / "stages" / f"{s}.json").exists() for s in ["frames"] + LATER)
        record = resume.read(remote, fs)
        assert record["state"] == "finished" and record["resumes"] == 1 and record["auto_resumes"] == 1, record
        kill_uploaders(jobs)
        print("driver: a build that died during the cameras carried on from Drive without the videos or smoke test")

        # 3a. Picking up by itself: only a recent unfinished build that has gone quiet (or comes from a driver without
        #     a heartbeat), once per session, MAX_AUTO times at most.
        fresh = tmp / "jobs-new-session"
        saved = drive / remote / resume.RECORD

        def put(change, quiet=None):
            """The record as a session would find it, last saved `quiet` seconds ago."""
            resume.write({**record, **change}, remote, fs)
            if quiet is not None:
                saved.write_text(json.dumps({**json.loads(saved.read_text()), "updated": time.time() - quiet}))
            resume._asked.clear()
            resume._again.clear()

        gone = resume.STALE + 60
        cases = [({"state": "running"}, gone, True), ({"state": "finished"}, gone, False), ({"state": "stopped"}, gone, False),
                 ({"state": "running", "auto_resumes": resume.MAX_AUTO}, gone, False),
                 ({"state": "running", "owner": None}, None, True)]  # an older driver's record: no heartbeat to judge
        for change, quiet, expected in cases:
            put(change, quiet)
            assert bool(resume.due(fresh, remote, fs)) == expected, change
            assert resume.due(fresh, remote, fs) is None, "asked twice in one session"
        put({"state": "running"}, quiet=1)  # saved a second ago: alive in another session
        assert resume.due(fresh, remote, fs) is None and resume.elsewhere and resume.elsewhere["title"] == "Library"
        assert resume.due(fresh, remote, fs) is None, "looked again before a heartbeat could have come"
        put({"state": "running"}, quiet=resume.MAX_AGE + 60)
        assert resume.due(fresh, remote, fs) is None and resume.elsewhere is None, "a build from days ago was picked up"
        write_json(fresh / "driver_status.json", {"state": "finished"})  # this session built something already
        put({"state": "running"}, quiet=gone)
        assert resume.due(fresh, remote, fs) is None

        # 3b. Stop: ends a running driver's process group and marks the build stopped; never kills anything else.
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "namma.driver"],
                                   start_new_session=True)
        write_json(fresh / "driver_status.json", {"state": "running", "pid": sleeper.pid})
        resume.stop(fresh, remote, fs)
        assert sleeper.wait(timeout=10) == -signal.SIGTERM
        assert read_json(fresh / "driver_status.json")["state"] == "stopped" and resume.read(remote, fs)["state"] == "stopped"
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)
        write_json(fresh / "driver_status.json", {"state": "running", "pid": other.pid})
        resume.stop(fresh, remote, fs)
        assert other.poll() is None, "stop killed a process that is not a build driver"
        other.kill()

        # 3c. The studio's buttons: Keep this result after the score check, Carry on after a stop, Stop while running.
        low = tmp / "jobs-low"
        job = low / "space-0123456789"
        write_json(low / "driver_status.json", {"state": "failed", "job": str(job), "smoke_job": str(job) + "-smoke",
                                                "error": "Reconstruction failed: RuntimeError: Training did not converge"})
        write_json(job / "status.json", {"state": "failed", "stage": "train"})
        write_json(job / "train" / "low-score.json", {"psnr": 13.8, "min_psnr": 16.0})
        view = studio.build_view(low)
        assert view["low_score"]["psnr"] == 13.8, view
        html = studio.route(view, "STOP", "CARRY", "KEEP")
        assert "13.8 dB" in html and "KEEP" in html and "STOP" not in html and "CARRY" not in html
        (job / "train" / "keep-low-score").touch()
        view = studio.build_view(low)
        assert view["low_score"] is None and "CARRY" in studio.route(view, "STOP", "CARRY", "KEEP")
        write_json(low / "driver_status.json", {"state": "stopped", "stopped_by_user": True, "job": str(job)})
        html = studio.route(studio.build_view(low), "STOP", "CARRY", "KEEP")
        assert "CARRY" in html and "Stopped. Finished stages are kept" in html
        write_json(low / "driver_status.json", {"state": "running", "job": str(job)})
        stopped = studio.build_view(low)  # no driver process here: the build is gone
        assert stopped["state"] == "stopped" and "molab restarted" in studio.route(stopped, "STOP", "CARRY", "KEEP")
        print("studio: picks up a recent unfinished build once; stop, carry on and keep appear when they apply")

        # 3d. Results brought back from Drive that were made with other settings never show as done or finished.
        from namma.config import Config
        from namma.pipeline import SECTIONS
        redo = tmp / "jobs-redo"
        job = redo / "space-0123456789"
        cfg = Config()
        write_json(job / "job.json", {"job_id": job.name, "config": cfg.to_dict()})
        write_json(redo / "driver_status.json", {"state": "running", "job": str(job)})
        for stage in ("frames", "sfm", "priors", "train", "mesh", "export", "site"):
            settings = cfg.stage_hash(*SECTIONS[stage]) if stage in ("frames", "sfm") else "0123456789abcdef"
            write_json(job / "stages" / f"{stage}.json", {"settings": settings + ("-viewer01" if stage == "site" else ""),
                                                          "metrics": {"psnr": 18.5}})
        view = studio.build_view(redo)
        done = {s["key"]: s["done"] for s in view["stations"]}
        assert done["frames"] and done["sfm"] and not (done["priors"] or done["train"] or done["site"]), done
        assert view["state"] != "finished" and "18.5" not in studio.route(view, "STOP", "CARRY", "KEEP"), view["state"]
        site_hash = cfg.stage_hash(*SECTIONS["site"]) + "-viewer01"
        for stage in ("priors", "train", "mesh", "export"):
            write_json(job / "stages" / f"{stage}.json", {"settings": cfg.stage_hash(*SECTIONS[stage]), "metrics": {}})
        write_json(job / "stages" / "site.json", {"settings": site_hash, "metrics": {}})
        assert studio.build_view(redo)["state"] == "finished", "a website built with these settings is finished"
        print("studio: results made with other settings wait to be redone instead of showing as finished")

        # 4. Heartbeat: a live build (here stuck in its camera stage) keeps its record fresh, so another session
        #    leaves it alone; a record another build took over is never overwritten; once quiet, it is picked up.
        beating = tmp / "jobs-beating"
        (tmp / "blocked").unlink(missing_ok=True)
        env["FAKE_BLOCK_AT"] = "sfm"
        live = subprocess.Popen([sys.executable, __file__, "--driver", "--videos", "Footage/01_hall.mp4", "--title",
                                 "Hall alone", "--jobs-root", str(beating), "--remote-root", remote, "--venv-python",
                                 str(venv), "--fs", fs], cwd=REPO, env=env, start_new_session=True)
        try:
            wait_for(lambda: (tmp / "blocked").exists(), 120, "the second build to reach its camera stage")
            first_seen = resume.read(remote, fs)
            assert first_seen["state"] == "running" and first_seen["title"] == "Hall alone" and first_seen["owner"], first_seen
            wait_for(lambda: resume.read(remote, fs)["updated"] > first_seen["updated"] + 1, 20, "the record to be re-saved")
            assert read_json(beating / "heartbeat.json", {}).get("state") == "beating"
            other_session = tmp / "jobs-other-session"
            resume._asked.clear()
            resume._again.clear()
            assert resume.due(other_session, remote, fs) is None and resume.elsewhere["title"] == "Hall alone", \
                "another session carried on with a live build"
            taken = {**resume.read(remote, fs), "owner": "another-machine:1:1", "title": "Taken over"}
            resume.write(taken, remote, fs)  # another session's build took the record over
            wait_for(lambda: read_json(beating / "heartbeat.json", {}).get("state") == "stopped", 20, "the heartbeat to stop")
            time.sleep(2 * resume.HEARTBEAT)
            assert resume.read(remote, fs)["owner"] == "another-machine:1:1", "the heartbeat overwrote another build's record"
        finally:
            os.killpg(live.pid, signal.SIGKILL)
            live.wait()
            kill_uploaders(beating)
        quiet_since = resume.read(remote, fs)["updated"]
        wait_for(lambda: time.time() - quiet_since > resume.STALE + 1, resume.STALE + 10, "the record to go quiet")
        resume._asked.clear()
        resume._again.clear()
        picked = resume.due(tmp / "jobs-third-session", remote, fs)
        assert picked and picked["title"] == "Taken over" and resume.elsewhere is None, picked
        print("heartbeat: a live build is left alone, a taken-over record is respected, a quiet one is carried on")
    finally:
        kill_uploaders(jobs)
        shutil.rmtree(tmp, ignore_errors=True)
    print("driver resume: all checks pass")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fake-venv"]:
        sys.exit(fake_venv(sys.argv[2:]))
    if sys.argv[1:2] == ["--driver"]:
        sys.exit(driver(sys.argv[2:]))
    main()
