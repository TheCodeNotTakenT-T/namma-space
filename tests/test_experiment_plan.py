"""The quality experiment's plan, without a GPU: three settings on one finished job, its frames, solve and depth maps
restored from "Drive" once and linked into the later settings, one setting failing without stopping the others,
training-only runs (--until train, whose Drive uploader must still finish), and each job's own settings.

    python tests/test_experiment_plan.py

Stand-ins: the Drive restore of the finished job, the pipeline run in the GPU venv, the GPU setup and the
side-by-side report. The real parts: namma.experiment's bookkeeping, the Drive uploader (on a local folder) and
the settings hashes.
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from namma import backup, experiment  # noqa: E402
from namma.config import Config  # noqa: E402
from namma.pipeline import SECTIONS  # noqa: E402
from namma.workspace import Workspace, write_json  # noqa: E402

JOB = "01-01-hall-test"
OUTPUTS = {"frames": ["frames/images", "frames/frame_metrics.csv"],
           "sfm": ["sfm/sparse", "sfm/undistorted/sparse", "sfm/undistorted/images"],
           "priors": ["dataset/sparse", "dataset/images", "priors"]}
calls = {"restore": [], "priors": [], "train": [], "report": None}


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        sys.exit(1)


def fake_restore(job_dir, remote, fs_spec="drive"):
    """The finished job's verified stages as backup.restore leaves them: depth maps not included (repair mode)."""
    calls["restore"].append(remote)
    if not remote.startswith("NammaSpaceBackups/"):
        return {"restored": []}  # a setting's own Drive folder: nothing saved there yet
    ws = Workspace(job_dir)
    for rel in ("frames/images/f1.jpg", "frames/frame_metrics.csv", "sfm/sparse/cameras.bin",
                "sfm/undistorted/sparse/cameras.bin", "sfm/undistorted/images/f1.jpg",
                "dataset/sparse/cameras.bin", "dataset/priors_scales.json"):
        (ws.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.root / rel).write_text(rel)
    for stage, outputs in OUTPUTS.items():
        write_json(ws.stages / f"{stage}.json", {"stage": stage, "settings": "source", "outputs": outputs, "metrics": {}})
    return {"restored": list(OUTPUTS)}


def fake_run(self, cmd, log_name, env, cwd=None):
    """`python -m namma run --job DIR [--until train]` in the GPU venv: repair the depth maps if missing, then train."""
    cmd = [str(c) for c in cmd]
    assert cmd[1:4] == ["-m", "namma", "run"], cmd
    ws = Workspace(Path(cmd[cmd.index("--job") + 1]))
    until = cmd[cmd.index("--until") + 1] if "--until" in cmd else None
    cfg = Config.from_dict(ws.job["config"])
    started = time.time()
    ws.status(state="running", started=started)
    for stage in ("frames", "sfm"):
        assert ws.is_done(stage, cfg.stage_hash(*SECTIONS[stage])), f"{ws.root.name}: {stage} would be computed again"
    if not ws.is_done("priors", cfg.stage_hash(*SECTIONS["priors"])):
        calls["priors"].append(ws.root.name)
        (ws.dataset / "images").mkdir(parents=True, exist_ok=True)
        os.link(ws.root / "sfm/undistorted/images/f1.jpg", ws.dataset / "images" / "f1.jpg")
        ws.priors.mkdir(exist_ok=True)
        (ws.priors / "f1.jpg.npz").write_text("depth map")
        ws.finish("priors", cfg.stage_hash(*SECTIONS["priors"]), [ws.dataset / "sparse", ws.dataset / "images", ws.priors],
                  {"repaired": True}, started)
    calls["train"].append(ws.root.name)
    if cfg.train.strategy == "default":
        ws.status(state="failed", error="RuntimeError: stand-in crash in training")
        raise RuntimeError(f"{log_name} failed with exit code 1")
    (ws.train / "final.pt").write_text("model")
    history = [{"pass": "training", "step": 2500, "psnr": 17.9}, {"pass": "training", "step": 5000, "psnr": 19.0}]
    ws.finish("train", cfg.stage_hash(*SECTIONS["train"]), [ws.train / "final.pt"],
              {"psnr": 19.0, "lr_scale": cfg.train.means_lr_scale, "eval_history": history}, started)
    backup.commit(ws, "train", files=[ws.train / "final.pt"])  # what the uploader must carry before it may stop
    ws.status(state="paused" if until not in (None, "site") else "finished", stage=None)


def fake_report(self, job, workspaces):
    calls["report"] = list(workspaces)
    return {"jobs": {name: {} for name in workspaces}}


def main():
    work = Path(tempfile.mkdtemp(prefix="namma-experiment-plan-"))
    drive = work / "drive"
    drive.mkdir()
    backup.restore = fake_restore
    experiment.Run.run = fake_run
    experiment.Run.setup = lambda self, need_ppisp: None
    experiment.Run.report = fake_report
    run = experiment.Run(work / "root", f"local:{drive}")

    started = time.time()
    code = run.main(JOB, ["lr1", "default", "baseline"], until="train")
    took = time.time() - started
    status = json.loads((work / "root" / "status.json").read_text())
    check(code == 0 and status.get("state") == "finished", f"experiment finished ({status.get('message')})")
    check(set(status.get("failed", {})) == {"default"} and "exit code 1" in status["failed"]["default"],
          "the failing setting is reported, and the settings after it still ran")
    check("finished_lr1" in status and "finished_baseline" in status and "finished_default" not in status,
          "scores of both finished settings are in the status")
    check(calls["report"] == ["lr1", "baseline"], "the comparison covers the finished settings")
    check([r for r in calls["restore"] if r.startswith("NammaSpaceBackups/")] == [f"NammaSpaceBackups/{JOB}"],
          "the finished job's frames, solve and depth data came from Drive once")
    check(calls["priors"] == [f"{JOB}-lr1"], "depth maps rebuilt once, by the first setting")
    check(calls["train"] == [f"{JOB}-lr1", f"{JOB}-default", f"{JOB}-baseline"], "every setting trained, in the order asked")
    jobs = {v: Workspace(work / "root" / "jobs" / f"{JOB}-{v}") for v in ("lr1", "default", "baseline")}
    for rel in ("frames/images/f1.jpg", "sfm/undistorted/images/f1.jpg", "priors/f1.jpg.npz", "dataset/images/f1.jpg"):
        inodes = {os.stat(jobs[v].root / rel).st_ino for v in jobs}
        check(len(inodes) == 1, f"{rel}: one file shared by all three settings (hard links)")
    cfgs = {v: Config.from_dict(ws.job["config"]) for v, ws in jobs.items()}
    check(cfgs["lr1"].train.means_lr_scale == 1.0 and cfgs["baseline"].train.means_lr_scale is None,
          "lr1 sets the position learning rate scale; baseline keeps the scene scale")
    check(cfgs["default"].train.strategy == "default" and cfgs["default"].train.max_gaussians == 3_000_000,
          "default uses 3DGS densification with a 3M cap")
    check(all(c.train.min_psnr == 0.0 for c in cfgs.values()), "no score gate in the experiment")
    for stage in ("frames", "sfm", "priors"):
        check(len({ws.receipt(stage)["settings"] for ws in jobs.values()}) == 1, f"{stage}: the same settings hash in every setting")
    check(len({cfgs[v].stage_hash(*SECTIONS["train"]) for v in jobs}) == 3, "each setting trains under its own hash")
    check(Config().stage_hash(*SECTIONS["train"]) == Config.from_dict({"train": {"means_lr_scale": None}}).stage_hash(*SECTIONS["train"]),
          "means_lr_scale left at None does not change existing jobs' training hash")
    uploaded = list((drive / "NammaQuality" / f"{JOB}-lr1").glob("*-train-*/VERIFIED.json"))
    check(len(uploaded) == 1, "the training result reached 'Drive' before the uploader stopped")
    check(took < 120, f"every Drive uploader stopped after its training ({took:.0f} s for three settings)")

    calls.update(restore=[], priors=[], train=[])
    code = run.main(JOB, ["lr1", "default", "baseline"], until="train")
    log = (work / "root" / "logs" / "experiment.log").read_text()
    check(code == 0 and calls["train"] == [f"{JOB}-default"], "a rerun trains only the setting that did not finish")
    check("lr1: already finished" in log and "baseline: already finished" in log, "finished settings are skipped")
    check(not [r for r in calls["restore"] if r.startswith("NammaSpaceBackups/")], "nothing restored again on a rerun")
    shutil.rmtree(work, ignore_errors=True)
    print("ALL EXPERIMENT PLAN CHECKS PASSED")


if __name__ == "__main__":
    main()
