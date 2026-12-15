"""What the studio notebook shows and how it looks: plain HTML strings, no marimo import.

The look is the viewer's own (viewer/aholo/wayfinding/wayfinding.css): building signage, solid ink plates,
one signal colour, condensed sign lettering. A build is drawn as a route with one station per stage.
`build_view` turns a jobs folder (driver_status.json, the job's status.json, stage receipts and publish.json)
into what the route and the result show.
"""
import html
import json
import time
import urllib.parse
from pathlib import Path

from namma import driver, publish, session
from namma.config import Config
from namma.pipeline import SECTIONS
from namma.workspace import STAGES, read_json

# (station, label, the job stages it covers)
STATIONS = (("footage", "Footage", ()), ("check", "Check", ()), ("frames", "Frames", ("frames",)),
            ("sfm", "Cameras", ("sfm",)), ("priors", "Depth", ("priors",)), ("train", "Splats", ("train",)),
            ("mesh", "Collision", ("mesh",)), ("places", "Places", ("places",)), ("site", "Website", ("export", "site")))

ARROW = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 18 18 6M9 6h9v9" fill="none" stroke="currentColor" '
         'stroke-width="2.8" stroke-linecap="square"/></svg>')

THEME = """
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;500;600&family=Barlow+Condensed:wght@500;600;700&display=swap" rel="stylesheet">
<style>
:root, :root.dark, :root.light {
  --ns-page: #0b0c0e; --ns-ink: #111316; --ns-raised: #1c1f24; --ns-line: #30343b;
  --ns-paper: #f4f2ec; --ns-soft: #b3b8c2; --ns-faint: #959aa6; --ns-signal: #ffd400; --ns-signal-ink: #15140d; --ns-alert: #ff6b5e;
  /* marimo's own controls in the same colours */
  --background: var(--ns-page); --foreground: var(--ns-paper); --card: var(--ns-ink); --card-foreground: var(--ns-paper);
  --popover: var(--ns-raised); --popover-foreground: var(--ns-paper); --muted: var(--ns-raised); --muted-foreground: var(--ns-soft);
  --border: var(--ns-line); --input: #4a5059; --primary: var(--ns-signal); --primary-foreground: var(--ns-signal-ink);
  --secondary: var(--ns-raised); --secondary-foreground: var(--ns-paper); --accent: #262a30; --accent-foreground: var(--ns-paper);
  --ring: var(--ns-signal); --radius: 5px;
  --marimo-text-font: 'Barlow', 'Segoe UI', system-ui, sans-serif; --marimo-heading-font: 'Barlow Condensed', 'Barlow', sans-serif;
  color-scheme: dark;
}
html, body { background: var(--ns-page); }
.ns { font-family: 'Barlow', 'Segoe UI', system-ui, sans-serif; color: var(--ns-paper); font-size: 15px; line-height: 1.5;
  -webkit-font-smoothing: antialiased; font-variant-numeric: tabular-nums; }
.ns b { font-weight: 600; }
.ns a { color: var(--ns-signal); }
.ns-sign { font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif; text-transform: uppercase; letter-spacing: .06em; }

/* masthead */
.ns-mast { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
  padding: 0 0 14px; border-bottom: 2px solid var(--ns-paper); }
.ns-brand { display: flex; align-items: center; gap: 16px; }
.ns-mark { width: 38px; height: 38px; border-radius: 6px; background: var(--ns-signal); color: var(--ns-signal-ink);
  display: grid; place-items: center; }
.ns-mark svg { width: 30px; height: 30px; }
.ns-word { font: 700 26px/1.1 'Barlow Condensed', sans-serif; text-transform: uppercase; letter-spacing: .03em; margin: 0; }
.ns-word span { color: var(--ns-signal); }
.ns-focus { padding: 8px 0 22px; border-bottom: 1px solid var(--ns-line); overflow-wrap: anywhere; }
.ns-focus h2 { font: 600 36px/1.12 'Barlow Condensed', sans-serif; margin: 5px 0 12px; }
.ns-focus .ns-sign { color: var(--ns-signal); font-weight: 600; }
.ns-focus .ns-lede { max-width: none; }
.ns-focus .ns-stats { margin-top: 12px; }
.ns-focus .ns-advanced summary, .ns-advanced[open] summary { color: var(--ns-paper); }
.ns-focus .ns-key { margin-top: 10px; }
.ns-board { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.ns-chip { display: inline-flex; align-items: center; gap: 8px; padding: 6px 11px; border-radius: 5px; background: var(--ns-ink);
  border: 1px solid var(--ns-line); font: 600 13px 'Barlow Condensed', sans-serif; letter-spacing: .06em; text-transform: uppercase; }
.ns-chip i { width: 8px; height: 8px; border-radius: 50%; border: 2px solid var(--ns-faint); }
.ns-chip.ok i { background: var(--ns-signal); border-color: var(--ns-signal); }
.ns-chip.busy i { border-color: var(--ns-signal); animation: ns-pulse 1.4s ease-in-out infinite; }
.ns-chip.bad i { background: var(--ns-alert); border-color: var(--ns-alert); }
.ns-chip small { color: var(--ns-soft); font: 500 13px 'Barlow', sans-serif; letter-spacing: 0; text-transform: none; }

/* sections: a numbered sign tile, a title, then the plate */
.ns-step { display: grid; grid-template-columns: 42px minmax(0, 1fr); gap: 0 16px; padding: 6px 0 0; }
.ns-num { width: 42px; height: 42px; border-radius: 6px; display: grid; place-items: center; background: var(--ns-raised);
  border: 1px solid var(--ns-line); font: 700 22px 'Barlow Condensed', sans-serif; color: var(--ns-soft); }
.ns-step.active .ns-num { background: var(--ns-signal); color: var(--ns-signal-ink); border-color: transparent; }
.ns-step.done .ns-num { color: var(--ns-signal); border-color: var(--ns-signal); }
.ns-title { font: 600 24px/42px 'Barlow Condensed', sans-serif; text-transform: uppercase; letter-spacing: .05em; margin: 0; }
.ns-title small { color: var(--ns-faint); font: 500 15px 'Barlow', sans-serif; letter-spacing: 0; text-transform: none; margin-left: 10px; }
.ns-body { grid-column: 2; min-width: 0; overflow-wrap: anywhere; }
.ns-step.ns-more { padding-top: 0; }
.ns-lede { color: var(--ns-soft); max-width: 66ch; margin: 0 0 14px; }
.ns-plate { background: var(--ns-ink); border: 1px solid var(--ns-line); border-radius: 8px; padding: 14px 16px; }
.ns-row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
.ns-row > .ns-grow { flex: 1 1 260px; min-width: 0; }
.ns-hint { color: var(--ns-faint); font-size: 13px; margin: 10px 0 0; }
.ns-label { display: block; margin: 0 0 6px; color: var(--ns-soft); font: 600 13px 'Barlow Condensed', sans-serif; letter-spacing: .08em;
  text-transform: uppercase; }

/* engine install: one segment per setup step */
.ns-segments { display: grid; gap: 4px; margin: 4px 0 10px; }
.ns-segments span { height: 6px; border-radius: 2px; background: var(--ns-raised); }
.ns-segments span.done { background: var(--ns-signal); }
.ns-segments span.now { background: linear-gradient(90deg, var(--ns-signal) 0 40%, var(--ns-raised) 40%); background-size: 200% 100%;
  animation: ns-run 1.6s linear infinite; }
.ns-engine-now { display: flex; justify-content: space-between; color: var(--ns-soft); font-size: 14px; }

/* the walk: videos in walking order, joined by the route line */
.ns-walk { list-style: none; margin: 4px 0 0; padding: 0; }
.ns-walk li { display: grid; grid-template-columns: 30px 1fr auto; gap: 14px; align-items: center; position: relative; padding: 10px 0; }
.ns-walk li + li { border-top: 1px dashed var(--ns-line); }
.ns-walk .ns-stop { width: 30px; height: 30px; border-radius: 50%; border: 2px solid var(--ns-signal); display: grid; place-items: center;
  font: 700 14px 'Barlow Condensed', sans-serif; color: var(--ns-signal); background: var(--ns-ink); position: relative; z-index: 1; }
.ns-walk li:not(:last-child)::after { content: ''; position: absolute; left: 14px; top: 40px; bottom: -10px; width: 2px; background: var(--ns-signal); }
.ns-walk .ns-file { font-weight: 600; word-break: break-all; }
.ns-walk .ns-meta { color: var(--ns-faint); font-size: 13px; }
.ns-join { color: var(--ns-soft); font-size: 13px; }

/* the build route */
.ns-route { list-style: none; margin: 6px 0 4px; padding: 0; display: grid; grid-template-columns: repeat(9, 1fr); }
.ns-route li { position: relative; padding-top: 30px; min-width: 0; }
.ns-route li::before { content: ''; position: absolute; top: 10px; left: 0; right: 0; height: 3px; background: var(--ns-line); }
.ns-route li:first-child::before { left: 50%; } .ns-route li:last-child::before { right: 50%; }
.ns-route li.done::before, .ns-route li.now::before { background: var(--ns-signal); }
.ns-route li.now::before { background: linear-gradient(90deg, var(--ns-signal) 50%, var(--ns-line) 50%); }
.ns-route .ns-dot { position: absolute; top: 2px; left: calc(50% - 10px); width: 20px; height: 20px; border-radius: 50%;
  background: var(--ns-ink); border: 3px solid var(--ns-line); box-sizing: border-box; }
.ns-route li.done .ns-dot { background: var(--ns-signal); border-color: var(--ns-signal); }
.ns-route li.now .ns-dot { border-color: var(--ns-signal); box-shadow: 0 0 0 0 rgba(255, 212, 0, .55); animation: ns-ring 1.6s ease-out infinite; }
.ns-route li.failed .ns-dot { background: var(--ns-alert); border-color: var(--ns-alert); }
.ns-route b { display: block; text-align: center; font: 600 15px 'Barlow Condensed', sans-serif; text-transform: uppercase; letter-spacing: .06em; }
.ns-route li:not(.done):not(.now):not(.failed) b { color: var(--ns-faint); }
.ns-route em, .ns-route small { display: block; text-align: center; font-style: normal; font-size: 12.5px; line-height: 1.35; padding: 0 4px; }
.ns-route em { color: var(--ns-paper); } .ns-route small { color: var(--ns-faint); }
.ns-now { display: grid; grid-template-columns: 1fr auto; gap: 6px 18px; align-items: baseline; margin-top: 18px; padding-top: 14px;
  border-top: 1px solid var(--ns-line); }
.ns-now p { margin: 0; } .ns-now .ns-clock { color: var(--ns-soft); }
.ns-bar { grid-column: 1 / -1; height: 4px; border-radius: 2px; background: var(--ns-raised); overflow: hidden; }
.ns-bar span { display: block; height: 100%; background: var(--ns-signal); }

/* notices and results */
.ns-note { display: flex; gap: 12px; padding: 12px 14px; border-radius: 6px; margin-top: 12px; background: var(--ns-raised);
  border-left: 4px solid var(--ns-signal); }
.ns-note.bad { border-left-color: var(--ns-alert); }
.ns-note p { margin: 0; } .ns-note pre { margin: 8px 0 0; white-space: pre-wrap; color: var(--ns-soft); font-size: 12px; }
.ns-joins { display: grid; grid-template-columns: auto 1fr auto; gap: 6px 12px; align-items: center; margin-top: 14px; font-size: 13px; }
.ns-joins .ns-meter { height: 6px; border-radius: 3px; background: var(--ns-raised); overflow: hidden; }
.ns-joins .ns-meter span { display: block; height: 100%; background: var(--ns-signal); }
.ns-joins .low span { background: var(--ns-alert); }
.ns-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 1px; background: var(--ns-line);
  border: 1px solid var(--ns-line); border-radius: 8px; overflow: hidden; margin-bottom: 16px; }
.ns-stats div { background: var(--ns-ink); padding: 14px 16px; }
.ns-stats b { display: block; font: 700 28px/1.1 'Barlow Condensed', sans-serif; }
.ns-stats span { color: var(--ns-soft); font-size: 13px; }
.ns-steps { counter-reset: s; list-style: none; padding: 0; margin: 14px 0 0; display: grid; gap: 10px; }
.ns-steps li { counter-increment: s; display: grid; grid-template-columns: 28px 1fr; gap: 12px; }
.ns-steps li::before { content: counter(s); width: 26px; height: 26px; border-radius: 5px; background: var(--ns-raised);
  border: 1px solid var(--ns-line); display: grid; place-items: center; font: 700 14px 'Barlow Condensed', sans-serif; color: var(--ns-signal); }
.ns-steps code, .ns-plate code { background: var(--ns-raised); padding: 1px 6px; border-radius: 4px; font-size: 13px; }
/* the live link: a sign plate in the signal colour; the editor link below it as plain, copyable text */
.ns a.ns-live { display: grid; grid-template-columns: 1fr auto; gap: 2px 18px; align-items: center; padding: 16px 20px;
  border-radius: 8px; background: var(--ns-signal); color: var(--ns-signal-ink); text-decoration: none; }
.ns-live small { font: 600 13px 'Barlow Condensed', sans-serif; letter-spacing: .08em; text-transform: uppercase; opacity: .72; }
.ns-live b { font: 700 32px/1.05 'Barlow Condensed', sans-serif; letter-spacing: .02em; word-break: break-all; }
.ns-live svg { grid-row: 1 / 3; grid-column: 2; width: 34px; height: 34px; }
.ns a.ns-live:hover { background: #ffe04d; }
.ns a.ns-make { display: inline-grid; gap: 3px; margin: 12px 0 2px; padding: 10px 16px; border-radius: 6px;
  border: 1px solid var(--ns-signal); color: var(--ns-paper); text-decoration: none; max-width: 62ch;
  font: 600 16px 'Barlow Condensed', sans-serif; letter-spacing: .06em; text-transform: uppercase; }
.ns-make b { color: var(--ns-signal); font-weight: 600; }
.ns-make small { color: var(--ns-soft); font: 400 13px/1.4 'Barlow', sans-serif; letter-spacing: 0; text-transform: none; }
.ns a.ns-make:hover { background: var(--ns-raised); }
.ns a.ns-key { display: block; padding: 10px 12px; border: 1px dashed var(--ns-line); border-radius: 5px; background: var(--ns-page);
  color: var(--ns-paper); font: 13px/1.45 ui-monospace, Consolas, monospace; word-break: break-all; text-decoration: none; user-select: all; }
.ns-foot { color: var(--ns-faint); font-size: 13px; border-top: 1px solid var(--ns-line); margin-top: 34px; padding-top: 14px; }
.ns-advanced { margin-top: 14px; }
.ns-advanced summary { cursor: pointer; color: var(--ns-soft); font: 600 14px 'Barlow Condensed', sans-serif; letter-spacing: .06em;
  text-transform: uppercase; }
.ns-advanced .ns-plate { margin-top: 10px; }
@keyframes ns-pulse { 50% { opacity: .25; } }
@keyframes ns-ring { to { box-shadow: 0 0 0 12px rgba(255, 212, 0, 0); } }
@keyframes ns-run { to { background-position: -200% 0; } }
@media (max-width: 960px) {
  .ns-route { grid-template-columns: repeat(3, 1fr); row-gap: 18px; }
}
@media (max-width: 720px) {
  .ns-step { column-gap: 10px; } .ns-body { grid-column: 1 / -1; margin-top: 8px; }
  .ns-step.ns-more .ns-body { margin-top: 0; }
  .ns-mark { flex: none; }
  .ns-chip small { overflow-wrap: anywhere; }
  .ns-title { font-size: 20px; }
  .ns-title small { display: block; margin-left: 0; }
  .ns-joins { grid-template-columns: minmax(0, 1fr) 1fr auto; }
}
</style>
"""


# marimo draws its controls (fields, buttons, checkboxes) in shadow roots and copies into them only stylesheets
# titled "marimo-custom", its own custom-CSS mechanism. Emitted once, before any control exists (the notebook's
# first cell shows STYLE), it gives them the studio's look: dark fields, signal-yellow sign buttons.
CONTROLS = """<style title="marimo-custom">
.marimo, .marimo.light, .marimo.dark, .contents.light, .contents.dark {
  --background: #0b0c0e; --foreground: #f4f2ec; --card: #111316; --card-foreground: #f4f2ec; --border: #30343b; --input: #4a5059;
  --primary: #ffd400; --primary-foreground: #15140d; --secondary: #1c1f24; --secondary-foreground: #f4f2ec; --muted: #1c1f24;
  --muted-foreground: #a5a9b2; --accent: #262a30; --accent-foreground: #f4f2ec; --popover: #1c1f24; --popover-foreground: #f4f2ec;
  --ring: #ffd400; color-scheme: dark; }
.marimo input:not([type=checkbox]):not([type=file]), .marimo textarea, .marimo select {
  background: #0b0c0e !important; color: #f4f2ec !important; border: 1px solid #3a3f47 !important; border-radius: 5px !important;
  box-shadow: none !important; font: 400 15px 'Barlow', 'Segoe UI', system-ui, sans-serif !important; }
.marimo input:not([type=checkbox]):not([type=file]) { height: 40px !important; padding: 0 12px !important; margin: 0 !important; }
.marimo input[type=password]:not([type=checkbox]):not([type=file]) { padding-left: 34px !important; }  /* marimo's lock icon */
.marimo textarea { padding: 10px 12px !important; font: 13px/1.5 ui-monospace, Consolas, monospace !important; }
.marimo input:focus, .marimo textarea:focus { border-color: #ffd400 !important; outline: none !important; }
.marimo input::placeholder, .marimo textarea::placeholder { color: #777c86 !important; }
.marimo > .contents > button, .marimo > .contents > a[download], .marimo button[data-testid=marimo-plugin-file-upload-button] {
  background: #ffd400 !important; color: #15140d !important; border: 0 !important; border-radius: 5px !important; box-shadow: none !important;
  height: 40px !important; padding: 0 20px !important; font: 600 16px 'Barlow Condensed', 'Arial Narrow', sans-serif !important;
  letter-spacing: .06em; text-transform: uppercase; white-space: nowrap; }
.marimo > .contents > button:hover, .marimo > .contents > a[download]:hover { background: #ffe04d !important; }
.marimo button[data-testid=marimo-plugin-file-upload-button] { background: transparent !important; color: #ffd400 !important;
  border: 1px solid #ffd400 !important; }
.marimo button[role=checkbox] { width: 20px !important; height: 20px !important; border-radius: 4px !important;
  border: 2px solid #ffd400 !important; background: transparent !important; color: #15140d !important; }
.marimo button[role=checkbox][data-state=checked] { background: #ffd400 !important; }
.marimo label { color: #f4f2ec !important; font: 500 15px 'Barlow', 'Segoe UI', sans-serif !important; }
</style>"""


STYLE = THEME + CONTROLS


def esc(value):
    return html.escape(str(value))


def size(n):
    return f"{n / 2**30:.1f} GB" if n >= 2**30 else f"{n / 2**20:.0f} MB"


def duration(seconds):
    seconds = int(seconds or 0)
    return f"{seconds // 3600} h {seconds % 3600 // 60:02d} min" if seconds >= 3600 else f"{max(1, seconds // 60)} min"


def masthead(gpu, drive, engine, web, refresh=""):
    """The studio's sign: name, then the machine's state as a status board (web: a Cloudflare token is at hand)."""
    engine_chip = {"ready": ("ok", "ready"), "running": ("busy", "installing"), "failed": ("bad", "failed")}.get(engine, ("", "not installed"))
    chips = [("ok" if gpu else "bad", "GPU", gpu.split(",")[0] if gpu else "none: choose a GPU runtime"),
             ("ok" if drive else "", "Drive", "connected" if drive else "not connected"),
             (engine_chip[0], "Engine", engine_chip[1]),
             ("ok" if web else "", "Web", "goes online by itself" if web else "download only")]
    board = "".join(f'<span class="ns-chip {cls}"><i></i>{label} <small>{esc(text)}</small></span>' for cls, label, text in chips)
    return (f'<header class="ns ns-mast"><div class="ns-brand"><div class="ns-mark">{ARROW}</div><div>'
            f'<h1 class="ns-word">Namma Space <span>Studio</span></h1></div></div>'
            f'<div class="ns-board">{board}{refresh}</div></header>')


def section(number, title, state, body, note=""):
    """state: todo | active | done"""
    return (f'<section class="ns ns-step {state}"><div class="ns-num">{number:02d}</div>'
            f'<h2 class="ns-title">{esc(title)}{f"<small>{esc(note)}</small>" if note else ""}</h2>'
            f'<div class="ns-body">{body}</div></section>')


def continued(body):
    """More of the section above, from another cell (live parts refresh; parts you type into must not)."""
    return f'<section class="ns ns-step ns-more"><div></div><div class="ns-body">{body}</div></section>'


def current_space(view, body):
    """Put the current job ahead of setup on return, including recovery actions."""
    label = {"finished": "Your space", "running": "Building", "stopped": "Build paused",
             "failed": "Build needs attention"}.get(view["state"], "Current build")
    title = view["title"] or "Untitled space"
    return (f'<section class="ns ns-focus"><span class="ns-sign">{label}</span>'
            f'<h2>{esc(title)}</h2>{body}</section>')


def notice(text, bad=False, detail=None):
    return (f'<div class="ns-note{" bad" if bad else ""}"><div><p>{text}</p>'
            + (f"<pre>{esc(detail)}</pre>" if detail else "") + "</div></div>")


def drive_login(connect, link, code, finish, message=None):
    """Signing in to Google Drive from the studio itself (namma.drive_login): molab's app view has no Files panel.
    connect, code, finish: the controls' HTML; link: the sign-in address once Connect was pressed."""
    if link:
        body = (f'<ol class="ns-steps" style="margin:0"><li><div><a class="ns-make" href="{esc(link)}" target="_blank" '
                f'rel="noopener"><b>Sign in with Google</b><small>opens a new tab: choose your account and allow access to '
                f'Google Drive. Google calls it <i>PyData Google Auth</i>, the same sign-in molab uses for Drive.</small></a>'
                f'</div></li><li><div>Google then shows a code: copy it, paste it here and press <i>Connect</i>.</div>'
                f'<div class="ns-row" style="margin-top:10px"><div class="ns-grow">{code}</div>{finish}</div></li></ol>')
    else:
        body = (f'<div class="ns-row">{connect}<span>Setup starts automatically. Drive saves each finished step.</span></div>'
                '<p class="ns-hint">If molab stops, reopen this notebook and reconnect Drive to resume.</p>')
    return (f'<div class="ns-plate">{body}'
            + (notice(esc(message), bad=True) if message else "") + '</div>')


def engine(setup, drive, button=""):
    """Setup refreshes independently of the sign-in form so typing keeps focus."""
    steps, done, state = setup["steps"], set(setup["done"]), setup["state"]
    current = next((s for s in steps if s not in done), None)
    segments = "".join(f'<span class="{"done" if s in done else "now" if state == "running" and s == current else ""}"></span>' for s in steps)
    bar = f'<div class="ns-segments" style="grid-template-columns: repeat({len(steps)}, 1fr)">{segments}</div>'
    if state == "ready":
        return ""
    if state == "running":
        return (f'<p class="ns-lede">Installing the GPU engine. About 10 minutes when the compiled builds come from Drive, '
                f'30 or more the first time. Choose your videos meanwhile.</p><div class="ns-plate">{bar}'
                f'<div class="ns-engine-now"><span>{len(done)} of {len(steps)} done</span>'
                f'<span>now: <b>{esc(current or "checks")}</b></span></div></div>')
    if state == "failed":
        return (f'<p class="ns-lede">The engine did not install. Retry once; if it fails again, download the setup '
                f'log below and send it to the team.</p><div class="ns-plate"><div class="ns-row">{button}</div>{bar}</div>')
    return "" if drive else (
        '<details class="ns-advanced" style="margin:0"><summary>Use files on this machine without Drive</summary>'
        '<div class="ns-plate"><p class="ns-lede">Install here, then enter an absolute folder path below. '
        'Backups on this machine are lost if molab resets.</p>'
        f'<div class="ns-row">{button}</div></div></details>')


def oversized(video):
    return int(video.get("bytes") or 0) > driver.MAX_VIDEO_BYTES


def selection_problem(videos, picks):
    chosen = [v for v, tick in zip(videos, picks) if tick]
    if not chosen:
        return "Choose at least one video in step 02."
    if any(map(oversized, chosen)):
        return "Replace or untick the oversized videos in step 02."
    return ""


def walk(videos, checks):
    """Videos as stops on the walk, in the order they are joined (file name order)."""
    if not videos:
        return ""
    items = []
    for k, (video, check) in enumerate(zip(videos, checks), 1):
        join = ('<div class="ns-join">starts the walk</div>' if k == 1 else
                f'<div class="ns-join">must begin where {esc(videos[k - 2]["name"])} ended</div>')
        warning = ""
        if oversized(video):
            warning = notice(f'Over the {driver.MAX_VIDEO_BYTES / 1e9:g} GB limit per video. '
                             'Export at a lower bitrate or split in walking order, then find videos again. '
                             'Untick only if the walk still connects.', bad=True)
        items.append(f'<li><span class="ns-stop">{k}</span><div><div class="ns-file">{esc(video["name"])}</div>'
                     f'<div class="ns-meta">{size(video["bytes"])}</div>{warning}{join}</div><div>{check}</div></li>')
    return f'<ol class="ns-walk">{"".join(items)}</ol>'


def footage(folder, find, videos, checks, title, problem):
    """Pick the videos: a Drive folder, then its videos as stops on the walk."""
    lede = 'Use one folder per space. For multiple clips, name them in walking order (01, 02…). Each should start where the previous one ended.'
    body = (f'<div class="ns-plate"><span class="ns-label">Folder path in My Drive</span>'
            f'<div class="ns-row"><div class="ns-grow">{folder}</div>{find}</div>')
    if problem:
        body += notice(esc(problem), bad=True)
    if videos:
        body += walk(videos, checks)
        body += f'<span class="ns-label" style="margin-top:18px">Name of the space</span><div class="ns-row"><div class="ns-grow">{title}</div></div>'
        body += '<p class="ns-hint">Untick a video to leave it out. The name appears in the viewer and the browser tab.</p>'
    return f'{body}<p class="ns-hint">{lede}</p></div>'


# Cloudflare's token page fills in a token's name and permissions from the link (its "template URLs").
TOKEN_URL = ("https://dash.cloudflare.com/profile/api-tokens?permissionGroupKeys=" + urllib.parse.quote(json.dumps(
    [{"key": "page", "type": "edit"}, {"key": "workers_kv_storage", "type": "edit"}, {"key": "account_settings", "type": "read"}],
    separators=(",", ":"))) + "&accountId=*&zoneId=all&name=Namma%20Space")

TOKEN_HELP = f"""<a class="ns-make" href="{TOKEN_URL}" target="_blank" rel="noopener"><b>Make my token</b><small>opens Cloudflare with
everything filled in: sign in (a free account is enough), press <i>Continue to summary</i>, <i>Create Token</i>, then copy it
into the box above</small></a>
<details class="ns-advanced"><summary>If the page opens empty</summary><div class="ns-plate">
<ol class="ns-steps" style="margin:0">
<li><div>On <a href="https://dash.cloudflare.com/profile/api-tokens" target="_blank" rel="noopener">API Tokens</a>: <i>Create Token</i>,
then <i>Custom token</i>: <i>Get started</i>, and name it <code>Namma Space</code>.</div></li>
<li><div>Under <i>Permissions</i> add three rows, all <i>Account</i>: <i>Cloudflare Pages</i> · <i>Edit</i>,
<i>Workers KV Storage</i> · <i>Edit</i>, <i>Account Settings</i> · <i>Read</i>.</div></li>
<li><div><i>Continue to summary</i>, <i>Create Token</i>, then copy the token into the box above.</div></li>
</ol></div></details>"""


def build_head(button, ppisp, overrides, token, remember, web=False):
    train = Config().train
    split = ""
    if train.strategy == "mcmc" and train.part_frames > 0:
        extent = (f" With a measured scale the camera positions must also span at least {train.part_min_extent:g} m."
                  if train.part_min_extent > 0 else "")
        split = (f'<p class="ns-hint">New builds use one model by default. Above {train.part_frames:,} registered '
                 f'frames the space may train in parts.{extent}</p>')
    action = "Publish automatically · change Cloudflare token" if web else "Get a public link · connect Cloudflare"
    online = (f'<details class="ns-advanced" style="margin:0 0 14px"><summary>{action}</summary>'
              '<div class="ns-plate"><p class="ns-lede">Use a free Cloudflare account. With a valid token, '
              'every new build goes online automatically and gets a private editor link.</p>'
              f'<div class="ns-row"><div class="ns-grow">{token}</div></div>'
              f'<div style="margin-top:10px">{remember}</div>{TOKEN_HELP}</div></details>')
    if not button:
        return online
    output = "This space will go online automatically." if web else "Download the website when it’s ready."
    return (f'{online}<div class="ns-row">{button}<span>{output} Keep this tab open.</span></div>'
            f'<details class="ns-advanced"><summary>Advanced settings</summary><div class="ns-plate">{split}{ppisp}'
            f'<p class="ns-hint">Settings overrides (JSON), for experiments only:</p>{overrides}</div></details>')


def _splat_count(count):
    return f"{count / 1e6:.2f} M" if count >= 100000 else f"{count:,}"


def _station_note(key, metrics):
    if key == "frames":
        return f"{metrics.get('selected', 0):,} frames"
    if key == "sfm":
        learned = " · learned" if str(metrics.get("features", "")).startswith("aliked") else ""
        return f"{metrics.get('registered', 0):,} of {metrics.get('total', 0):,} placed{learned}"
    if key == "priors":
        return "metric depth" if metrics.get("metric_scale") else "no depth scale"
    if key == "train":
        parts = [f"{len(metrics['parts'])} parts"] if metrics.get("parts") else []
        if metrics.get("gaussians") is not None:
            parts.append(_splat_count(metrics["gaussians"]))
        if metrics.get("psnr") is not None:
            parts.append(f"{metrics['psnr']:.1f} dB")
        return " · ".join(parts)
    if key == "mesh":
        return f"{metrics.get('triangles', 0):,} triangles"
    if key == "places":
        return f"{metrics.get('places', 0)} found"
    if key == "site":
        walking = metrics.get("walking")
        if walking:
            return f"{walking['walkableSquareMetres']:,} m² walkable"
        return "free flight" if "walking" in metrics else ""
    return ""


def _receipts(job, finished=False):
    """The job's stage receipts, leaving out any made with other settings. A build brings earlier results back from
    Drive before its pipeline compares settings, and a stage about to run again must not show as done (7 Dec: the
    church redo showed last night's result as "Finished", link and all, until its depth stage started again)."""
    receipts = {s: read_json(job / "stages" / f"{s}.json") for s in STAGES}
    # A completed driver describes the saved website. New defaults can change the hashes of
    # its old job.json. Only a new build (which resets driver_status before restore) needs
    # to decide which of those stages are still reusable.
    if finished:
        return receipts
    try:
        cfg = Config.from_dict(read_json(job / "job.json", {})["config"], stored=True)
    except Exception:  # no job.json yet: nothing to compare with
        return receipts
    for stage, receipt in receipts.items():  # the website's receipt adds the viewer build after a "-"
        if receipt and str(receipt.get("settings", "")).split("-", 1)[0] != cfg.stage_hash(*SECTIONS[stage]):
            receipts[stage] = None
    return receipts


def _smoke_failure(driver, sample):
    """Only the current driver's failure counts. Old smoke jobs survive later full builds."""
    if driver.get("state") != "failed" or driver.get("stopped_by_user"):
        return None
    error = driver.get("error") or ""
    if not (error.startswith(("RuntimeError: Smoke test failed,", "Smoke test failed,"))
            or ((driver.get("step") or "").startswith("smoke test:") and sample.get("state") == "failed")):
        return None
    cause = (error + " " + (sample.get("error") or "")).lower()
    if "empty mesh" in cause:
        return "The check couldn’t find any 3D surfaces. A dark opening or a plain wall can cause this."
    if "out of memory" in cause:
        return "The check ran out of memory. The full build may need even more."
    if "no space left" in cause:
        return "The check ran out of storage. Free some space before trying again."
    return {
        "frames": "The check couldn’t extract enough pictures from the video.",
        "sfm": "The check couldn’t work out how the camera moved.",
        "priors": "The check couldn’t estimate how far away the surfaces were.",
        "train": "The check couldn’t finish building a small 3D model.",
        "mesh": "The check couldn’t build the surfaces needed to walk through the space.",
        "places": "The check stopped while finding places to label.",
        "export": "The check couldn’t save the sample model.",
        "site": "The check couldn’t finish making the sample website.",
    }.get(sample.get("stage"), "The short test build stopped before it could finish.")


def build_view(jobs_root):
    """Everything the Build and Result sections show, read from the jobs folder (cheap: a few small files)."""
    root = Path(jobs_root)
    driver = read_json(root / "driver_status.json", {})
    if not driver:
        return None
    job = Path(driver["job"]) if driver.get("job") else None
    smoke = Path(driver["smoke_job"]) if driver.get("smoke_job") else None
    status = read_json(job / "status.json", {}) if job else {}
    receipts = _receipts(job, finished=driver.get("state") == "finished") if job else {}
    sample = read_json(smoke / "status.json", {}) if smoke else {}
    smoke_failure = _smoke_failure(driver, sample)
    skipped = sample.get("state") == "failed" and driver.get("step") == "building the space"
    alive = session.running("namma.driver")
    state = driver.get("state")
    if state == "running" and not alive:
        state = "stopped"
    stations, active = [], None
    for key, label, stages in STATIONS:
        if key == "footage":
            done = bool(job)
            note = f"{len(driver.get('videos', []))} video{'s' if len(driver.get('videos', [])) != 1 else ''}"
            now = not done
        elif key == "check":
            done = not smoke_failure and (skipped or sample.get("state") == "finished" or bool(receipts.get("frames")))
            note = "skipped" if skipped else "passed" if done else ""
            now = bool(job or smoke_failure) and not done
        else:
            done = all(receipts.get(s) for s in stages)
            metrics = (receipts.get(stages[-1]) or {}).get("metrics", {}) if done else {}
            note = _station_note(key, metrics) if done else ""
            now = not done and status.get("stage") in stages
        seconds = sum((receipts.get(s) or {}).get("seconds", 0) for s in stages)
        if now and active is None and state in ("running", "failed", "stopped"):
            active = key
        stations.append({"key": key, "label": label, "done": done, "note": note,
                         "time": duration(seconds) if done and seconds else ""})
    finished = bool(receipts.get("site")) and not smoke_failure
    warnings = [w for r in receipts.values() if r for w in r.get("metrics", {}).get("warnings", [])]
    if state == "running" and active in ("footage", "check"):
        message, progress = driver.get("step", ""), None
    else:
        message, progress = status.get("message", ""), status.get("progress")
    previews = sorted((job / "train" / "previews").glob("*.jpg")) if job else []
    # The score check stopped the build (namma.trainer): a person may keep the result.
    low_score = (read_json(job / "train" / "low-score.json")
                 if not smoke_failure and job and state == "failed" and status.get("stage") == "train"
                 and not (job / "train" / "keep-low-score").exists() else None)
    return {"state": "finished" if finished else state, "title": driver.get("title"), "job": str(job) if job else None,
            "low_score": low_score, "smoke_failure": smoke_failure, "stopped_by_user": bool(driver.get("stopped_by_user")),
            "job_id": driver.get("job_id"), "stations": stations, "active": active, "message": message, "progress": progress,
            "elapsed": time.time() - driver.get("started", time.time()), "error": driver.get("error") or status.get("error"),
            "warnings": warnings, "joins": ((receipts.get("sfm") or {}).get("metrics") or {}).get("videos", []),
            "preview": str(previews[-1]) if previews else None, "receipts": receipts,
            "online": publish.status(job) if job else {}}


def route(view, stop="", carry_on="", keep="", build_anyway=""):
    """Draw the build stages and the available marimo controls."""
    items = []
    for s in view["stations"]:
        cls = ""
        if s["done"]:
            cls = "done"
        elif s["key"] == view["active"]:
            cls = "failed" if view["state"] in ("failed", "stopped") else "now"
        items.append(f'<li class="{cls}"><span class="ns-dot"></span><b>{esc(s["label"])}</b>'
                     f'<em>{esc(s["note"])}</em><small>{esc(s["time"])}</small></li>')
    progress = view["progress"]
    bar = f'<div class="ns-bar"><span style="width:{progress * 100:.1f}%"></span></div>' if isinstance(progress, (int, float)) else ""
    stopped = ("Stopped. Finished stages are kept: <b>Carry on</b> continues from them." if view["stopped_by_user"] else
               "The build process is gone (molab restarted?). <b>Carry on</b> continues from what was saved.")
    now = {"running": esc(view["message"] or "starting"), "finished": "Build complete.",
           "failed": "Stopped by an error (see below).", "stopped": stopped}.get(view["state"], "")
    if view.get("smoke_failure"):
        now = "Only the first 20 seconds of the first video were checked. The full build hasn’t started."
    clock = f"running {duration(view['elapsed'])}" if view["state"] == "running" else ""
    body = (f'<div class="ns-plate"><ol class="ns-route">{"".join(items)}</ol>'
            f'<div class="ns-now"><p>{now}</p><span class="ns-clock">{clock}</span>{bar}</div>')
    if len(view["joins"]) > 1:
        rows = "".join(f'<span>{esc(j["name"])}</span><div class="ns-meter{" low" if j["fraction"] < 0.5 else ""}">'
                       f'<span style="width:{j["fraction"] * 100:.0f}%"></span></div><span>{j["fraction"]:.0%} placed</span>'
                       for j in view["joins"])
        body += f'<div class="ns-joins">{rows}</div>'
    body += "</div>"
    for warning in view["warnings"]:
        body += notice(esc(warning))
    actions = '<div class="ns-row" style="margin-top:14px">{}</div>'
    low = view["low_score"]
    if view.get("smoke_failure"):
        body += notice(f'<b>{esc(view["smoke_failure"])}</b><br>'
                       '<b>Carry on</b> retries the check. <b>Build anyway</b> skips it and uses all the footage. '
                       'The full build can still fail.', bad=True)
        body += actions.format(carry_on + build_anyway)
        if view["error"]:
            body += ('<details class="ns-advanced"><summary>Technical details</summary>'
                     f'<pre style="white-space:pre-wrap;overflow-wrap:anywhere">{esc(view["error"])}</pre></details>')
    elif low:
        body += notice(f"Training scored <b>{low['psnr']:.1f} dB</b> on frames it did not learn from, under the "
                       f"build's {low['min_psnr']:g} dB check, so it stopped before the collision surface. Look at the "
                       "latest training check below. If the space is usable, keep it: the training is reused and only "
                       "the collision surface, the website and going online run.", bad=True)
        body += actions.format(keep)
    elif view["state"] in ("failed", "stopped"):
        if view["error"]:
            body += notice("The build stopped. <b>Carry on</b> retries from where it stopped; if the same error "
                           "returns, send the details to the team.", bad=True, detail=view["error"])
        body += actions.format(carry_on)
    elif view["state"] == "running":
        body += actions.format(stop)
    return body


def result(view, site_bytes, actions=""):
    """A finished space, its limitations and actions, with diagnostics on demand."""
    r = {k: (v or {}).get("metrics", {}) for k, v in view["receipts"].items()}
    walking, train = r["site"].get("walking"), r["train"]
    comparisons = "".join(f" · {k.upper()} {train[k]:.3f}" for k in ("ssim", "lpips") if train.get(k) is not None)
    stats = [(f"{walking['walkableSquareMetres']:,} m²" if walking else "—", "walkable floor"),
             (_splat_count(train["gaussians"]) if train.get("gaussians") is not None else "—", "splats"),
             (f"{train['psnr']:.1f} dB" if train.get("psnr") is not None else "—", f"held-out PSNR{comparisons}"),
             (f"{r['sfm']['registered']:,}" if r["sfm"].get("registered") is not None else "—",
              "camera views" + (f" from {len(r['frames']['videos'])} video(s)" if r["frames"].get("videos") else ""))]
    tiles = "".join(f"<div><b>{esc(value)}</b><span>{esc(label)}</span></div>" for value, label in stats)
    camera_note = ""
    if walking:
        entrance = (f'Walk in from the start of the first video. Scale is estimated from {esc(walking["scaleSource"])}.')
        # A walking entrance alone says nothing about automatic camera alignment.
        views = r["site"].get("ar_views")
        if views:
            camera_note = notice(f'<b>AR map included</b> · {int(views):,} reference views. Check a tag in the room before sharing.')
        elif views == 0:
            camera_note = notice('<b>Manual AR only.</b> This build could not create a camera map.')
        else:
            camera_note = notice('<b>No AR map recorded.</b> Rebuild the website from the original job for automatic positioning.')
    elif "walking" in r["site"]:
        entrance = "Free flight only. The build found no walking entrance."
    else:
        entrance = "No walking information was saved. Check the entrance before sharing."
    warnings = view.get("warnings", [])
    details = f' · {len(warnings)} build notes' if warnings else ""
    return (f'<p class="ns-lede"><b>{size(site_bytes)} website</b> · {entrance}</p>{actions}{camera_note}'
            f'<details class="ns-advanced"><summary>Build details{details}</summary>'
            f'<div class="ns-stats">{tiles}</div>{route(view)}</details>')


EDITING = """<ol class="ns-steps">
<li><div><b>Tag places.</b> Open the editor link and press <i>Tag places</i>. Click a spot to add a place, or the corners
of an area on the floor to add a zone, name it, then press <i>Save</i>. Visitors see it within a minute; nothing to upload.</div></li>
<li><div><b>Check your live link.</b> Verify the names and positions before sharing.</div></li>
</ol>"""


def online(record, token_ready, button, download):
    """Section 04 below the numbers: the live link and the editor link, or how far putting it online has got."""
    state = record.get("state")
    if state == "online":
        host = record["url"].split("//", 1)[-1]
        late = "" if record.get("reachable") else notice(
            "Cloudflare is still switching the new address on. If it does not open yet, try again in a few minutes.")
        return (f'<a class="ns-live" href="{esc(record["url"])}" target="_blank" rel="noopener"><small>Live link · share it</small>'
                f'<b>{esc(host)}</b>{ARROW}</a>{late}<details class="ns-advanced">'
                f'<summary>Private editor link · anyone with it can change the places</summary>'
                f'<a class="ns-key" href="{esc(record["editor"])}" target="_blank" '
                f'rel="noopener">{esc(record["editor"])}</a>{EDITING}</details>'
                f'<div class="ns-row" style="margin-top:18px">{download}</div>')
    if state == "publishing":
        return (notice(f"Putting it online: {esc(record.get('step') or 'starting')}")
                + f'<div class="ns-row" style="margin-top:14px">{download}</div>')
    error = notice("It did not go online.", bad=True, detail=record.get("error")) if state == "failed" else ""
    hint = "" if token_ready else '<span>For a link, connect Cloudflare in step 03 below and return here.</span>'
    return f'{error}<div class="ns-row" style="margin-top:14px">{button if token_ready else ""}{download}{hint}</div>'
