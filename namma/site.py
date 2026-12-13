"""Website stage: the finished space as a static site that opens straight into a walk.

Chains the viewer's own tools, with Node.js from the GPU venv (nodejs-wheel):
  viewer/scripts/scene-pipeline.py        checks the exported result, compresses the splats for the browser,
  viewer/scripts/walking-setup.mjs        derives floor, scale and entrance with the viewer's navigation code,
  viewer/scripts/package-aholo-scene.mjs  writes the site: viewer, scene, walking setup, places, licences.
<job>/site/ is the site (namma.publish puts it online) and <job>/site.zip the same as one file for any other
static host. If no walking entrance can be derived, the site still opens for free flight, with a warning.
"""
import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VIEWER = REPO / "viewer"
VENV_BIN = REPO / ".venv" / "bin"  # node and npm come from nodejs-wheel in the GPU venv


def _run(ws, *cmd, stdin=None, cwd=None):
    """Run one tool with the venv's node on PATH; its output goes to logs/site.log. Returns stdout."""
    env = {**os.environ, "PATH": os.pathsep.join((str(VENV_BIN), os.environ.get("PATH", ""))),
           "NODE_OPTIONS": "--max-old-space-size=16384"}  # a large space's model is a few GB as PLY
    result = subprocess.run([str(c) for c in cmd], cwd=cwd or REPO, env=env, input=stdin, capture_output=True, text=True)
    with open(ws.logs / "site.log", "a") as log:
        log.write(f"$ {' '.join(map(str, cmd))}\n{result.stdout}{result.stderr}\n")
    if result.returncode:
        lines = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(lines[-1] if lines else f"{Path(str(cmd[1])).name} exited with {result.returncode}")
    return result.stdout


def viewer_build():
    """Identity of the viewer code a site is made with, so newer code remakes the site: the git tree of viewer/ (the
    page, and the scripts this stage runs: walking-setup.mjs, package-aholo-scene.mjs and the navigation code they
    import), else the built page's hash (it names the hashed bundles). 12 Dec: the page hash alone missed a change to
    walking-setup.mjs (the entrance's heading), and finished sites were skipped."""
    index = VIEWER / "dist" / "aholo" / "index.html"
    if not index.exists():
        return "unbuilt"
    return (viewer_source() or hashlib.sha256(index.read_bytes()).hexdigest())[:10]


def zip_site(ws):
    """site.zip: the site folder as one file to download."""
    target = ws.root / "site.zip"
    tmp = target.with_suffix(".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted((ws.root / "site").rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(ws.root / "site").as_posix())
    tmp.replace(target)
    return target


def add_places(ws, venue_text):
    """Put places (venue.json text, e.g. those saved on the live site) into this site and remake site.zip.
    The viewer's own validator checks the file first."""
    check = "import {validateVenue} from './viewer/src/venue.js'; import fs from 'node:fs'; " \
            "const v = validateVenue(JSON.parse(fs.readFileSync(0, 'utf8'))); console.log(v.pois.length + ' ' + v.zones.length);"
    pois, zones = map(int, _run(ws, "node", "--input-type=module", "-e", check, stdin=venue_text).split())
    (ws.root / "site" / "scene" / "venue.json").write_text(venue_text)
    return {"places": pois, "zones": zones, "zip": str(zip_site(ws))}


def viewer_source():
    """The git tree id of viewer/ (as molab_setup.sh stamps it into dist/.namma-source), or None outside git."""
    result = subprocess.run(["git", "-C", str(REPO), "rev-parse", "-q", "--verify", "HEAD:viewer"],
                            capture_output=True, text=True)
    return result.stdout.strip() or None


def ensure_viewer(ws):
    """Rebuild the web viewer when the code changed since it was built. 10 Dec: a rebuilt space went out with a viewer built
    before the eye-height range was widened, and the live site refused its own walking setup ("Invalid saved eye
    height"); pulling new code does not rebuild dist/, and this stage only checked that dist/ existed."""
    stamp, want = VIEWER / "dist" / ".namma-source", viewer_source()
    built = (VIEWER / "dist" / "aholo" / "index.html").exists()
    if built and (want is None or (stamp.exists() and stamp.read_text().strip() == want)):
        return False
    ws.status(message="Building the web viewer for this code")
    if not (VIEWER / "node_modules").exists():
        _run(ws, "npm", "ci", "--no-audit", "--no-fund", cwd=VIEWER)
    _run(ws, "npm", "run", "build", cwd=VIEWER)
    stamp.write_text(want or "unknown")
    return True


def add_camera_map(dataset, site, work):
    """Attach only a complete map to a newly packaged walking scene."""
    from namma.ar_map import build_map

    landmarks = work / "ar.json"
    views = build_map(dataset, landmarks)
    manifest_path = site / "scene" / "scene.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["arMap"] = {"file": "ar.json", "sha256": hashlib.sha256(landmarks.read_bytes()).hexdigest()}
    updated = work / "ar-scene.json"
    updated.write_text(json.dumps(manifest, indent=2))
    landmarks.replace(site / "scene" / "ar.json")
    updated.replace(manifest_path)
    return views


def add_opening(site, work):
    """Attach the selected view only to this job's portable site."""
    from namma.workspace import write_json

    manifest = site / "scene" / "scene.json"
    data = json.loads(manifest.read_text())
    data["initialView"] = json.loads((work / "opening.json").read_text())
    data["opening"] = {"file": "opening.jpg"}
    shutil.copyfile(work / "opening.jpg", manifest.parent / "opening.jpg")
    write_json(manifest, data)


def run(ws, cfg):
    ensure_viewer(ws)
    if not (VIEWER / "dist" / "aholo" / "index.html").exists():
        raise RuntimeError("The web viewer is not built: run molab_setup.sh (step 'viewer')")
    # The exported result as the importer takes it: one zip, or its parts manifest when it was split.
    found = sorted((ws.export / "DOWNLOAD_THIS").glob("result-*/*.zip.parts.json")) or sorted(
        (ws.export / "DOWNLOAD_THIS").glob("result-*/*.zip"))
    if not found:
        raise RuntimeError("No exported result to publish")
    archive = found[0]
    work, site = ws.root / "site-work", ws.root / "site"
    for old in (work, site):
        shutil.rmtree(old, ignore_errors=True)
    title = ws.job.get("title") or ws.job.get("job_id", "Namma Space")
    ws.status(stage="site", message="Compressing the splats for the browser", progress=None)
    _run(ws, VENV_BIN / "python", VIEWER / "scripts" / "scene-pipeline.py", "--geometry", archive, "--title", title,
         "--data", work, "--id", "space")
    scene, cameras = work / "scene-library" / "space" / "scene.json", work / "scene-imports" / "space" / "source" / "cameras.json"
    ws.status(message="Finding the floor and the entrance")
    warnings = []
    coverage = ((ws.receipt("mesh") or {}).get("metrics") or {}).get("coverage") or {}
    if coverage.get("surround", 1) < 0.6:  # namma.mesh.surround_coverage
        warnings.append(f"Turned away from where the video looked, only {coverage['surround']:.0%} of the view shows "
                        f"the space (along the filmed path {coverage.get('on_path', 0):.0%}): film every direction, "
                        "including the floor, for a space that holds up while walking around.")
    try:
        walking = json.loads(_run(ws, "node", VIEWER / "scripts" / "walking-setup.mjs", "--scene", scene, "--cameras", cameras,
                                  "--output", work / "walking-setup.json").strip().splitlines()[-1])
    except RuntimeError as error:
        walking = None
        warnings.append(f"No walking entrance could be derived ({error}); the site opens for free flight only.")
        ws.log("WARNING " + warnings[-1])
    model = ws.train / "final.pt"
    if walking and model.is_file():
        # Keep the mesh-only opening on restored jobs without weights or if scoring fails.
        ws.status(message="Comparing the first view from nearby walkable spots")
        try:
            from namma import opening
            setup, views = work / "walking-setup.json", work / "views.json"
            _run(ws, "node", VIEWER / "scripts" / "opening-views.mjs", setup, scene.parent / "collision.glb", views)
            walking["opening"] = opening.run(model, setup, views)
            ws.log(f"Opening views: {walking['opening']}")
        except Exception as error:
            ws.log(f"WARNING keeping the first walkable camera: {error}")
    found = ws.root / "places" / "venue.json"  # namma.places: packaged as the site's starting places (validated there)
    if found.exists() and json.loads(found.read_text()).get("pois"):
        shutil.copy2(found, scene.parent / "venue.json")
    ws.status(message="Writing the website")
    _run(ws, "node", VIEWER / "scripts" / "package-aholo-scene.mjs", "--scene", scene, "--library", work / "scene-library",
         "--output", site, "--output-root", ws.root, *(["--setup", work / "walking-setup.json"] if walking else ["--inspection"]))
    if walking and walking.get("opening"):
        add_opening(site, work)
    ar_views = 0
    if walking:
        ws.status(message="Preparing visual landmarks for camera directions")
        try:
            ar_views = add_camera_map(ws.dataset, site, work)
        except Exception as error:
            ar_views = 0
            ws.log(f"WARNING camera landmarks: {error}")
            warnings.append("Visual positioning unavailable. Camera directions need manual alignment.")
    archive = zip_site(ws)
    files = [p for p in site.rglob("*") if p.is_file()]
    return {"walking": walking, "ar_views": ar_views, "files": len(files), "bytes": sum(p.stat().st_size for p in files),
            "zip_bytes": archive.stat().st_size, "title": title, "warnings": warnings}, [site]
