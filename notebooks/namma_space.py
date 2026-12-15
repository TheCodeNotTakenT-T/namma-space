import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium", app_title="Namma Space Studio")


@app.cell(hide_code=True)
def _():
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    import marimo as mo

    # The studio's own checkout. On molab it is fresh in every session (molab restores files in /marimo but
    # not .git or the GPU environment). A folder that exists without .git, such as a developer's copy, is
    # used as it is. The code comes from a git bundle next to this notebook (namma-space*.bundle, for code
    # not yet on GitHub; the studio asks for it when needed), otherwise from SOURCE.
    REPO = Path(os.environ.get("NAMMA_STUDIO_REPO", "/opt/namma-space"))
    SOURCE = "https://github.com/TheCodeNotTakenT-T/namma-space.git"
    BRANCH = "round2"
    JOBS = Path(os.environ.get("NAMMA_STUDIO_JOBS", "/opt/namma-jobs"))
    BACKUPS = "NammaSpaceBackups"  # Google Drive folder holding every job's backups
    return BACKUPS, BRANCH, JOBS, Path, REPO, SOURCE, json, mo, os, subprocess, sys


@app.cell(hide_code=True)
def _(mo):
    code_upload = mo.ui.file(filetypes=[".bundle"], label="Upload namma-space.bundle", max_size=500_000_000)
    return (code_upload,)


@app.cell(hide_code=True)
def _(BRANCH, Path, REPO, SOURCE, code_upload, mo, os, subprocess, sys):
    def _git(*args):
        return subprocess.run(["git", *map(str, args)], capture_output=True, text=True,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})

    def _building():
        """A build runs on this machine (namma.driver): its stages import code as they start, so it must not change."""
        for _cmd in Path("/proc").glob("[0-9]*/cmdline"):
            try:
                if b"namma.driver" in _cmd.read_bytes():
                    return True
            except OSError:
                continue
        return False

    def _bundle_from_drive(dest):
        """A molab session reset loses the bundle next to the notebook too (8 Dec, twice in one day). The newest one is
        also kept on Google Drive in parts of under 7 MB (Drive folder NammaSpaceAgent/code: part files and SHA256), so
        once this session has a Google login (molab's Remote storage cell) it comes back from there. None otherwise."""
        try:
            import hashlib
            import pydata_google_auth.cache
            if not os.path.exists(pydata_google_auth.cache.READ_WRITE._path):
                return None  # no login yet: never start a sign-in prompt from here
            from gdrive_fsspec import GoogleDriveFileSystem
            _fs = GoogleDriveFileSystem(use_listings_cache=False, skip_instance_cache=True,
                                        auth_kwargs={"use_local_webserver": False})
            _names = sorted(Path(p).name for p in _fs.ls("NammaSpaceAgent/code", detail=False))
            _parts = [n for n in _names if n.startswith("namma-space.bundle.part")]
            _want = _fs.cat_file("NammaSpaceAgent/code/SHA256").decode().split()[0] if "SHA256" in _names else None
            _data = b"".join(_fs.cat_file(f"NammaSpaceAgent/code/{n}") for n in _parts)
            if not _parts or (_want and hashlib.sha256(_data).hexdigest() != _want):
                return None
            dest.write_bytes(_data)
            return dest
        except Exception:  # no Drive, no folder, or no network: the studio asks for the bundle as before
            return None

    _here = Path(mo.notebook_dir() or Path.cwd())
    if code_upload.value:  # kept next to the notebook, so later sessions find it without asking
        (_here / "namma-space.bundle").write_bytes(code_upload.contents())
    _bundles = [p for _folder in {_here, Path.cwd()} for p in Path(_folder).glob("namma-space*.bundle")]
    if not _bundles and _bundle_from_drive(_here / "namma-space.bundle"):
        _bundles = [_here / "namma-space.bundle"]
    _source = str(max(_bundles, key=lambda p: p.stat().st_mtime)) if _bundles else SOURCE  # the newest upload
    if REPO.exists() and not any(REPO.iterdir()):  # an empty folder is not a developer's copy
        REPO.rmdir()
    _held = (REPO / ".git").exists() and (REPO / "namma" / "drive_login.py").exists() and _building()
    if _held:  # keep the checkout the running build uses; a newer bundle loads once it has finished
        _update = None
    elif (REPO / ".git").exists():
        _update = _git("-C", REPO, "fetch", "-q", _source, BRANCH)
        if not _update.returncode:
            _update = _git("-C", REPO, "checkout", "-q", "-B", BRANCH, "FETCH_HEAD")
    elif not REPO.exists():
        REPO.parent.mkdir(parents=True, exist_ok=True)
        _update = _git("clone", "-q", "--branch", BRANCH, _source, REPO)
    else:
        _update = None
    # Git's own message matters only when an uploaded bundle could not be used.
    _problem = _update.stderr.strip() if _bundles and _update is not None and _update.returncode else ""
    # The newest module this notebook imports (keep it current): the public repository lags behind the bundle,
    # so a checkout without it must ask for the bundle rather than fail on an import (6 Dec: public round2 has
    # studio.py but not resume.py; later that day drive_login.py was added).
    mo.stop(not (REPO / "namma" / "drive_login.py").exists(), mo.Html(
        '<style>:root, :root.dark, :root.light { --background: #0b0c0e; } html, body { background: #0b0c0e; }</style>'
        '<div style="background:#111316;color:#f4f2ec;border:1px solid #30343b;border-radius:8px;padding:26px 28px;'
        'font:15px/1.55 Barlow,\'Segoe UI\',system-ui,sans-serif">'
        '<div style="font:700 30px/1 \'Barlow Condensed\',\'Arial Narrow\',sans-serif;text-transform:uppercase;'
        'letter-spacing:.03em">Namma Space <span style="color:#ffd400">Studio</span></div>'
        '<p style="color:#a5a9b2;max-width:62ch;margin:14px 0 18px">This studio needs code newer than the public '
        'repository, so it comes with this notebook as one file, <b style="color:#f4f2ec">namma-space.bundle</b>. Upload it '
        'here once: it is kept next to the notebook, so later sessions start straight away. Upload a newer bundle the '
        'same way. Or, if the newest bundle is on your Google Drive (folder NammaSpaceAgent/code): sign in to Google '
        'Drive in molab (Files, Remote storage, Google Drive; paste the code Google shows), then press Run all.</p>'
        + code_upload.text
        + (f'<pre style="color:#ff6b5e;white-space:pre-wrap;margin-top:14px">{_problem}</pre>' if _problem else "")
        + "</div>"))
    sys.path.insert(0, str(REPO))
    # Python keeps imported modules for the life of the kernel. After a failed or older import (6 Dec: the public
    # checkout's studio, kept after the bundle replaced it, broke route()), re-running this cell must load the
    # checkout as it is now, so drop every copy held in memory first.
    for _name in [m for m in sys.modules if m == "namma" or m.startswith("namma.")]:
        del sys.modules[_name]
    from namma import backup, drive_login, publish, resume, session, site, studio
    from namma.workspace import Workspace
    code = _git("-C", REPO, "log", "-1", "--format=%h").stdout.strip() or "local copy"
    code_note = ("The new bundle is saved. A build is running from the current code, so the new code loads when it "
                 "has finished: reload this page then." if _held and code_upload.value else "")
    gpu = session.gpu()
    mo.Html(studio.STYLE)  # first, so every control drawn later picks up the studio's look
    return Workspace, backup, code, code_note, drive_login, gpu, publish, resume, session, site, studio


@app.cell(hide_code=True)
def _(mo):
    refresh = mo.ui.refresh(options=["5s", "15s", "1m"], default_interval="5s")
    # A timer tick must not close the result, sign-in or publishing panels while someone uses them.
    get_saved, set_saved = mo.state(None)
    get_web, set_web = mo.state(False)
    get_setup, set_setup = mo.state(None)
    return get_saved, get_setup, get_web, refresh, set_saved, set_setup, set_web


@app.cell(hide_code=True)
def _(BACKUPS, REPO, cf_token, get_web, gpu, mo, publish, refresh, session, set_web, studio):
    refresh
    machine = {"drive": session.drive_connected(), "setup": session.setup_state(REPO)}
    # A Cloudflare token pasted in step 03 that passed its check, or one remembered on Drive (read once).
    machine["token"] = publish.usable_token(cf_token.value, BACKUPS)
    if bool(machine["token"]) != get_web():
        set_web(bool(machine["token"]))
    mo.Html(studio.masthead(gpu, machine["drive"], machine["setup"]["state"], bool(machine["token"]), refresh.text))
    return (machine,)


@app.cell(hide_code=True)
def _(JOBS, Path, build_anyway, carry_on, get_launch, get_saved, keep, mo, refresh, set_saved, stop, studio):
    refresh
    view = studio.build_view(JOBS)
    _launch = get_launch()
    _finished = view and view["state"] == "finished"
    _report = {k: v for k, v in view.items() if k != "elapsed"} if _finished else None
    if get_saved() != _report:
        set_saved(_report)
    _body = ""
    if _launch and _launch.get("elsewhere"):
        _body = studio.continued(studio.notice(studio.esc(_launch["text"])))
    if view and not _finished:
        _route = studio.route(view, stop.text, carry_on.text, keep.text, build_anyway.text)
        if view["preview"]:
            _route += mo.image(src=Path(view["preview"]).read_bytes(), caption="Latest training check: photo, render, depth",
                               style={"marginTop": "14px", "borderRadius": "6px"}).text
        _body += studio.current_space(view, _route)
    mo.Html(_body) if _body else None
    return (view,)


@app.cell(hide_code=True)
def _(Workspace, get_saved, get_web, mo, publish, put_online, site, studio):
    _view = get_saved()
    _out = None
    if _view:
        _ws = Workspace(_view["job"])
        _zip = _ws.root / "site.zip"
        if not _zip.exists():  # restored from Drive: the folder comes back, the zip is remade
            site.zip_site(_ws)
        _record = _view["online"]

        def _website():
            if _record.get("state") == "online":  # the copy carries the places saved on the live site so far
                try:
                    site.add_places(_ws, publish.live_places(_record["url"]))
                except Exception:
                    pass
            return _zip.read_bytes()

        _name = "".join(c if c.isalnum() else "-" for c in (_view["title"] or "space")).strip("-").lower()
        _download = mo.download(data=_website, filename=f"{_name}-website.zip", label="Download the website")
        _actions = studio.online(_record, get_web(), put_online.text, _download.text)
        _out = mo.Html(studio.current_space(_view, studio.result(_view, _zip.stat().st_size, _actions)))
    _out
    return


@app.cell(hide_code=True)
def _(mo):
    install = mo.ui.run_button(label="Install now")
    return (install,)


@app.cell(hide_code=True)
def _(mo):
    drive_connect = mo.ui.run_button(label="Connect Google Drive")
    drive_code = mo.ui.text(placeholder="Paste the code Google shows", full_width=True)
    drive_finish = mo.ui.run_button(label="Connect")
    get_drive_link, set_drive_link = mo.state(None)
    get_drive_note, set_drive_note = mo.state(None)
    return drive_code, drive_connect, drive_finish, get_drive_link, get_drive_note, set_drive_link, set_drive_note


@app.cell(hide_code=True)
def _(drive_code, drive_connect, drive_finish, get_drive_link, get_drive_note, mo, session, studio):
    # Google Drive sign-in in the studio itself, as molab's app view has no Files panel (namma.drive_login). Not tied
    # to the refresh timer, so the code box keeps its text and focus while the parts above refresh.
    _connected = session.drive_connected()
    _body = "" if _connected else studio.drive_login(
        drive_connect.text, get_drive_link(), drive_code.text, drive_finish.text, get_drive_note())
    _out = mo.Html(studio.section(1, "Drive connected" if _connected else "Connect your videos",
                                  "done" if _connected else "active", _body))
    _out
    return


@app.cell(hide_code=True)
def _(REPO, get_setup, install, machine, session, set_setup):
    _setup = machine["setup"]
    # Installing starts by itself once Drive is connected (its saved builds make it fast); after a failure
    # it waits for the button.
    if _setup["state"] in ("missing", "failed") and (install.value or (_setup["state"] == "missing" and machine["drive"])):
        session.start_setup(REPO)
        _setup = {**_setup, "state": "running", "done": []}
    _status = {**_setup, "drive": machine["drive"]}
    if get_setup() != _status:
        set_setup(_status)
    return


@app.cell(hide_code=True)
def _(Path, get_setup, install, mo, studio):
    _setup = get_setup()
    _body = ""
    if _setup:
        _body = studio.engine(_setup, _setup["drive"], install.text)
        if _setup["state"] == "failed" and _setup.get("archive"):
            _log = Path(_setup["archive"])
            _body += mo.download(data=_log.read_bytes(), filename=_log.name, label="Download the setup log").text
    mo.Html(studio.continued(_body)) if _body else None
    return


@app.cell(hide_code=True)
def _(drive_connect, drive_login, mo, session, set_drive_link, set_drive_note):
    mo.stop(not drive_connect.value)
    session.ensure_gdrive_fork()  # brings pydata-google-auth and google-auth-oauthlib with it
    try:
        set_drive_link(drive_login.start())
        set_drive_note(None)
    except Exception as _error:
        set_drive_note(f"The Google sign-in could not start: {type(_error).__name__}: {_error}")
    return


@app.cell(hide_code=True)
def _(drive_code, drive_finish, drive_login, mo, set_drive_link, set_drive_note):
    mo.stop(not drive_finish.value)
    _problem = drive_login.finish(drive_code.value)
    set_drive_note(_problem)
    if not _problem:
        set_drive_link(None)
    return


@app.cell(hide_code=True)
def _(mo):
    folder = mo.ui.text(placeholder="Folder in My Drive, e.g. NammaSpace/gyan-mandir", full_width=True)
    find = mo.ui.run_button(label="Find videos")
    return find, folder


@app.cell(hide_code=True)
def _(backup, find, folder, session):
    # Listed on "Find videos"; editing the folder clears the list until the next click.
    videos, problem = [], None
    _path = folder.value.strip()
    if find.value and not _path:
        problem = "Enter the name of the folder that holds your videos."
    elif find.value and not _path.startswith("/") and not session.drive_connected():
        problem = "Connect Google Drive in step 01, then try again."
    elif find.value:
        try:
            videos = backup.list_videos(folder.value.strip())
            problem = None if videos else f"No videos (mp4, mov, m4v, mkv, webm) in {folder.value.strip()}."
        except Exception as _error:
            problem = f"Could not open {folder.value.strip()}: {_error}"
    return problem, videos


@app.cell(hide_code=True)
def _(Path, folder, mo, videos):
    picks = mo.ui.array([mo.ui.checkbox(value=True) for _ in videos])
    _name = Path(folder.value.strip().rstrip("/")).name.replace("_", " ").replace("-", " ").strip()
    title = mo.ui.text(value=_name.title(), placeholder="Name of the space, e.g. Gyan Mandir, ground floor",
                       full_width=True)
    return picks, title


@app.cell(hide_code=True)
def _(find, folder, mo, picks, problem, studio, title, videos):
    _ready = not studio.selection_problem(videos, picks.value)
    mo.Html(studio.section(2, "Choose footage", "done" if _ready else "active",
                           studio.footage(folder.text, find.text, videos, [p.text for p in picks], title.text, problem)))
    return


@app.cell(hide_code=True)
def _(mo):
    build = mo.ui.run_button(label="Build the space")
    ppisp = mo.ui.checkbox(label="PPISP camera model (experimental): per-frame exposure, vignetting and response")
    overrides = mo.ui.text_area(placeholder='{"train": {"steps": 40000}}', full_width=True, rows=3)
    cf_token = mo.ui.text(kind="password", placeholder="Cloudflare API token", full_width=True)
    cf_remember = mo.ui.checkbox(value=True, label="Remember it on my Google Drive, so later sessions go online by themselves")
    get_launch, set_launch = mo.state(None)
    return build, cf_remember, cf_token, get_launch, overrides, ppisp, set_launch


@app.cell(hide_code=True)
def _(build, cf_remember, cf_token, get_web, mo, overrides, picks, ppisp, studio, videos):
    _blocked = studio.selection_problem(videos, picks.value)
    _body = studio.build_head("" if _blocked else build.text, ppisp.text, overrides.text, cf_token.text,
                              cf_remember.text, get_web())
    mo.Html(studio.section(3, "Build", "todo" if _blocked else "active", _body, note=_blocked))
    return


@app.cell(hide_code=True)
def _(BACKUPS, cf_remember, cf_token, mo, publish, session, studio):
    # A pasted token is checked straight away (read-only calls), then kept on Drive when asked.
    _typed = cf_token.value.strip()
    mo.stop(not _typed)
    try:
        _account = publish.check_token(_typed)
        _text = f"The token works (Cloudflare account {_account}). "
        if cf_remember.value and session.drive_connected():
            publish.remember_token(_typed, BACKUPS)
            _text += "Saved on your Google Drive: every build goes online by itself, now and in later sessions."
        else:
            _text += "Kept for this session" + (": connect Google Drive to remember it." if cf_remember.value else ".")
        _out = studio.notice(studio.esc(_text))
    except Exception as _error:
        _out = studio.notice(studio.esc(f"This token cannot be used: {_error}"), bad=True)
    mo.Html(studio.continued(_out))
    return


@app.cell(hide_code=True)
def _(BACKUPS, JOBS, REPO, os, session, subprocess, sys):
    def start_driver(extra, token):
        """namma.driver in a session of its own, so it outlives this notebook's kernel. Without Drive, backups go
        next to the jobs."""
        JOBS.mkdir(parents=True, exist_ok=True)
        drive = session.drive_connected()
        if drive:
            session.ensure_gdrive_fork()
        args = [sys.executable, "-m", "namma.driver", *extra, "--jobs-root", str(JOBS), "--remote-root", BACKUPS,
                "--venv-python", str(REPO / ".venv" / "bin" / "python")]
        args += [] if drive else ["--fs", f"local:{JOBS / '_backups'}"]
        with open(JOBS / "driver.log", "ab") as log:
            subprocess.Popen(args, cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO),
                                                  **({"CLOUDFLARE_API_TOKEN": token} if token else {})},
                             stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    return (start_driver,)


@app.cell(hide_code=True)
def _(BACKUPS, REPO, build, cf_token, json, mo, overrides, picks, ppisp, publish, session, set_launch, start_driver,
      studio, title, videos):
    mo.stop(not build.value)
    _chosen = [v["path"] for v, _ticked in zip(videos, picks.value) if _ticked]
    _local = bool(_chosen) and _chosen[0].startswith("/")
    _problems = []
    if _blocked := studio.selection_problem(videos, picks.value):
        _problems.append(_blocked)
    if session.setup_state(REPO)["state"] not in ("ready", "running"):
        _problems.append("Install the engine (step 01) first.")
    if not _local and not session.drive_connected():
        _problems.append("Connect Google Drive (step 01).")
    if session.running("namma.driver"):
        _problems.append("A build is already running above. Press Stop the build first to build something else.")
    try:
        _settings = json.loads(overrides.value) if overrides.value.strip() else {}
    except ValueError as _error:
        _settings = {}
        _problems.append(f"Advanced settings are not valid JSON: {_error}")
    if ppisp.value:
        _settings.setdefault("train", {})["ppisp"] = True
    if _problems:
        set_launch({"ok": False, "text": " ".join(_problems)})
    else:
        _token = publish.usable_token(cf_token.value, BACKUPS)
        _args = ["--videos", *_chosen] + (["--title", title.value.strip()] if title.value.strip() else [])
        _args += ["--local"] if _local else []
        _args += ["--settings", json.dumps(_settings)] if _settings else []
        start_driver(_args, _token)
        set_launch({"ok": True, "text": f"Started with {len(_chosen)} video{'s' if len(_chosen) > 1 else ''}. "
                                        + ("It goes online by itself when it is built. " if _token else "")
                                        + "Follow progress at the top. Keep this tab open while it builds."})
    return


@app.cell(hide_code=True)
def _(get_launch, mo, studio, view):
    _launch = get_launch()
    _out = None
    if _launch and not _launch.get("elsewhere") and (not _launch["ok"] or not view or view["state"] == "running"):
        _out = mo.Html(studio.continued(studio.notice(studio.esc(_launch["text"]), bad=not _launch["ok"])))
    _out
    return


@app.cell(hide_code=True)
def _(BACKUPS, JOBS, cf_token, get_launch, machine, publish, resume, set_launch, start_driver):
    # A build that molab stopped part-way carries on by itself once Google Drive is connected (namma.resume); one
    # that is alive in another session (its heartbeat is fresh) is left alone, and taken over only if it goes quiet.
    if machine["drive"] and machine["setup"]["state"] in ("ready", "running"):
        _record = resume.due(JOBS, BACKUPS)
        if _record:
            start_driver(["--resume", "--automatic"], publish.usable_token(cf_token.value, BACKUPS))
            set_launch({"ok": True, "text": f"Carrying on with {_record.get('title') or 'the last build'}, which molab "
                                            "stopped part-way: finished stages come back from Google Drive. To build "
                                            "something else instead, press Stop the build."})
        elif resume.elsewhere:
            _text = (f"{resume.elsewhere.get('title') or 'A space'} is being built in another molab session right now. "
                     f"This one leaves it alone, and carries on with it by itself only if that session goes quiet for "
                     f"{int(resume.STALE // 60)} minutes.")
            if (get_launch() or {}).get("text") != _text:
                set_launch({"ok": True, "text": _text, "elsewhere": True})
        elif (get_launch() or {}).get("elsewhere"):
            set_launch(None)
    return


@app.cell(hide_code=True)
def _(mo):
    stop = mo.ui.run_button(label="Stop the build")
    carry_on = mo.ui.run_button(label="Carry on")
    build_anyway = mo.ui.run_button(label="Build anyway")
    keep = mo.ui.run_button(label="Keep this result")
    return build_anyway, carry_on, keep, stop


@app.cell(hide_code=True)
def _(BACKUPS, JOBS, Path, build_anyway, carry_on, cf_token, keep, mo, publish, resume, session, set_launch,
      start_driver, stop, studio):
    # Only these clicks run this cell, not the refresh timer.
    mo.stop(not (stop.value or carry_on.value or keep.value or build_anyway.value))
    if stop.value:
        resume.stop(JOBS, BACKUPS, "drive" if session.drive_connected() else f"local:{JOBS / '_backups'}")
        set_launch({"ok": True, "text": "Stopped. Finished stages are kept: Carry on continues from them."})
    elif session.running("namma.driver"):
        set_launch({"ok": False, "text": "The build is already running above."})
    elif build_anyway.value:
        if (studio.build_view(JOBS) or {}).get("smoke_failure"):
            start_driver(["--resume", "--skip-smoke"], publish.usable_token(cf_token.value, BACKUPS))
            set_launch({"ok": True, "text": "Starting the full build without repeating the short check."})
        else:
            set_launch({"ok": False, "text": "This build is no longer waiting on a failed check."})
    else:
        _view = studio.build_view(JOBS)
        if keep.value and _view and _view["low_score"]:
            (Path(_view["job"]) / "train" / "keep-low-score").touch()
        start_driver(["--resume"], publish.usable_token(cf_token.value, BACKUPS))
        set_launch({"ok": True, "text": "Keeping this result: the collision surface, the website and going online "
                                        "run next." if keep.value else "Carrying on from where it stopped."})
    return


@app.cell(hide_code=True)
def _(mo):
    put_online = mo.ui.run_button(label="Put it online")
    return (put_online,)


@app.cell(hide_code=True)
def _(BACKUPS, JOBS, Path, REPO, cf_token, mo, os, publish, put_online, session, studio, subprocess, sys):
    # Without a token at build time, or after a failed try: publish the finished space now (namma.publish).
    # Deliberately not tied to the refresh timer: only a click runs this.
    mo.stop(not put_online.value)
    _view = studio.build_view(JOBS)
    _token = publish.usable_token(cf_token.value, BACKUPS)
    if _view and _view["state"] == "finished" and _token and _view["online"].get("state") != "publishing":
        _fs = "drive" if session.drive_connected() else f"local:{JOBS / '_backups'}"
        with open(Path(_view["job"]) / "logs" / "publish-run.log", "ab") as _log:
            subprocess.Popen([sys.executable, "-m", "namma.publish", "--job", _view["job"], "--remote",
                              f"{BACKUPS}/{_view['job_id']}", "--fs", _fs], cwd=REPO,
                             env={**os.environ, "PYTHONPATH": str(REPO), "CLOUDFLARE_API_TOKEN": _token},
                             stdin=subprocess.DEVNULL, stdout=_log, stderr=subprocess.STDOUT, start_new_session=True)
    return


@app.cell(hide_code=True)
def _(BACKUPS, JOBS, Path, code, machine, mo, refresh, view):
    refresh
    def _tail(path, lines=40):
        try:
            return "\n".join(Path(path).read_text(errors="replace").splitlines()[-lines:])
        except OSError:
            return "(nothing yet)"
    _logs = {"Build": _tail(JOBS / "driver.log"), "Engine install": "\n".join(machine["setup"].get("tail", [])) or "(nothing yet)"}
    if view and view["job"]:
        _logs["Pipeline"] = _tail(Path(view["job"]) / "logs" / "pipeline.log")
        if (Path(view["job"]) / "logs" / "publish.log").exists():
            _logs["Publishing"] = _tail(Path(view["job"]) / "logs" / "publish.log")
    mo.vstack([
        mo.accordion({f"Logs for helpers: {name}": mo.plain_text(text) for name, text in _logs.items()}),
        mo.Html(f'<footer class="ns ns-foot">Backups: Google Drive, folder <b>{BACKUPS}</b>, one folder per space. '
                f'Studio code {code} · github.com/TheCodeNotTakenT-T/namma-space · MIT</footer>'),
    ])
    return


@app.cell(hide_code=True)
def _(code, code_note, code_upload, mo, studio):
    # Newer code without the Files panel (molab's app view has none): the first screen's upload, kept apart from the
    # refresh timer so a file being chosen is not redrawn away.
    mo.Html(studio.continued(f'<p class="ns-hint">Studio code {code}. Newer code comes as one file, namma-space.bundle: '
                             f'upload it here and it is kept with this notebook.</p>{code_upload.text}'
                             + (studio.notice(studio.esc(code_note)) if code_note else "")))
    return


if __name__ == "__main__":
    app.run()
