"""Quality experiment: retrain a finished room under several settings and compare them.

Every variant reuses the finished job's frames, camera solve and depth priors from Google Drive, so the
only difference between the results is the setting being tested. They are downloaded once: the first
variant restores them (and rebuilds the depth maps), later variants link to its files. Each variant is an
ordinary pipeline job (priors repair -> train [-> collision mesh -> export]); with --until train it stops
after training, which is all the comparison needs. One variant failing does not stop the others.

Runs detached from the molab notebook, with the notebook's Python (it holds the Google Drive login):

    python -m namma.experiment run --source-job JOB [--variants lr1 default baseline] [--until train]
    python -m namma.experiment selftest [--root /opt/namma-quality]   # ~10 min GPU check before the long run

Folders: <root>/jobs/<job>-<variant>/ (pipeline jobs), <root>/report/ (side-by-side renders and scores),
<root>/status.json + logs/ (what the notebook shows). On Drive: NammaQuality/<job>-<variant>/ (checkpoints
and results, for resuming after a molab shutdown) and NammaQuality/<job>-report/.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SOURCE_ROOT = "NammaSpaceBackups"
REMOTE_ROOT = "NammaQuality"
UPLOAD_WAIT = 3 * 3600

# What each variant changes, on top of today's defaults (a job's settings are not part of its Drive backup).
VARIANTS = {  # in the order the notebook runs them: the likeliest fix first
    "lr1": {"train": {"means_lr_scale": 1.0}},  # positions (and MCMC's position noise) at gsplat's usual rate
    "default": {"train": {"strategy": "default", "max_gaussians": 3_000_000}},  # 3DGS densification: no MCMC moves
    "baseline": {},                         # today's trainer: the Round 1 room, and the multi-room walk that collapsed (6 Dec)
    "plain": {"train": {"depth_lambda": 0.0, "depth_lambda_end": 0.0, "normal_lambda": 0.0, "init": "sparse",
                        "erank_lambda": 0.0, "carve_radius": 0.0}},  # the 9-11 Dec recipe: no priors, needle penalty or carving
    "depth-hold": {"train": {"depth_lambda_end": 0.2}},  # the depth priors keep their full weight to the end
    "sparse": {"train": {"init": "sparse"}},  # camera-solve points only (that walk started 20% above cap_max)
    "ppisp": {"train": {"ppisp": True}},    # NVIDIA PPISP colour model instead of the per-frame affine fix
    # 11 Dec: the plain recipe (no priors) raised held-out PSNR but looked hazier off the filmed path than Round 2,
    # which trained with these. Judge them by depth_err / depth_bad as well as PSNR.
    "geometry": {"train": {"depth_lambda": 0.2, "depth_lambda_end": 0.02, "normal_lambda": 0.05, "init": "dense"}},
    "geometry-clean": {"train": {"depth_lambda": 0.2, "depth_lambda_end": 0.02, "normal_lambda": 0.05, "init": "dense",
                                 "erank_lambda": 0.01, "carve_radius": 0.25}},
}
DESCRIPTIONS = {
    "lr1": "Positions learn at gsplat's usual rate, not 3-7x it (the long-walk suspect)",
    "default": "Original 3DGS growth and pruning instead of MCMC (no relocation, no position noise)",
    "baseline": "Today's trainer, unchanged (should collapse again: the reference)",
    "depth-hold": "Depth priors keep their full weight to the end instead of fading to a tenth",
    "sparse": "Start from the camera-solve points only (no extra depth points)",
    "ppisp": "PPISP colour model: exposure, vignetting, colour and response per frame",
    "plain": "The 9-11 Dec plain recipe: no depth or normal priors, sparse start, no needle penalty or carving",
    "geometry": "Round 2's geometry: depth and normal priors and a dense start from them",
    "geometry-clean": "Geometry priors plus the needle penalty and floaters cleared from the walked path",
}
# Every variant: no score gate (a poor variant must still report its scores).
EXPERIMENT_SETTINGS = {"train": {"min_psnr": 0.0}}
INPUTS = ("frames", "sfm", "priors")             # the stages every variant shares
SHARED = ("frames", "sfm", "dataset", "priors")  # their folders; later stages replace files there, never edit them


def _link(src, dst):
    """A hard link costs no space; a copy where links are not possible."""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


class Run:
    def __init__(self, root, fs="drive", extra_settings=None):
        self.root, self.fs, self.extra = Path(root), fs, extra_settings or {}
        self.jobs, self.logs, self.done_dir = self.root / "jobs", self.root / "logs", self.root / "done"
        self.venv_py = REPO / ".venv" / "bin" / "python"

    # ---- bookkeeping ----------------------------------------------------------------------------
    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=1, default=str))
        tmp.replace(path)

    @staticmethod
    def read(path):
        try:
            return json.loads(Path(path).read_text())
        except (OSError, ValueError):
            return {}

    def status(self, **fields):
        self.write(self.root / "status.json", {**self.read(self.root / "status.json"), **fields, "updated": time.time()})

    def log(self, message):
        self.logs.mkdir(parents=True, exist_ok=True)
        with open(self.logs / "experiment.log", "a") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {message}\n")

    def done(self, stage):
        return (self.done_dir / f"{stage}.json").exists()

    def mark(self, stage, **info):
        self.write(self.done_dir / f"{stage}.json", {"time": time.time(), **info})

    def run(self, cmd, log_name, env, cwd=REPO):
        self.log(f"{log_name}: {' '.join(map(str, cmd))}")
        with open(self.logs / f"{log_name}.log", "ab") as out:
            code = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                  stdout=out, stderr=subprocess.STDOUT).returncode
        if code:
            raise RuntimeError(f"{log_name} failed with exit code {code}; see {self.logs / (log_name + '.log')}")

    @staticmethod
    def notebook_env():
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(p for p in (str(REPO), env.get("PYTHONPATH", "")) if p)
        return env

    @staticmethod
    def venv_env():
        """molab sets PYTHONPATH/PYTHONSAFEPATH for its own Python; they break the GPU venv."""
        return {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSAFEPATH", "PYTHONHOME")}

    # ---- stages --------------------------------------------------------------------------------
    def setup(self, need_ppisp):
        if not (self.done("setup") and self.venv_py.exists()):
            self.status(stage="setup", message="Installing the GPU environment (compiled builds come from the Drive cache)")
            for remote in (f"{SOURCE_ROOT}/_build-cache", f"{REMOTE_ROOT}/_build-cache"):
                try:
                    self.run([sys.executable, "-m", "namma.backup", "cache-pull", "--remote", remote, "--fs", self.fs], "setup", self.notebook_env())
                except RuntimeError as error:  # no cache only means a longer compile
                    self.log(f"setup: build cache {remote} not pulled: {error}")
            self.run(["bash", REPO / "molab_setup.sh"], "setup", self.venv_env())
            try:
                self.run([sys.executable, "-m", "namma.backup", "cache-push", "--remote", f"{REMOTE_ROOT}/_build-cache", "--fs", self.fs],
                         "setup", self.notebook_env())
            except RuntimeError as error:
                self.log(f"setup: build cache not saved: {error}")
            self.mark("setup")
        if need_ppisp:
            check = subprocess.run([str(self.venv_py), "-c", "import ppisp; print(ppisp.__version__)"], capture_output=True, text=True, env=self.venv_env())
            if check.returncode:
                raise RuntimeError("PPISP did not build in setup (see the newest setup-logs/*/build-ppisp.log); the ppisp variant cannot run")
            self.log(f"setup: ppisp {check.stdout.strip()} available")

    def donor(self, job, variant):
        """Another variant of this experiment, on this machine, whose frames, solve and priors are finished."""
        from namma.config import Config
        from namma.pipeline import SECTIONS
        from namma.workspace import Workspace
        for other in sorted(self.jobs.glob(f"{job}-*")):
            ws = Workspace(other)
            if other.name == f"{job}-{variant}" or not ws.job:
                continue
            cfg = Config.from_dict(ws.job["config"], stored=True)
            if all(ws.is_done(stage, cfg.stage_hash(*SECTIONS[stage])) for stage in INPUTS):
                return ws
        return None

    def prepare(self, job, variant):
        """A pipeline job holding the finished job's frames, solve and priors, with the variant's settings."""
        sys.path.insert(0, str(REPO))
        from namma import backup
        from namma.config import Config
        from namma.pipeline import SECTIONS
        from namma.workspace import Workspace
        name = f"{job}-{variant}"
        ws = Workspace(self.jobs / name)
        remote = f"{REMOTE_ROOT}/{name}"
        if not self.done(f"base-{variant}"):
            donor = self.donor(job, variant)
            if donor:  # downloaded and rebuilt once: link to that variant's files
                self.status(stage=f"{variant}: inputs", message=f"Reusing the frames, solve and depth maps of {donor.root.name}")
                for folder in SHARED:
                    shutil.rmtree(ws.root / folder, ignore_errors=True)
                    if (donor.root / folder).exists():
                        shutil.copytree(donor.root / folder, ws.root / folder, copy_function=_link)
                for stage in INPUTS:
                    self.write(ws.stages / f"{stage}.json", donor.receipt(stage))
                self.log(f"inputs {variant}: linked from {donor.root.name}")
            else:
                self.status(stage=f"{variant}: restore", message=f"Copying the camera solve and priors from {SOURCE_ROOT}/{job}")
                self.log(f"restore {variant}: {backup.restore(ws.root, f'{SOURCE_ROOT}/{job}', self.fs)}")
            missing = [s for s in INPUTS if not ws.receipt(s)]
            if missing:
                raise RuntimeError(f"{SOURCE_ROOT}/{job} has no verified {', '.join(missing)} backup to reuse")
            # A job's settings file is not part of its Drive backup, so variants start from today's defaults
            # (the settings that produced the Round 1 room) plus their own change.
            settings = Config().to_dict()
            for source in (EXPERIMENT_SETTINGS, VARIANTS[variant], self.extra):
                for section, values in source.items():
                    settings[section].update(values)
            cfg = Config.from_dict(settings)
            ws.invalidate_from("train")  # the finished job's room is not this variant's result
            for folder in ("train", "mesh", "export", "site"):
                shutil.rmtree(ws.root / folder, ignore_errors=True)
            ws.train.mkdir()
            self.write(ws.root / "job.json", {"job_id": name, "title": f"{job} ({variant})", "videos": [], "smoke": False,
                                              "created": time.time(), "experiment_of": f"{SOURCE_ROOT}/{job}", "variant": variant,
                                              "config": cfg.to_dict()})
            # Same frames, solve and priors under this job's settings hashes: the pipeline skips frames/sfm
            # and rebuilds only the depth maps from the restored metric scale (repair mode, a few minutes);
            # with a donor's linked depth maps it skips priors too.
            for stage in ("frames", "sfm", "priors"):
                self.write(ws.stages / f"{stage}.json", {**ws.receipt(stage), "settings": cfg.stage_hash(*SECTIONS[stage])})
            self.mark(f"base-{variant}", job=job)
        if self.read(self.done_dir / f"base-{variant}.json").get("job") != job:
            raise RuntimeError(f"{self.root} already holds an experiment on another job; start a new molab session")
        backup.ensure_folders([REMOTE_ROOT, remote], self.fs)
        self.status(stage=f"{variant}: restore", message=f"Looking for this variant's own checkpoints in {remote}")
        self.log(f"restore {variant} checkpoints: {backup.restore(ws.root, remote, self.fs)}")
        return ws, remote

    @staticmethod
    def finished(ws, until):
        """The pipeline ran every stage, or stopped as asked after `until` with that stage's receipt."""
        state = Run.read(ws.root / "status.json").get("state")
        return state == "finished" or bool(until and state == "paused" and ws.receipt(until))

    def train(self, ws, remote, variant, until=None):
        if self.finished(ws, until):
            self.log(f"{variant}: already finished")
            return
        (ws.root / "logs").mkdir(parents=True, exist_ok=True)
        since = time.time()  # before the pipeline starts: its ending, however quick, counts for this uploader
        with open(ws.root / "logs" / "uploader.log", "ab") as out:
            uploader = subprocess.Popen([sys.executable, "-m", "namma.backup", "upload", "--job", str(ws.root), "--remote", remote,
                                         "--fs", self.fs, "--since", repr(since)],
                                        cwd=REPO, env=self.notebook_env(), stdin=subprocess.DEVNULL, stdout=out,
                                        stderr=subprocess.STDOUT, start_new_session=True)
        self.status(stage=f"{variant}: pipeline", message="Depth maps, then training", job_dir=str(ws.root), variant=variant)
        ok = False
        try:
            self.run([self.venv_py, "-m", "namma", "run", "--job", ws.root] + (["--until", until] if until else []),
                     f"pipeline-{variant}", self.venv_env())
            ok = True
        finally:
            self.status(stage=f"{variant}: upload", message="Waiting for the last Drive uploads")
            try:  # after a failure the uploader may never see a final state: do not wait for hours
                uploader.wait(timeout=UPLOAD_WAIT if ok else 900)
            except subprocess.TimeoutExpired:
                self.log(f"{variant}: uploader still running after the wait; see backup_status.json")
        if not self.finished(ws, until):
            state = self.read(ws.root / "status.json")
            raise RuntimeError(f"{variant} pipeline ended as {state.get('state')}: {state.get('error')}")

    def report(self, job, workspaces):
        sys.path.insert(0, str(REPO))
        from namma import backup
        out = self.root / "report"
        self.status(stage="compare", message="Rendering held-out views from every result")
        self.run([self.venv_py, "-m", "namma", "compare", "--jobs", *[ws.root for ws in workspaces.values()],
                  "--names", *workspaces.keys(), "--out", out], "compare", self.venv_env())
        fs, base = backup.drive_fs(self.fs)
        remote = f"{base}{REMOTE_ROOT}/{job}-report"
        backup.ensure_folders([REMOTE_ROOT, f"{REMOTE_ROOT}/{job}-report"], self.fs)
        for path in sorted(out.iterdir()):
            if path.is_file():
                backup.put_verified(fs, path, f"{remote}/{path.name}")
        self.log(f"report uploaded to {REMOTE_ROOT}/{job}-report")
        return self.read(out / "report.json")

    def main(self, job, variants, until=None):
        unknown = [v for v in variants if v not in VARIANTS]
        if unknown:
            raise SystemExit(f"Unknown variant(s) {unknown}; choose from {sorted(VARIANTS)}")
        self.root.mkdir(parents=True, exist_ok=True)
        commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.status(state="running", stage="starting", message="", error=None, job=job, variants=variants, started=time.time(),
                    code=commit, until=until, failed={})
        self.log(f"experiment on {job}: {variants} until {until or 'the end'} (code {commit[:7]})")
        try:
            self.setup(need_ppisp=any(VARIANTS[v].get("train", {}).get("ppisp") for v in variants))
            workspaces, failed = {}, {}
            for variant in variants:
                try:
                    ws, remote = self.prepare(job, variant)
                    self.train(ws, remote, variant, until)
                except Exception as error:  # one broken setting must not cost the others their run
                    failed[variant] = f"{type(error).__name__}: {error}"[-2000:]
                    self.log(f"{variant} FAILED: " + traceback.format_exc()[-4000:])
                    self.status(failed=failed)
                    continue
                workspaces[variant] = ws
                self.status(**{f"finished_{variant}": self.read(ws.stages / "train.json").get("metrics", {})})
            if not workspaces:
                raise RuntimeError("Every setting failed: " + "; ".join(f"{k}: {v}" for k, v in failed.items()))
            try:
                report = self.report(job, workspaces)
            except Exception as error:  # the scores are in; the side-by-side pictures are a nicety
                self.log("compare FAILED: " + traceback.format_exc()[-4000:])
                self.status(report_error=f"{type(error).__name__}: {error}"[-2000:])
                report = {}
            done = f"Finished {len(workspaces)} of {len(variants)} settings" + (f" ({', '.join(failed)} failed)" if failed else "")
            self.status(state="finished", stage="done", message=f"{done}: compare the results below, or in Drive {REMOTE_ROOT}/{job}-report",
                        report=report.get("jobs"))
            return 0
        except BaseException as error:
            self.status(state="failed", error=f"{type(error).__name__}: {error}"[-4000:])
            self.log("FAILED: " + traceback.format_exc()[-4000:])
            return 1

    def selftest(self):
        """About 10 minutes on the GPU before the long run: tests/run_local_experiment.py on the bundled clip
        (tiny room, both variants, PPISP killed and resumed, report) with a local folder standing in for Drive.
        Shares the setup with the real run; writes <root>/selftest.json, never touches status.json."""
        state = self.root / "selftest.json"
        self.root.mkdir(parents=True, exist_ok=True)
        self.status = lambda **fields: None   # the experiment's status.json stays untouched
        self.write(state, {"state": "running", "started": time.time(), "message": "Installing the GPU environment"})
        try:
            self.setup(need_ppisp=True)
            self.write(state, {**self.read(state), "message": "Training two tiny rooms, killing and resuming one"})
            self.run([self.venv_py, REPO / "tests" / "run_local_experiment.py", REPO / "tests" / "sample" / "classroom_30s.mp4",
                      self.root / "selftest"], "selftest", self.venv_env())
            self.write(state, {**self.read(state), "state": "passed", "message": "All checks passed", "finished": time.time()})
            return 0
        except BaseException as error:
            self.write(state, {**self.read(state), "state": "failed", "error": f"{type(error).__name__}: {error}"[-4000:]})
            self.log("SELFTEST FAILED: " + traceback.format_exc()[-4000:])
            return 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m namma.experiment")
    parser.add_argument("command", choices=["run", "selftest"])
    parser.add_argument("--source-job", help="finished job folder name in NammaSpaceBackups/ on Drive (run)")
    parser.add_argument("--variants", nargs="+", default=["lr1", "default", "baseline"])
    parser.add_argument("--root", default="/opt/namma-quality")
    parser.add_argument("--fs", default="drive", help="tests: local:/folder stands in for Google Drive")
    parser.add_argument("--settings", help='tests: JSON merged into every variant, e.g. {"train": {"steps": 300}}')
    parser.add_argument("--until", choices=["train", "mesh", "export"], help="stop each variant after this stage "
                        "(train: the comparison needs nothing more)")
    args = parser.parse_args(argv)
    extra = json.loads(args.settings) if args.settings else None
    if args.command == "selftest":
        return Run(args.root, args.fs, extra).selftest()
    if not args.source_job:
        parser.error("run needs --source-job")
    return Run(args.root, args.fs, extra).main(args.source_job, args.variants, args.until)


if __name__ == "__main__":
    sys.exit(main())
