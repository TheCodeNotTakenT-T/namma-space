"""namma.local, the one-command build (build_space.sh), with a stand-in for `namma run`: video order, the smoke test
only once, status lines, the advice when training scores low, the Cloudflare token kept from the GPU work, the
summary, one build per folder. Linux only (file locks, process groups); no GPU needed.

    python tests/test_local_runner.py
"""
import fcntl
import json
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from namma import local  # noqa: E402

STAND_IN = r'''
import json, os, sys, time
from pathlib import Path
job = Path(sys.argv[1])
with open(os.environ["STAND_IN_CALLS"], "a") as f:
    f.write(json.dumps({"job": job.name, "token": os.environ.get("CLOUDFLARE_API_TOKEN")}) + "\n")

def status(**fields):
    path = job / "status.json"
    current = json.loads(path.read_text()) if path.exists() else {}
    current.update(fields, updated=time.time())
    path.write_text(json.dumps(current))

status(state="running", stage="frames", message="Picking sharp frames")
time.sleep(0.4)
status(stage="train", message="step 100/200, 1,000 Gaussians, PSNR 20.00, ~1 min left")
time.sleep(0.4)
if job.name.endswith("-smoke") or os.environ.get("STAND_IN_MODE") != "fail":
    if not job.name.endswith("-smoke"):
        (job / "stages").mkdir(exist_ok=True)
        (job / "stages" / "sfm.json").write_text(json.dumps({"metrics": {"registered": 512}}))
        (job / "stages" / "mesh.json").write_text(json.dumps({"metrics": {"coverage": {"on_path": 0.95, "surround": 0.41}}}))
        (job / "stages" / "train.json").write_text(json.dumps(
            {"metrics": {"psnr": 24.5, "ssim": 0.81, "lpips": 0.2, "gaussians": 2500000}}))
        (job / "stages" / "site.json").write_text(json.dumps({"metrics": {
            "title": "Test Hall", "walking": {"walkableSquareMetres": 321, "scaleSource": "the depth model"},
            "warnings": []}}))
        (job / "site").mkdir(exist_ok=True)
        (job / "site" / "index.html").write_text("<!doctype html>")
        (job / "site.zip").write_bytes(b"PK")
    status(state="finished", stage="site", message="done")
    sys.exit(0)
(job / "train").mkdir(exist_ok=True)
(job / "train" / "low-score.json").write_text(json.dumps({"psnr": 14.2, "min_psnr": 16.0}))
(job / "logs").mkdir(exist_ok=True)
with open(job / "logs" / "pipeline.log", "a") as f:
    f.write("12:00:00 train: Training did not converge\n")
status(state="failed", error="RuntimeError: Training did not converge (held-out PSNR 14.2 dB)")
sys.exit(1)
'''


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        sys.exit(1)


def main():
    local.POLL = 0.1
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        stand_in = tmp / "stand_in.py"
        stand_in.write_text(STAND_IN)
        calls = tmp / "calls.jsonl"
        os.environ["STAND_IN_CALLS"] = str(calls)
        command = lambda job: [sys.executable, str(stand_in), str(job)]  # noqa: E731

        def run(*argv):
            lines = []
            code = local.main([str(a) for a in argv], command=command, out=lines.append)
            return code, "\n".join(lines)

        def called():
            return [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []

        # Videos: a folder in name order with numbers read as numbers; other files and hidden files left out.
        clips = tmp / "clips"
        clips.mkdir()
        for name, size in (("10_hall.mp4", 3000), ("2_entrance.MOV", 2000), (".hidden.mp4", 10), ("notes.txt", 10)):
            (clips / name).write_bytes(os.urandom(size))
        check([p.name for p in local.find_videos([clips])] == ["2_entrance.MOV", "10_hall.mp4"],
              "a folder gives its videos in walking order (2 before 10), other and hidden files left out")
        for bad, why in (([tmp / "missing.mp4"], "a missing path"), ([tmp], "a folder without videos"),
                         ([clips / "10_hall.mp4", clips / "10_hall.mp4"], "the same video twice")):
            try:
                local.find_videos(bad)
                check(False, f"{why} is refused")
            except ValueError as error:
                check(True, f"{why} is refused ({error})")
        check(local.describe({"stage": "sfm", "message": "Matching frames"}) == "cameras: Matching frames"
              and local.describe({}) is None and local.describe({"stage": None, "message": "done", "state": "finished"})
              == "finished", "status lines name the studio's stations, and a finished job says so")

        # A whole build: smoke test, build, online, summary; the token never reaches the GPU work.
        from namma import publish
        published = []
        publish.run = lambda job, token: (published.append(token) or
                                          {"url": "https://test-hall.pages.dev", "editor": "https://test-hall.pages.dev/?studio=1#key=k"})
        os.environ["CLOUDFLARE_API_TOKEN"] = "secret-token"
        out = tmp / "spaces"
        code, text = run(clips, "--title", "Test Hall", "--out", out)
        print(text)
        check(code == 0, "a good build exits 0")
        check([c["job"].endswith("-smoke") for c in called()] == [True, False], "smoke test first, then the build")
        check(all(c["token"] is None for c in called()) and published == ["secret-token"],
              "the Cloudflare token goes to publishing only, never to the GPU work")
        check("smoke test · splats: step 100/200" in text and "build · frames: Picking sharp frames" in text,
              "status lines appear as the stages change")
        for wanted in ("1. 2_entrance.MOV", "2. 10_hall.mp4", "Smoke test passed.", "DONE  Test Hall",
                       "held-out PSNR 24.5 dB · SSIM 0.810 · LPIPS 0.200 · 2.50 M splats", "512 camera views placed",
                       "walkable floor: 321 m²", "fills 95% of views along the filmed path and 41% of views turned away",
"live link: https://test-hall.pages.dev", "site.zip", "http.server"):
            check(wanted in text, f"the output says {wanted!r}")
        job = next(p for p in out.iterdir() if p.is_dir() and not p.name.endswith("-smoke"))
        check((job / "logs" / "local-run.log").exists(), "the stage process's output is kept in the job's logs")

        # The same command again: the smoke test is not repeated; the build carries on (namma run skips done stages).
        os.environ.pop("CLOUDFLARE_API_TOKEN", None)
        before = len(called())
        code, text = run(clips, "--title", "Test Hall", "--out", out)
        check(code == 0 and [c["job"].endswith("-smoke") for c in called()[before:]] == [False],
              "a second run skips the passed smoke test and runs the build again")
        check("live link" not in text, "without a token nothing is published")

        # Training under the score check: a clear failure with the way out.
        os.environ["STAND_IN_MODE"] = "fail"
        code, text = run(clips, "--title", "Test Hall", "--out", out)
        print(text)
        check(code == 1, "a failed build exits 1")
        for wanted in ("FAILED  The build stopped: RuntimeError: Training did not converge",
                       "Training scored 14.2 dB", "--keep-low-score", "Training did not converge",
                       "Run the same command again"):
            check(wanted in text, f"the failure says {wanted!r}")
        code, text = run(clips, "--title", "Test Hall", "--out", out, "--keep-low-score")
        check((job / "train" / "keep-low-score").exists(), "--keep-low-score leaves the marker the trainer looks for")
        os.environ.pop("STAND_IN_MODE")

        # Bad settings and a second build in the same folder are refused before anything starts.
        before = len(called())
        code, text = run(clips, "--out", out, "--settings", "{not json")
        check(code == 2 and "ERROR" in text, "settings that are not JSON are refused")
        code, text = run(clips, "--out", out, "--settings", '{"train": 5}')
        check(code == 2 and "--settings must look like" in text, "settings of the wrong shape are refused")
        with open(out / "local.lock", "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, text = run(clips, "--out", out)
        check(code == 1 and "another build is running" in text, "one build at a time per folder")
        check(len(called()) == before, "nothing ran for the refused builds")
    print("ALL PASSED")


if __name__ == "__main__":
    main()
