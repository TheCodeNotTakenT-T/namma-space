import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")

with app.setup:
    import json
    import os
    import re
    import subprocess
    import sys
    import time
    from pathlib import Path

    import marimo as mo

    ROOT = Path("/opt/namma-quality")            # outside /marimo: a molab restart cannot half-restore it
    REPO_DIR = ROOT / "namma-space"
    REPO_URL = "https://github.com/TheCodeNotTakenT-T/namma-space.git"
    BRANCH = "round2"
    SOURCE_ROOT = "NammaSpaceBackups"
    REMOTE_ROOT = "NammaQuality"
    WALK_JOB = "01-01-hall-aec9693c6e"          # the evening multi-room build of 6 Dec, whose training collapsed
    STUDY = ["lr1", "default", "baseline"]       # selected by default, run in this order


@app.function
def tail(path, lines=25):
    try:
        text = Path(path).read_bytes()[-100000:].decode(errors="replace").replace("\r", "\n")
    except OSError:
        return ""
    return "\n".join([line for line in text.splitlines() if line.strip()][-lines:])


@app.function
def list_jobs():
    """Finished Namma Space jobs on Drive that have a camera solve (…-sfm-…) to reuse."""
    from gdrive_fsspec import GoogleDriveFileSystem
    fs = GoogleDriveFileSystem(token="cache", auth_kwargs={"use_local_webserver": False},
                               use_listings_cache=False, skip_instance_cache=True)
    jobs = []
    for folder in sorted(fs.ls(SOURCE_ROOT, detail=False)):
        name = folder.rstrip("/").rsplit("/", 1)[-1]
        if name.startswith("_") or name.endswith("-smoke"):
            continue
        entries = [p.rstrip("/").rsplit("/", 1)[-1] for p in fs.ls(folder, detail=False)]
        if any(re.fullmatch(r"\d+-sfm-[0-9a-f]+", e) for e in entries):
            jobs.append(name)
    return jobs


@app.function
def live_evals(job_dir):
    """Held-out scores written so far by a running training (train/metrics.jsonl)."""
    found = []
    try:
        for line in (Path(job_dir) / "train" / "metrics.jsonl").read_text().splitlines():
            if line.startswith('{"eval"'):
                found.append(json.loads(line)["eval"])
    except (OSError, ValueError, KeyError):
        pass
    return found


@app.function
def by_step(history):
    """'2.5k 17.9 · 5k 18.4 · …' and a one-word verdict: does held-out PSNR hold, or fall after a peak?"""
    points = [h for h in history if "step" in h and "psnr" in h]
    if not points:
        return ""
    best = max(points, key=lambda h: h["psnr"])
    last = points[-1]
    verdict = (f"**fell** {best['psnr'] - last['psnr']:.1f} dB below its best ({best['psnr']:.1f} at {best['step'] / 1000:g}k)"
               if best["psnr"] - last["psnr"] >= 1.5 else "holding" if last is best or best["psnr"] - last["psnr"] < 0.5
               else "slightly below its best")
    return " · ".join(f"{h['step'] / 1000:g}k {h['psnr']:.1f}" for h in points) + f" — {verdict}"


@app.cell
def _():
    # The code, cloned on first open and updated afterwards (the venv and builds are kept): from a git bundle
    # uploaded next to this notebook (namma-space*.bundle: the code is private), otherwise from REPO_URL.
    _env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    _bundles = [p for _folder in {mo.notebook_dir(), Path.cwd()} if _folder for p in Path(_folder).glob("namma-space*.bundle")]
    _source = str(max(_bundles, key=lambda p: p.stat().st_mtime)) if _bundles else REPO_URL
    if not (REPO_DIR / ".git").exists():
        REPO_DIR.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--branch", BRANCH, _source, str(REPO_DIR)], check=True, env=_env)
    else:
        subprocess.run(["git", "-C", str(REPO_DIR), "fetch", "-q", _source, BRANCH], check=True, env=_env)
        subprocess.run(["git", "-C", str(REPO_DIR), "checkout", "-q", "-B", BRANCH, "FETCH_HEAD"], check=True, env=_env)
    _code_file = REPO_DIR / "namma" / "experiment.py"
    mo.stop('"lr1"' not in (_code_file.read_text() if _code_file.exists() else ""), mo.md(
        "**This experiment needs the newer code from the bundle.** In the Files panel (left), upload "
        "`namma-space.bundle` (laptop: `namma-space/output/molab-studio/`) next to this notebook, then run this "
        "cell again with its ▶ button."))
    # A run before the bundle arrived leaves the older modules in memory; drop them so the new code loads.
    for _name in [m for m in sys.modules if m == "namma" or m.startswith("namma.")]:
        del sys.modules[_name]
    if str(REPO_DIR) not in sys.path:
        sys.path.insert(0, str(REPO_DIR))
    from namma import experiment, session
    from namma.workspace import read_json
    code = subprocess.run(["git", "-C", str(REPO_DIR), "log", "-1", "--format=%h %s"], capture_output=True, text=True).stdout.strip()
    return code, experiment, read_json, session


@app.cell
def _(code):
    mo.md(f"""
    # Why does training fall apart on long walks?

    A multi-room walk (6 Dec evening) and Gyan Mandir both peaked at training step 2,500 and then got worse, while
    single rooms trained fine. This trains that walk again under a few settings, on the **same frames, camera
    solve and depth maps** (from Google Drive), so the setting is the only difference, and shows each one's
    held-out score (photos never used for training) as it goes. Code: `{code}`.

    **Before you start:** GPU runtime, then connect Google Drive (Files panel > *Remote storage* > *Google Drive*,
    and run the cell it adds).

    1. **Find my jobs**, and keep `{WALK_JOB}` selected.
    2. **Start**. It runs by itself: GPU setup (about 15 min), its frames, solve and depth maps (about
       15-25 min, once), then each setting trains for about 20 min (the *default* one longer). About **2 hours**
       in all; the first result appears after about 1 hour.
    3. Watch the score line of each setting. A setting that fixes the problem keeps rising past 2.5k; one that
       does not **falls** after it. Send a screenshot of this section when the first setting finishes, and
       again at the end.

    You can close the tab; the run continues while molab lives. **If molab stops**, open this notebook again,
    connect Drive and press **Start** again: finished settings are skipped, training resumes from its newest
    checkpoint on Drive. The quick GPU test (0) is optional: skip it.
    """)
    return


@app.cell
def _():
    quick = mo.ui.run_button(label="0. Quick GPU test (optional, about 15 min)")
    quick
    return (quick,)


@app.cell
def _(code, quick, session):
    mo.stop(not quick.value)
    if not session.drive_connected():
        _out = mo.md("Connect Google Drive first (Files > Remote storage > Google Drive, run the inserted cell): "
                     "the compiled builds are cached there.")
    elif session.running("namma.experiment"):
        _out = mo.md("A test or experiment is already running; its progress is shown below.")
    else:
        _fork = session.ensure_gdrive_fork()
        (ROOT / "logs").mkdir(parents=True, exist_ok=True)
        with open(ROOT / "logs" / "launch.log", "ab") as _log:
            subprocess.Popen([sys.executable, "-m", "namma.experiment", "selftest", "--root", str(ROOT)], cwd=REPO_DIR,
                             env={**os.environ, "PYTHONPATH": str(REPO_DIR)}, stdin=subprocess.DEVNULL, stdout=_log,
                             stderr=subprocess.STDOUT, start_new_session=True)
        _out = mo.md(f"Quick test started with code `{code}` ({_fork}). Progress appears below.")
    _out
    return


@app.cell
def _():
    quick_refresh = mo.ui.refresh(default_interval="30s", options=["10s", "30s", "1m"])
    quick_refresh
    return (quick_refresh,)


@app.cell
def _(quick_refresh, read_json, session):
    quick_refresh
    _st = read_json(ROOT / "selftest.json", {})
    if not _st:
        _view = mo.md("Quick test: not run in this session.")
    else:
        _state = _st.get("state")
        if _state == "running" and not session.running("namma.experiment"):
            _state = "STOPPED (click 0 again)"
        _mins = int(((_st.get("finished") or time.time()) - _st.get("started", time.time())) // 60)
        _lines = [f"Quick test: **{str(_state).upper()}** · {_st.get('message', '')} · {_mins} min"]
        if _st.get("error"):
            _lines.append(f"```\n{_st['error']}\n```")
        _view = mo.vstack([mo.md("\n\n".join(_lines)), mo.accordion({
            "Quick test log": mo.md(f"```\n{tail(ROOT / 'logs' / 'selftest.log', 40)}\n```"),
            "Setup log": mo.md(f"```\n{tail(ROOT / 'logs' / 'setup.log')}\n```"),
            "Launch log": mo.md(f"```\n{tail(ROOT / 'logs' / 'launch.log')}\n```"),
        })])
    _view
    return


@app.cell
def _():
    find_jobs = mo.ui.run_button(label="1. Find my jobs on Drive")
    find_jobs
    return (find_jobs,)


@app.cell
def _(find_jobs, session):
    jobs = []
    if not find_jobs.value:
        _note = "Connect Google Drive, then click **1. Find my jobs on Drive**."
    elif not session.drive_connected():
        _note = "Google Drive is **not connected**: Files panel > Remote storage > Google Drive, run the cell it adds, then click 1 again."
    else:
        try:
            jobs = list_jobs()
            _note = f"Found {len(jobs)} job(s) with a camera solve." if jobs else f"No finished job with a camera solve in `{SOURCE_ROOT}/`."
        except Exception as _error:
            _note = f"Could not list Drive: `{type(_error).__name__}: {_error}`"
    mo.md(_note)
    return (jobs,)


@app.cell
def _(experiment, jobs):
    _default = WALK_JOB if WALK_JOB in jobs else (jobs[0] if jobs else None)
    job = mo.ui.dropdown(options=jobs, value=_default, label="Job whose frames, solve and depth maps to reuse", full_width=True)
    _labels = {f"{k}: {experiment.DESCRIPTIONS.get(k, '')}": k for k in experiment.VARIANTS}
    variants = mo.ui.multiselect(options=_labels, value=[label for label, k in _labels.items() if k in STUDY],
                                 label="Settings to train and compare (they run in this order)", full_width=True)
    start = mo.ui.run_button(label="2. Start / resume the experiment")
    mo.vstack([job, variants, start])
    return job, start, variants


@app.cell
def _(code, experiment, job, session, start, variants):
    mo.stop(not start.value)
    _problems = []
    if not session.drive_connected():
        _problems.append("Connect Google Drive (Files > Remote storage > Google Drive, run the inserted cell). "
                         "Without it nothing survives a molab stop.")
    if not job.value:
        _problems.append("Click **1. Find my jobs on Drive** and pick the job.")
    if not variants.value:
        _problems.append("Pick at least one setting.")
    if session.running("namma.experiment"):
        _problems.append("An experiment is already running; its progress is shown below.")
    if _problems:
        _out = mo.md("\n".join(f"- {p}" for p in _problems))
    else:
        _fork = session.ensure_gdrive_fork()
        (ROOT / "logs").mkdir(parents=True, exist_ok=True)
        _chosen = [v for v in experiment.VARIANTS if v in variants.value]
        _env = {**os.environ, "PYTHONPATH": str(REPO_DIR)}
        with open(ROOT / "logs" / "launch.log", "ab") as _log:
            subprocess.Popen([sys.executable, "-m", "namma.experiment", "run", "--source-job", job.value, "--variants", *_chosen,
                              "--until", "train", "--root", str(ROOT)], cwd=REPO_DIR, env=_env, stdin=subprocess.DEVNULL,
                             stdout=_log, stderr=subprocess.STDOUT, start_new_session=True)
        _out = mo.md(f"Started `{', '.join(_chosen)}` on `{job.value}` with code `{code}` ({_fork}). "
                     "Progress appears below; it keeps running if this tab closes.")
    _out
    return


@app.cell
def _():
    refresh = mo.ui.refresh(default_interval="30s", options=["10s", "30s", "1m"])
    refresh
    return (refresh,)


@app.cell
def _(experiment, read_json, refresh, session):
    refresh
    _st = read_json(ROOT / "status.json", {})
    _parts = [mo.md("**Google Drive:** " + ("connected" if session.drive_connected() else
                    "NOT connected: Files panel > Remote storage > Google Drive, then run the cell it inserts."))]
    if not _st:
        _parts.append(mo.md("No experiment in this session yet."))
    else:
        _state = _st.get("state")
        if _state == "running" and not session.running("namma.experiment"):
            _state = "STOPPED (the run is gone; click Start / resume to continue)"
        _elapsed = int(time.time() - _st.get("started", time.time()))
        _lines = [f"**{_state}** · `{_st.get('stage', '-')}` · {_st.get('message', '')}"
                  + f" · running {_elapsed // 3600} h {_elapsed % 3600 // 60:02d} min · code `{(_st.get('code') or '')[:7]}`"]
        _job_dir = Path(_st.get("job_dir", "/nonexistent"))
        _pipe = read_json(_job_dir / "status.json", {})
        if _pipe and "pipeline" in str(_st.get("stage")):
            _progress = _pipe.get("progress")
            _lines.append(f"Now `{_job_dir.name}`: stage `{_pipe.get('stage') or '-'}` · {_pipe.get('message', '')}"
                          + (f" · **{_progress:.0%}**" if isinstance(_progress, (int, float)) else ""))
            _live = by_step(live_evals(_job_dir))
            if _live:
                _lines.append(f"Held-out PSNR so far, by step: {_live}")
        for _name in experiment.VARIANTS:
            _m = _st.get(f"finished_{_name}")
            if _m:
                _lines.append(f"**{_name}** finished: held-out {_m.get('psnr') or 0:.2f} dB (colour-matched {_m.get('cc_psnr') or 0:.2f}), "
                              f"SSIM {_m.get('ssim') or 0:.3f}, LPIPS {_m.get('lpips') or 0:.3f}, {_m.get('gaussians') or 0:,} splats, "
                              f"{_m.get('minutes')} min"
                              + (f", kept step {_m['exported_step']:,}" if _m.get("exported_step") else "")
                              + f"<br>by step: {by_step(_m.get('eval_history') or [])}")
        for _name, _why in (_st.get("failed") or {}).items():
            _lines.append(f"**{_name} failed:** `{_why[-400:]}`")
        if _st.get("report_error"):
            _lines.append(f"Side-by-side pictures failed (the scores above stand): `{_st['report_error'][-300:]}`")
        if _st.get("error"):
            _lines.append(f"**Error:**\n```\n{_st['error']}\n```")
        _parts.append(mo.md("\n\n".join(_lines)))
        _report = ROOT / "report" / "report.md"
        if _st.get("state") == "finished" and _report.exists():
            _text = "\n".join(l for l in _report.read_text().splitlines() if not l.startswith("!["))
            _parts.append(mo.md(_text))
            for _sheet in sorted((ROOT / "report").glob("compare_*.jpg")):
                _parts.append(mo.image(src=_sheet.read_bytes(), width="100%"))
        _parts.append(mo.accordion({
            "Pipeline log": mo.md(f"```\n{tail(_job_dir / 'logs' / 'pipeline.log')}\n```"),
            "Experiment log": mo.md(f"```\n{tail(ROOT / 'logs' / 'experiment.log')}\n```"),
            "Setup log": mo.md(f"```\n{tail(ROOT / 'logs' / 'setup.log')}\n```"),
            "Launch log": mo.md(f"```\n{tail(ROOT / 'logs' / 'launch.log')}\n```"),
        }))
    mo.vstack(_parts)
    return


@app.cell
def _():
    show_downloads = mo.ui.run_button(label="Show download buttons for the comparison")
    show_downloads
    return (show_downloads,)


@app.cell
def _(read_json, show_downloads):
    mo.stop(not show_downloads.value)
    _st = read_json(ROOT / "status.json", {})
    _items = []
    if _st.get("state") == "finished":
        _report = sorted(p for p in (ROOT / "report").glob("*") if p.is_file())
        _items.append(mo.md(f"**Comparison** (also on Drive in `{REMOTE_ROOT}/{_st.get('job')}-report/`)"))
        _items += [mo.download(data=p.read_bytes(), filename=p.name, label=p.name) for p in _report]
        for _job in sorted((ROOT / "jobs").iterdir()):
            _files = sorted(p for p in (_job / "export" / "DOWNLOAD_THIS").rglob("*") if p.is_file())
            if _files:
                _items.append(mo.md(f"**Room `{_job.name}`** for the viewer (also on Drive in `{REMOTE_ROOT}/{_job.name}/`)"))
                _items += [mo.download(data=p.read_bytes(), filename=p.name, label=f"{p.name} ({p.stat().st_size / 2**20:.0f} MiB)")
                           for p in _files]
    _out = mo.vstack(_items) if _items else mo.md("No finished experiment yet.")
    _out
    return


if __name__ == "__main__":
    app.run()
