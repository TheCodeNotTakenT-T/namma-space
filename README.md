# Namma Space

**Phone videos of an indoor space become a photorealistic 3D space you can walk through, search and get
directions in, from a link in any browser.**
Team ruakpeedkahem (rpk): Akarsh Shrivastav, Mayan S Hiremath, NIT Goa · Techfest 2026-27, IIT Bombay.

- **Live app:** https://namma-space-7ny.pages.dev/ opens straight into the room: WASD to walk, drag to look,
  `/` to search, `M` for the bird's-eye view. Best in a desktop browser using its dedicated GPU.
  The Round 1 version stays at https://round1.namma-space-7ny.pages.dev/
- **Capture SOP:** [docs/CAPTURE_SOP.md](docs/CAPTURE_SOP.md) (one video per room, or several that join into a floor)
- **Sample data:** [tests/sample/](tests/sample/) (30 s of our classroom capture)

## Round 2 at a glance: places, search and navigation

The live app is our Round 1 classroom (the same 1M-Gaussian reconstruction) with every Round 2 feature: 6 tagged
places and a zone, instant search, names revealed on click, walking routes that bend around the benches,
multi-stop visits, a bird's-eye view, and live tagging through a private editor link.

| Module | Role |
| --- | --- |
| [`viewer/src/venue.js`](viewer/src/venue.js) | The venue document: places, zones and levels in the reconstruction's own coordinates, validated on load and save |
| [`viewer/src/spatial-index.js`](viewer/src/spatial-index.js) | Uniform-grid spatial index: nearest places and "which zone am I in" in constant time |
| [`viewer/src/search.js`](viewer/src/search.js) | Instant search: typo-, prefix- and synonym-aware, ranked by match, then walking distance |
| [`viewer/src/navigation.js`](viewer/src/navigation.js) | Recast navigation mesh from the collision surface; tagged places brought down to the floor; shortest paths |
| [`viewer/src/route.js`](viewer/src/route.js) | Turn-by-turn steps, progress while walking, floor arrows, clearance from obstacles |
| [`viewer/src/tour.js`](viewer/src/tour.js) | Visits with several stops: exact (Held-Karp) up to 12 stops, 2-opt beyond |
| [`viewer/src/bvh.js`](viewer/src/bvh.js) | Bounding-volume hierarchy for click picking and sight lines on the collision mesh |
| [`viewer/aholo/wayfinding/`](viewer/aholo/wayfinding/) | Search panel, place cards, labels, route on the floor, radar and map, bird's-eye view, tagging tools |
| [`viewer/functions/scene/venue.json.js`](viewer/functions/scene/venue.json.js) | Live places on the hosted site (Cloudflare Pages Function + Workers KV; the edit key is checked by its SHA-256) |

`cd viewer && npm ci && npm test` runs 67 tests, among them: routes stay within 2% of an exhaustive grid
search's shortest path, a 75 cm aisle stays walkable while walls and benches block, search survives typos and
understands synonyms, and saving places needs the edit key. They run on every push
([.github/workflows/checks.yml](.github/workflows/checks.yml)).

**Why a classroom again.** End-semester exams took most of November, so we could not capture and process a
larger venue to our standard in time. The pipeline already handles them (several videos joined into one floor,
training in parts, camera matching on the GPU for long walks); a larger venue is our next step.

```
videos ──> keyframes ──> camera poses ──> depth/normal ──> Gaussian ──> collision ──> website ──> online
 (one or    (PyAV, sharp, (SIFT; ALIKED +  priors           splats       surface       (viewer,     (Cloudflare
  several,   >= 2/s,       LightGlue on    (MoGe-2,         (gsplat      (TSDF of      splats,      Pages, live
  joined)    upright,      the GPU when    metric scale)    MCMC, pose   rendered      collision,   places)
             HDR->SDR)     SIFT misses                      refinement)  depth)        entrance)
                           frames; GLOMAP
                           + refinement)
            all in the Namma Space Studio notebook on a free Molab GPU, every stage backed up to Google Drive
```

## Build a space (no coding)

You need a Google account with Drive and a free [Molab](https://molab.marimo.io) account.

1. **Record** following [docs/CAPTURE_SOP.md](docs/CAPTURE_SOP.md). Several videos join into one space when
   each starts where the previous one ended. Name them in walking order (`01_hallway.mp4`, `02_room_a.mp4`)
   and put them in one Google Drive folder. Before uploading, `python -m namma capture-check <folder>` on a laptop
   flags blurry, too-fast, badly exposed or unjoined clips while you can still film them again.
2. **Open the studio:** on Molab, create a notebook from [`notebooks/namma_space.py`](notebooks/namma_space.py)
   and choose a **GPU** runtime.
   - The studio fetches its code from this repository's `round2` branch. A `namma-space.bundle` uploaded next to the notebook takes precedence, for code not on GitHub yet.
   - Afterwards it can be opened as an app (Molab's *Run as app*): the studio alone, no code.
3. **01 Engine:** press **Connect Google Drive**, sign in in the tab it opens, and paste back the code Google shows.
   - Molab's Files panel (*Remote storage*, *Google Drive*) works too.
   - The engine then installs itself: about 10 minutes when compiled builds saved on Drive by an earlier session can be reused, longer the first time.
4. **02 Footage:** type the Drive folder and press **Find videos**. The videos appear as stops on a walk, in
   the order they will be joined; name the space.
5. **03 Build:** paste a Cloudflare API token once (free account; the studio lists the three permissions it
   needs and checks the token straight away; tick *Remember* to keep it on your Drive for later sessions), then
   press **Build the space**. A route shows each stage as it runs (frames, cameras, depth, splats, collision,
   website) with live numbers and training previews, and names any video that did not join the others. Keep the
   tab open while it builds (Molab can stop idle sessions). If Molab stops anyway, open the notebook again and
   connect Drive: the build carries on by itself, and finished work comes back from Drive without copying the
   videos again. **Stop the build** cancels it; **Carry on** continues a stopped or failed build; when training
   scores under the 16 dB check, **Keep this result** finishes the space anyway after you have looked at it.
6. **04 Your space:** the space is online by itself: a **live link** to share, which opens straight into walking
   at the start of your first video, and a private **editor link**. Without a token, press **Put it online**
   later, or download the website (one zip) for any static host.
7. **Tag places:** open the editor link, press **Tag places**, add places and zones, then **Save**. Visitors see
   them within a minute and can search, click places and follow walking directions. Nothing to upload again.

## Build on your own GPU machine (one command, no notebook)

On a Linux machine with an NVIDIA GPU (WSL2 works), from this folder:

```bash
bash build_space.sh /path/to/videos --title "Lecture Hall Complex"
```

- **Videos:** a folder (its videos are joined in name order: `01_...`, `02_...`), or the video files in walking order.
- **First run:** installs the pinned GPU environment (`molab_setup.sh`): internet, about 20-40 minutes. Needs an NVIDIA driver that supports CUDA 13.0 (PyTorch cu130).
  - Without root, the setup keeps its sources and compiled builds in this folder instead of `/opt`.
  - Later runs reuse the environment; `--setup` installs it again.
- **The build** (`python -m namma.local`): a 10-minute smoke test on the first 20 seconds, then frames, cameras, depth, splats, collision and the website. A status line is printed per stage and about once a minute during training, with the time left. Nothing to answer.
- **Stops:** running the same command again carries on where it stopped. Finished stages are skipped, and training resumes from its last checkpoint.
- **Result:** the website is in `spaces/<job>/site` (any static host) and `spaces/<job>/site.zip`. The end of the output gives the scores, the walkable floor area and how to open the site on this machine.
- **Going online:** with `CLOUDFLARE_API_TOKEN` set (see [How it goes online](#how-it-goes-online)), the space also goes online, and the output ends with the live link and the editor link.
- **Logs:** everything printed is kept in `build-logs/`, and each stage's own log is in `spaces/<job>/logs`.
- **Options:**
  - `--out DIR`: where the jobs go.
  - `--keep-low-score`: finish a space whose training scored under the 16 dB check.
  - `--no-smoke`: skip the smoke test.
  - `--settings JSON`: setting overrides, for experts.

## Places, search and navigation (Round 2)

- **Tag places and zones** in the browser: click a spot in the room, or click the corners of a floor area.
  Places are stored in the scene's own coordinates: on the live site (editor link, **Save**), or in `venue.json`
  next to the scene.
- **Instant search** that forgives typos and understands other words ("toilet", "where can I sit",
  "nearest exit"), ranked by walking distance.
- **Click any label or zone** to see its name, distance and walking time.
- **Obstacle-aware walking routes** on a navigation mesh built from the reconstruction, drawn on the floor
  with turn-by-turn directions that update as you walk, and an optional guided walk.
- **Visits with several stops**, ordered by an exact shortest-route solver.
- **Bird's-eye view** of the real scan with the ceiling cut away, and a heading-up radar.

Details, module map and tests: [viewer/README.md](viewer/README.md).

## How the website is made

The pipeline's last stage packages the space with the viewer's own tools, so a non-technical user never sees a
3D file: `viewer/scripts/scene-pipeline.py` checks the result and compresses the splats for the browser,
`viewer/scripts/walking-setup.mjs` finds the floor and places the walking entrance where the first video
started (using the viewer's own floor-alignment and navigation code), and `viewer/scripts/package-aholo-scene.mjs`
writes the site. Scale comes from the depth model when it agrees with how high the phone was held, otherwise
from that height (~1.45 m); it is an estimate, not a survey. If no entrance can be found the site still opens
for free flight and the studio says why.

## How it goes online

`namma/publish.py` gives every space its own Cloudflare Pages site on the free plan, named after the space (a name
already used by anything else gets the job's hash added; nothing is overwritten). It uploads the site with
wrangler, together with `viewer/functions/scene/venue.json.js`: that function serves the places saved on the live
site (Workers KV) and accepts **Save** from the editor link, whose key never leaves the browser (it sits after `#`;
the site stores only its SHA-256). The studio runs it after every build when it has a token, and keeps the address
and the editor link with the job's backups on Drive, so a rebuild goes to the same address and keeps the places.

## Repository layout

| Path | What it is |
| --- | --- |
| `notebooks/namma_space.py` | **Namma Space Studio**: the marimo notebook you open on Molab (engine, footage, build, your space) |
| `notebooks/quality_experiment.py` | Retrains a finished space under several settings and compares them side by side |
| `molab_setup.sh` | Pinned GPU environment: Python 3.12, PyTorch 2.11 + CUDA 13.0, gsplat, MoGe-3 (FlexGEMM), Node.js, the built viewer, self-checks |
| `build_space.sh` | One command on any Linux GPU machine: the setup above, then the whole build from local videos (`namma/local.py`) |
| `namma/` | The pipeline: `frames`, `sfm`, `priors`, `trainer`, `mesh`, `export`, `site`; `pipeline` runs them, `publish` (puts the site online), `backup` (Drive), `driver` (one build), `session` and `studio` (what the notebook shows), `gpu_check`, `capture_check` (judges footage on a laptop before a build) |
| `env/` | Locked Python requirements and the one gsplat patch |
| `viewer/` | Browser viewer, importer, automatic walking setup and site packager ([viewer/README.md](viewer/README.md)) |
| `tests/` | Local end-to-end pipeline test (stand-in renderer, two joined clips) and the sample clip |
| `docs/` | Capture SOP and Molab details ([MOLAB_SETUP.md](docs/MOLAB_SETUP.md)) |

Measured on Molab for our 4 min 47 s classroom video (613 keyframes): frame selection 12 min, camera poses
32 min, depth priors 3.5 min, training 14 min, mesh and export 1 min. Result: all 613 frames posed at 1.0 px
mean reprojection error; 20.7 dB PSNR and 0.888 SSIM on 26 held-out frames; 1,000,000 Gaussians; 199,999-triangle
collision mesh; 24 MB web model.

## Check the code without a GPU

```bash
python -m venv .venv && .venv/bin/pip install -r env/requirements.lock.txt   # Linux, Python 3.12
(cd viewer && PATH="../.venv/bin:$PATH" npm ci && PATH="../.venv/bin:$PATH" npm run build)
python tests/run_local_pipeline.py tests/sample/classroom_30s.mp4 /tmp/namma-test
python tests/test_capture_check.py      # the capture check on synthetic clips
python tests/test_driver_resume.py      # a build carried on after its session died, and the heartbeat (no GPU, stand-in Drive)
python tests/test_local_runner.py       # build_space.sh's build step with a stand-in for each stage (no GPU)
python tests/test_drive_login.py        # the studio's own Google Drive sign-in (needs gdrive_fsspec; no Google)
python tests/test_experiment_plan.py    # the quality experiment's plan (no GPU)
cd viewer && npm test && python3 test/scene-pipeline.test.py
```

The pipeline test cuts the clip into two overlapping videos, as if filmed in two goes that meet at a doorway,
and checks that they join one camera solve with a camera model each. It runs every stage with a small stand-in
renderer instead of gsplat, kills training after its first checkpoint and resumes it, checks the export format
and the website, backs up to a local folder standing in for Drive, restores into a fresh job and checks that
finished stages are not repeated. It tests the plumbing, not image quality.

## How the reconstruction gets its quality

- **Frames:** at least two sharp frames per second of walking (a walk forward barely moves the image, so a
  motion-only trigger left about one frame per metre), turned upright for phones held vertically, and HDR
  video (iPhone default) converted to ordinary colours.
- **Camera poses:** SIFT, as it gives the most precise poses: on our classroom test, with the same frames and
  trainer, 23.4 dB colour-matched PSNR against 22.7 dB from learned ALIKED + LightGlue features (which found 2.8x as
  many 3D points but locate them less exactly). When SIFT leaves frames unplaced (plain walls, long corridors), the
  learned features run on the GPU as a rescue, pairing frames along the walk and look-alike frames found with
  DINOv2, and win if they place clearly more. The global (GLOMAP) solve is refined by re-triangulation and bundle
  adjustment (1.63 to 1.03 px in 17 s on that test; the incremental mapper needed 210 s for 0.92 px and slows down
  sharply, so walks over 1,500 frames get it only when the global solve fails).
- **Long walks:** COLMAP's CPU matcher would need many hours for a whole floor (~300k frame pairs on molab's 4 CPU
  cores), so above 1,500 frames the SIFT features are matched on the GPU with COLMAP's own rule (nearest descriptor
  by angle, ratio 0.8, both ways: every match COLMAP's brute force finds, 16x faster even on a laptop GPU), for
  walk neighbours and DINOv2 look-alikes, then checked by COLMAP with fewer RANSAC trials. A camera step that stops
  part-way (a lost session) leaves its database, and the next run continues it: finished frames and pairs are
  skipped. Every 10 minutes the log records memory, disk and load.
- **Training:** gsplat MCMC with metric depth and normal priors from MoGe-3 (MoGe-2 when MoGe-3 cannot load), a
  learned pose correction per frame (phone video poses are slightly off), a dense start from the depth priors so
  plain surfaces begin covered, and per-frame colour correction. Since 7 Dec (quality v2, after the church came out
  soft up close): training images at 2880 px, up to 5M Gaussians in one model (less on a smaller GPU), 45 steps per
  training frame (30k-80k), a penalty on needle-shaped Gaussians (they streak when seen from a new angle), and the
  space the camera walked through is kept clear of floaters (Gaussians within 25 cm of a camera position are made
  transparent while training and left out of the export). Coarse-to-fine resolution and SelectiveAdam are available but off: both cost
  quality in our classroom test. Frames are read from disk as training uses them (a few ahead), so memory does
  not grow with the length of the walk. Held-out frames are scored with PSNR, SSIM and LPIPS, from poses aligned
  like their neighbours'.

## Settings that matter

Defaults (`namma/config.py`) are the ones that produced the Round 1 room. Options (the studio's **Advanced
settings** take them as JSON):

- **Large spaces train in parts.** A capture with more than `train.part_frames` (3,000; 700 until 7 Dec) frames
  whose cameras span more than
  `train.part_min_extent` (25 m) is split: the whole space trains first (half the steps), then each part, a
  cluster of camera positions on the floor plane, is refined with its own budget from the whole-space Gaussians
  in and around its cell, with the rest of the space drawn as a fixed background and the colour correction held
  fixed. Each part keeps the Gaussians in its own cell; the parts are merged, up to `train.max_splats` (5M,
  about a 120 MB web model) in total, and then all of them train together for `train.joint_steps` (half the
  steps). A part refined in front of a frozen neighbour grows Gaussians that hide the neighbour's errors; once
  the neighbour is replaced by its own refined part they show as smears and seams (the Round 1 classroom, split
  in two, scored 19.7 dB against 20.7 dB as one model in Round 1). A room or hall trains as one model however
  long the walk. Collision, export and the website work on the merged model; collision uses `mesh.max_views`
  views per part. Finished parts are backed up to Drive, so a Molab stop costs at most the part in progress.

- `train.ppisp = true`: NVIDIA PPISP models each frame's exposure, vignetting, colour and camera response
  during training instead of a simple per-frame colour fix (the studio has a checkbox for it).
- `train.strategy = "default"`: original 3DGS densification, grows past 1M Gaussians.
- `priors.image_long_side = 3840`: 4K training images from 4K video (2880 by default; 3840 not yet run on a GPU).
- `train.cap_max`, `train.steps_per_frame`, `train.max_steps`, `train.erank_lambda`, `train.carve_radius`: the
  quality v2 settings above (0 turns the last three off).
- **Collision:** rendered depth fused on a 2 cm grid on the GPU (Open3D), with the depth priors filling faint walls
  and edge pixels left out so gaps between objects stay open (`mesh.fill_from_priors`, `mesh.edge_filter`). Surfaces
  are fused in an 8 cm band (at least 3 voxels on the CPU's coarser grid; `mesh.trunc_metres`): a thinner band broke
  walls and floor apart on noisy depth.

Every training run reports two scores on held-out photos: **PSNR** of the plain render, which is what the
web viewer shows, and **colour-matched PSNR** after the best colour map onto the photo, which ignores
exposure differences and measures detail and geometry.

## Compare settings on a finished space

[`notebooks/quality_experiment.py`](notebooks/quality_experiment.py) retrains a finished space under several
settings on its saved frames, camera solve and depth priors, and renders held-out photos from every result
side by side (`python -m namma.experiment`, `python -m namma compare`).
- The saved data is downloaded once; later settings link to the first one's files.
- The notebook stops each setting after training (`--until train`).
- A setting that fails does not stop the others.
- The notebook shows each setting's held-out PSNR at every checkpoint as it trains.

The settings are defined in `namma/experiment.py`:
- `lr1`: the position learning rate at gsplat's usual scale instead of the walk's (`train.means_lr_scale`);
- `default`: 3DGS densification instead of MCMC;
- `baseline`, `depth-hold`, `sparse` and `ppisp`.

`tests/test_experiment_plan.py` checks this plan without a GPU, in about 20 s. The **0. Quick GPU test** button
(`python -m namma.experiment selftest`, about 15 minutes) runs `tests/run_local_experiment.py` on the bundled
clip on the cloud GPU. On a laptop that cannot compile gsplat, `--small` runs the same test with the stand-in
renderer `tests/fake_gsplat.py`. That checks PPISP and the experiment flow, but not gsplat.

## Licences

Our code: MIT ([LICENSE](LICENSE)). Every pipeline and viewer component allows commercial use; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
