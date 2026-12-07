"""GPU check of the collapse safety net (namma.trainer.optimise / Trainer.rollback) on a prepared job.

    python tests/gpu_collapse_guard.py JOB_DIR REPO_DIR

JOB_DIR is any job whose priors stage is done (the laptop used ~/namma-test/q2-smoke/v2, the classroom smoke job);
it is hard-linked, never changed. Scripted held-out scores drive real training steps through (A) a collapse, one
rollback to the best point at half the position rate, and a recovery, and (B) two rollbacks then an early stop. Each
scenario trains 1,400 steps with 150k Gaussians (about 3 min on a 6 GB laptop GPU). 7 Dec 2026: passed.
"""
import json, os, shutil, sys, tempfile
from pathlib import Path
REPO = Path(sys.argv[2]); sys.path.insert(0, str(REPO))
import torch
from namma.workspace import Workspace
from namma.config import Config
from namma import trainer as T
src = Path(sys.argv[1])
tmp = Path(tempfile.mkdtemp(dir=str(Path.home() / "namma-test")))
for d in os.listdir(src):
    if d in ("train", "mesh", "export", "site", "outbox", "logs", "undistorted"): continue
    s = src / d
    (shutil.copytree(s, tmp / d, copy_function=os.link) if s.is_dir() else os.link(s, tmp / d))
for d in ("train", "logs"): (tmp / d).mkdir()
ws = Workspace(tmp)

def scenario(scores):
    cfg = Config.from_dict(json.load(open(src / "job.json"))["config"])
    tc = cfg.train
    tc.steps_per_frame, tc.steps, tc.checkpoint_every, tc.preview_every = 0, 1400, 200, 100_000
    tc.cap_max = tc.max_splats = 150_000
    trainer = T.Trainer(ws, cfg)
    script, real_eval, real_rb, events = iter(scores), trainer.evaluate, trainer.rollback, []
    def fake_eval(lpips=False):
        r = real_eval(lpips)
        r["real_psnr"], r["psnr"] = r["psnr"], next(script, r["psnr"])
        return r
    def rb(state, factor=0.5):
        before = trainer.scheduler.get_last_lr()[0]
        rate = real_rb(state, factor)
        same = all(torch.equal(trainer.splats[k].detach().cpu(), state["splats"][k]) for k in state["splats"])
        events.append({"step": trainer.step, "lr_before": before, "lr_after": rate,
                       "lr_in_optimizer": trainer.optimizers["means"].param_groups[0]["lr"], "splats_restored": same})
        return rate
    trainer.evaluate, trainer.rollback = fake_eval, rb
    history, exported = T.optimise(trainer, ws, "training", 0, 1, 0)
    lr_end = trainer.scheduler.get_last_lr()[0]
    trainer.evaluate = trainer.rollback = None  # drop the closures' hold on the GPU tensors
    torch.cuda.empty_cache()
    return history, exported, events, lr_end

h, exported, events, lr_end = scenario([18.0, 19.0, 17.0, 16.9, 18.0, 16.5, 16.0])
print("A rollbacks:", events); print("A history:", [e for e in h if "rollback_to" in e or "stopped" in e]); print("A exported step:", exported, "lr at end", lr_end)
assert len(events) == 1 and events[0]["step"] == 800 and events[0]["splats_restored"]
assert abs(events[0]["lr_after"] - events[0]["lr_before"] / 2) < 1e-12 and events[0]["lr_in_optimizer"] == events[0]["lr_after"]
assert exported == 400, exported
h, exported, events, _ = scenario([19.0, 15.0, 15.0, 15.0, 15.0, 15.0, 15.0])
print("B rollbacks:", [(e["step"], round(e["lr_after"], 8)) for e in events]); print("B history:", [e for e in h if "rollback_to" in e or "stopped" in e]); print("B exported step:", exported)
assert [e["step"] for e in events] == [400, 600] and any(e.get("stopped") and e["step"] == 800 for e in h) and exported == 200
print("SAFETY NET GPU CHECK PASSED")
print(open(ws.logs / "pipeline.log").read()[-1500:] if (ws.logs / "pipeline.log").exists() else "")
