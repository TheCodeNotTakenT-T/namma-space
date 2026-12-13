"""One isolated GPU experiment and a fresh static preview of the winner.

From this checkout in the prepared molab environment:
    .venv/bin/python scripts/realism_run.py /path/to/our-classroom.mp4 --publish-new

Only use --publish-new for team footage. Without that flag this stays local.
The script never resumes a job or reuses a Pages project. No Drive mount needed.
"""
import argparse
import gc
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def publish_new(ws, token):
    """Create-only. No KV, shared edit key, lookup by title, or update path."""
    from namma import publish

    account = publish._account(token)["id"]
    name = "namma-check-" + secrets.token_hex(10)
    path = f"/accounts/{account}/pages/projects"
    if publish._api(token, "GET", f"{path}/{name}") is not None:
        raise RuntimeError("Generated address already exists. No deployment.")
    result = publish._api(token, "POST", path, {"name": name, "production_branch": "main"})
    if not result or result.get("name") != name or not result.get("id"):
        raise RuntimeError("New project creation was not confirmed. No deployment.")
    fresh = publish._api(token, "GET", f"{path}/{name}")
    if (not fresh or fresh.get("id") != result["id"] or fresh.get("name") != name
            or fresh.get("latest_deployment") or fresh.get("canonical_deployment")
            or fresh.get("subdomain") != name + ".pages.dev"):
        raise RuntimeError("New project could not be verified empty. No deployment.")
    if publish._api(token, "GET", f"{path}/{name}/deployments") != []:
        raise RuntimeError("Project has deployment history or could not be checked. No deployment.")
    publish._deploy(ws, token, account, name, "Namma Space comparison")
    url = f"https://{name}.pages.dev"
    if not publish._answers(url):
        raise RuntimeError("Site or venue failed the read-back check. No retry on this project.")
    return url


def decision(before, after):
    """An outside win must survive both metrics and preserve ordinary views."""
    import numpy as np
    result = {}
    for key in ["interleaved", "outside"]:
        a, b = [[r for r in rows if r["group"] == key] for rows in [before, after]]
        if not a or [r["frame"] for r in a] != [r["frame"] for r in b]:
            raise ValueError("Test photographs differ or are missing")
        result[key] = {k: float(np.mean([y[k] - x[k] for x, y in zip(a, b)])) for k in ["psnr", "ssim", "holes"]}
        result[key]["wins"] = sum(y["psnr"] > x["psnr"] for x, y in zip(a, b)) / len(a)
    far, near = result["outside"], result["interleaved"]
    result["pass"] = (far["psnr"] >= .3 and far["ssim"] >= .003 and far["wins"] > .5
                      and near["psnr"] >= -.1 and near["ssim"] >= -.002 and far["holes"] <= .005)
    return result


def side_steps(tr, far, distance, out):
    """Unscored counterfactual. The cameras share an orientation but have no reference photo."""
    import cv2
    import torch

    f = tr.frames[sorted(far, key=distance.__getitem__)[len(far) // 2]]
    with torch.no_grad():
        for side in [-1, 1]:
            pose = f.c2w.clone().to(tr.device)
            pose[:3, 3] += pose[:3, 0] * (side * .35)
            rgb, _, _ = tr.draw(f, tr.tc.sh_degree, mode="RGB", c2w=pose)
            img = (rgb[0].clamp(0, 1) * 255).round().byte().cpu().numpy()
            if not cv2.imwrite(str(out / f"side{side}.png"), img[:, :, ::-1]):
                raise OSError("Could not save side step")


def run_trial(job, out, settings):
    import torch
    from namma import trainer
    from namma.config import Config
    from namma.workspace import Workspace, write_json
    from realism import trial, evaluate

    started = time.monotonic()
    out.mkdir()
    ws = Workspace(out)
    ws.dataset, ws.priors = job.dataset, job.priors
    shutil.copyfile(job.stages / "priors.json", ws.stages / "priors.json")
    torch.manual_seed(42)
    cfg = Config.from_dict({"train": settings})
    tr, near, far, distance = trial(ws, cfg)
    # Monitor only the usual interleaved subset. Never use the distant
    # photos to choose a checkpoint or trigger rollback.
    tr.test_ids = near
    try:
        history, restored = trainer.optimise(tr, ws, "trial", 0, 1, 0)
        rows = evaluate(tr, out, near, far, distance)
        side_steps(tr, far, distance, out)
        write_json(out / "scores.json", dict(steps=tr.steps, settings=settings, seed=42, train=tr.train_ids,
                                             rows=rows, history=history, restored=restored, actual_steps=tr.step,
                                             seconds=time.monotonic() - started, start_points=tr.start_points))
        return rows
    finally:
        tr._pool.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path, help="local video of a single space")
    parser.add_argument("--publish-new", action="store_true", help="only for the team's own footage")
    args = parser.parse_args()
    video = args.video.resolve(strict=True)
    if not video.is_file():
        parser.error("Supply a local video file")
    os.chdir(ROOT)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    branch = subprocess.check_output(["git", "branch", "--show-current"], text=True).strip()
    if branch != "codex/realism":
        parser.error("Start in the codex/realism checkout")
    token = os.environ.pop("CLOUDFLARE_API_TOKEN", None)
    if args.publish_new and not token:
        parser.error("Set CLOUDFLARE_API_TOKEN in the runner's secret environment before starting")
    import torch
    import cv2
    from compare_realism import compare, sheet
    from namma import pipeline
    from namma.workspace import Workspace, write_json

    if not torch.cuda.is_available():
        raise RuntimeError("This comparison requires CUDA")
    (ROOT / "output").mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="realism-", dir=ROOT / "output"))
    print("Experiment", revision, run, flush=True)
    started = time.monotonic()
    source = pipeline.prepare([video], run / "jobs", title="Namma Space preview")
    job = Workspace(source["job"])
    if pipeline.run(job.root, until="priors"):
        raise RuntimeError(f"Camera or depth stage failed. See {job.logs}")
    if not job.receipt("priors")["metrics"].get("priors"):
        raise RuntimeError("Depth is unavailable. This is not the intended full-scale comparison.")
    control = {"init_scale": .1}
    candidate = {"init_scale": .65}
    before = run_trial(job, run / "before", control)
    gc.collect()
    torch.cuda.empty_cache()
    after = run_trial(job, run / "after", candidate)
    gc.collect()
    torch.cuda.empty_cache()
    compare(job.dataset, run / "before", run / "after", run / "pictures")
    for name in ("side-1.png", "side1.png"):
        sheet(run / "pictures" / name,
              [cv2.imread(str(run / stage / name)) for stage in ("before", "after")],
              ["Before    no reference", "After    no reference"])
    result = decision(before, after)
    result["revision"] = revision
    winner = candidate if result["pass"] else control
    result["site_settings"] = winner
    write_json(run / "result.json", result)
    print(json.dumps(result, indent=2), flush=True)
    # Restore full path coverage for the visit. The test missing an entire
    # section of the walk must never itself become the demonstration.
    metadata = job.job
    metadata["config"]["train"].update(winner)
    write_json(job.root / "job.json", metadata)
    if pipeline.run(job.root, until="site"):
        raise RuntimeError(f"Site build failed. See {job.logs}")
    site = job.receipt("site")["metrics"]
    if not site.get("walking") or not site["walking"].get("opening"):
        raise RuntimeError("No verified walking opening. Keeping this build local.")
    result.update(site=site, scores=job.receipt("train")["metrics"], seconds=time.monotonic() - started)
    write_json(run / "result.json", result)
    print("Local result", run / "result.json", job.root / "site.zip", flush=True)
    if args.publish_new:
        result["url"] = publish_new(job, token)
        write_json(run / "result.json", result)
        print("Fresh static preview", result["url"], flush=True)


if __name__ == "__main__":
    main()
