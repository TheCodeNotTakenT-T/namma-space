# Namma Space

**Film a building with a phone. Get back a link where anyone can walk through it in photorealistic 3D, search
for a room, follow directions there, and switch on AR to be guided on site.**

Team ruakpeedkahem (rpk), NIT Goa · Techfest 2026-27, IIT Bombay · Round 3 (Grand Finale).

| Space | Footage | Held-out PSNR | Live link |
| --- | --- | --- | --- |
| Classroom (Round 1 footage, new pipeline) | DSLR, 4:47 | **24.4 dB** (Round 1: 20.7) | https://classroom-new-pipeline.pages.dev |
| Common room | one 4-min phone video | **26.5 dB** | https://common-room-366.pages.dev |
| Church (Tanks and Temples public video) | 10:43 | 20.5 dB (published 3DGS: 22.8) | https://church-public-dataset.pages.dev |
| Classroom, Round 2 submission | DSLR, 4:47 | 20.7 dB | https://namma-space-7ny.pages.dev |

PSNR is measured on photos the training never saw (every 24th frame), so it compares builds of the same space,
not different spaces. Every link we published, with what changed each time, is in the history below.

**Open a link on a laptop** (WASD to walk, drag to look, `/` to search, `M` for the map) **or on a phone**
(stick to walk, the yellow **AR** button for directions on site).

## What makes it different

- **Our own capture app tells you while you film.** [Namma Capture](capture-app/) (Android, offline) locks the main lens,
  shutter, white balance and focus, reads the light all around the room to pick one exposure for it, and coaches the
  walk live: too fast, blurry, plain wall, directions still missing. Each take ends with a verdict, so nobody waits
  hours for a build to learn that the video was bad.
- **Video in, link out, with nothing in between.** You never see a 3D file. The studio notebook takes a Google
  Drive folder of videos; a few hours later the space is online with its own address and a private editor link.
- **It finishes on free, unreliable machines.** molab's free GPU disappears after 90 idle minutes, after 12
  hours, or when memory runs out. Every stage is copied to Drive with a checksum, the build in progress is
  remembered there, and a new session carries on by itself: finished stages are skipped and training resumes
  from its last checkpoint. ([How](docs/ARCHITECTURE.md#3-surviving-a-lost-session))
- **You can walk it, not just look at it.** A collision surface is built from the trained model. The walkway under
  the path the phone took is always kept clear, the eye height is the height the phone was held at, and the walk
  starts where the first video started.
- **Places find themselves.** While the space is built, an open-vocabulary detector (OWLv2) looks through the
  video for what people search for indoors: doors and exits, boards and screens, stairs and lifts, washrooms,
  water, fire extinguishers. Each find is placed in 3D from the camera pose and the metric depth, and kept only
  when at least 3 different frames agree. The space goes online already labelled and searchable; the editor can
  rename, move or delete any of them. On the classroom it placed the projector, a door, a chair and a dustbin; on the
  common room the table-tennis table and a door; every one correct on inspection, while the classroom's blackboard
  was missed (it favours precision over recall). ([How](docs/ARCHITECTURE.md#2-inside-one-build-the-eight-stages))
- **Wayfinding on top:**
  - places and zones tagged in the browser and saved live (no rebuild), by anyone with the editor link (the
    **Tag places** button explains how);
  - search that forgives typos and understands other words ("toilet", "where can I sit");
  - routes on a navigation mesh that bend around furniture, with turn-by-turn steps;
  - tours of several stops, ordered by an exact solver;
  - a bird's-eye map and a heading-up radar.
- **AR on any phone:**
  - **True AR** (WebXR, ARCore phones) lays arrows on the real floor;
  - **Camera AR** (iPhones and phones without ARCore) shows the camera with a compass arrow and a step count.
- **Every default was measured.** Recipe changes were tested one at a time against held-out scores on our footage
  and on public benchmarks, and the losers were dropped (see [Settings](#settings-and-why-they-are-what-they-are)).
- **Free and commercially usable:** free molab GPU, free Google Drive, free Cloudflare Pages. Every component's
  licence allows commercial use ([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).

## How it works in one picture

```mermaid
flowchart LR
    A["Videos<br/>(phone or camera)"] --> B["frames<br/>sharp keyframes"]
    B --> C["sfm<br/>camera poses"]
    C --> D["priors<br/>metric depth + scale"]
    D --> E["train<br/>Gaussian splats"]
    E --> F["mesh<br/>collision surface"]
    F --> P["places<br/>found automatically"]
    P --> G["export + site<br/>web viewer package"]
    G --> H["Cloudflare Pages<br/>live link + editor link"]
    B & C & D & E & F & P & G -. "verified copies" .-> I[("Google Drive")]
    I -. "resume after a lost session" .-> B
```

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) has the full data-flow diagrams: the whole system, each stage's
files, the resume protocol, the viewer, and live places.

## Build a space

There are two ways to build, and they run the same pipeline. Step-by-step instructions, with what to do when
something goes wrong, are in **[docs/GUIDE.md](docs/GUIDE.md)**.

### A. In the browser, on a free cloud GPU (no coding)

You need a Google account with Drive, a free [molab](https://molab.marimo.io) account, and optionally a free
Cloudflare account for the live link.

1. **Film** with the [capture app](capture-app/) or any camera, following [docs/CAPTURE_SOP.md](docs/CAPTURE_SOP.md): slow, at eye level, exposure locked, loop
   closed. Put the videos in one Drive folder, named in walking order (`01_hall.mp4`, `02_room.mp4`).
2. **Open the studio:** on molab, *Import notebook* → *From GitHub* →
   `https://github.com/TheCodeNotTakenT-T/namma-space/blob/round2/notebooks/namma_space.py`. In the notebook's
   compute menu (top right) pick the **GPU** and *Apply and restart*, then open it as an app (*Run as app*, or `/app`
   after its address), in one tab only. It fetches the code from this repository by itself.
3. **01 Engine:** **Connect Google Drive** and paste back the code Google shows. The engine installs itself: about
   10 minutes when an earlier session saved its compiled builds on Drive, about an hour the very first time.
4. **02 Footage:** type the Drive folder, press **Find videos**, name the space.
5. **03 Build:** paste a Cloudflare API token once (the studio lists the permissions it needs and checks it; tick
   *Remember*), then **Build the space**. A route shows each stage live. If molab stops, open the notebook again
   and connect Drive: the build carries on.
6. **04 Your space:** the live link to share, and the private editor link for tagging places.

### B. One command on any Linux GPU machine

```bash
bash build_space.sh /path/to/videos --title "Lecture Hall Complex"
```

- Works on Linux or WSL2 with an NVIDIA driver for CUDA 13.0.
- The first run installs the pinned environment (`molab_setup.sh`, 20-60 minutes).
- Then it builds without asking anything: a 10-minute smoke test, then every stage, with a status line per stage.
- Running the command again carries on where it stopped.
- The site ends up in `spaces/<job>/site` and `site.zip`. With `CLOUDFLARE_API_TOKEN` set, it also goes online.
- Options: `--out DIR`, `--no-smoke`, `--keep-low-score`, `--settings JSON`.

### Tag places (both ways)

Open the editor link, press **Tag places**, then click a spot for a place or the corners of an area for a zone,
and press **Save**. Visitors see the places within a minute. Rebuilding the space publishes to the same address
and keeps the places.

## Repository map

| Path | What it is |
| --- | --- |
| [`notebooks/namma_space.py`](notebooks/namma_space.py) | **Namma Space Studio**, the marimo notebook you open on molab |
| [`build_space.sh`](build_space.sh), [`namma/local.py`](namma/local.py) | the one-command build on your own GPU |
| [`molab_setup.sh`](molab_setup.sh), [`env/`](env/) | the pinned GPU environment: Python 3.12, PyTorch 2.11 + CUDA 13.0, gsplat, Depth Anything V2 (transformers), COLMAP (pycolmap), Open3D, Node.js |
| [`namma/`](namma/) | the pipeline: `frames`, `sfm` + `matching`, `priors`, `trainer`, `mesh`, `export`, `site` (run by `pipeline`); `driver`, `resume`, `backup`, `session`, `studio`, `drive_login` for the studio; `publish` (Cloudflare); `capture_check`, `diagnose`, `experiment`, `compare`, `benchmark` |
| [`viewer/`](viewer/) | the web viewer: splat rendering, walking, places, search, routes, map, AR; the site packager; the live-places function ([viewer/README.md](viewer/README.md)) |
| [`capture-app/`](capture-app/) | **Namma Capture**, the Android app for filming: Kotlin, Compose, Camera2, no network ([how it works](capture-app/README.md)) |
| [`scripts/molab_recover.sh`](scripts/molab_recover.sh) | after a molab reset, with nobody at the studio: code, login, setup, resume |
| [`tests/`](tests/) | pipeline tests with stand-ins for the GPU parts, and a 30-second sample clip |
| [`docs/`](docs/) | [GUIDE](docs/GUIDE.md) (operating), [ARCHITECTURE](docs/ARCHITECTURE.md) (data flow), [CAPTURE_SOP](docs/CAPTURE_SOP.md) (filming), [MOLAB_SETUP](docs/MOLAB_SETUP.md) (studio and setup details), [BENCHMARK_CELLS](docs/BENCHMARK_CELLS.md) |

## Settings, and why they are what they are

Defaults live in [`namma/config.py`](namma/config.py), each with the measurement behind it. A job keeps the
settings it was created with, so changing a default only affects new jobs. The studio's *Advanced settings* and
`--settings` take overrides as JSON, for example `{"train": {"max_steps": 60000}}`.

| Stage | Default | Why |
| --- | --- | --- |
| frames | ≥ 2 sharp frames per second, sharpest in a 0.2 s window | a walk forward barely moves the image; a motion-only trigger left about one frame per metre |
| sfm | SIFT first; ALIKED + LightGlue on the GPU when SIFT leaves over 10% unplaced (walks of 2,500+ frames try ALIKED first) | SIFT poses were more precise on our classroom (23.4 vs 22.7 dB colour-matched); learned features placed all 3,969 frames of a 33-min multi-room walk |
| sfm | SIFT matched on the GPU whenever there is one | COLMAP's CPU matcher used 50+ GB on a 7-minute video and crashed molab three times (10 Dec); the GPU path uses ~5 GB |
| sfm | GLOMAP global solve + re-triangulation + bundle adjustment; incremental only when that fails | 1.63 → 1.03 px in 17 s on the classroom; the incremental mapper took 210 s for 0.92 px |
| priors | Depth Anything V2 Small (Apache-2.0) per frame, fitted to the SfM points; metric scale from the phone's height above the floor (1.45 m) | agrees with the camera solve to 2.5-3.1% (median); gives the scene real metres, guides training, fills plain walls in the collision mesh and puts places on the right surface |
| train | gsplat MCMC, 1M Gaussians, 20 steps per training frame between 30k and 80k, plus depth (0.2 → 0.02) and normal (0.05) losses against the priors, a dense start from them, a needle penalty and floaters cleared from the walked path | Round 1 classroom, same inputs: 24.33 dB / LPIPS 0.276 with rendered depth 15% off the priors (median), against 23.20 dB / 0.310 / 46% off without them; without priors training also collapsed to 18.0 dB once |
| train | collapse rollback, then classic 3DGS if MCMC does not converge, and a 16 dB stop | a 33-min multi-room walk collapsed under MCMC at 15.8 dB; classic 3DGS held 21.5, and 80k steps reached 23.9 |
| mesh | TSDF of rendered depth on a 2 cm grid, 8 cm surface band, a 35 cm walkway kept clear either side of the filmed path | a thinner band broke walls apart; a shiny floor buried the walkway until the filmed path was cleared |
| places | OWLv2 (open vocabulary) on up to 300 frames, score 0.3; a place needs 3 different frames; rows of chairs, benches and desks are left out | one-frame false alarms never become places; a classroom does not need 40 "Bench" labels |

Every training run reports **PSNR** of the plain render (what the viewer shows), **colour-matched PSNR** (ignores
exposure differences), **SSIM** and **LPIPS**, on held-out frames.

## Check the code without a GPU

```bash
cd viewer && npm ci && npm test && npm run build && cd ..          # 104 viewer tests: search, routes, AR maths, packaging
python -m venv .venv && .venv/bin/pip install -r env/requirements.lock.txt   # Linux, Python 3.12
python tests/run_local_pipeline.py tests/sample/classroom_30s.mp4 /tmp/namma-test   # every stage, stand-in renderer
python tests/test_driver_resume.py      # a build carried on after its session died
python tests/test_local_runner.py       # build_space.sh's build step
python tests/test_capture_check.py      # the footage check
```

The pipeline test cuts the sample clip into two overlapping videos and checks that they join into one camera
solve. It runs every stage with a small stand-in for gsplat, kills training after its first checkpoint and
resumes it, backs up to a folder standing in for Drive, restores into a fresh job and checks that finished
stages are not repeated. It tests the plumbing, not image quality. The viewer tests, the capture app's tests and a lint of
the pipeline run on every push ([.github/workflows/checks.yml](.github/workflows/checks.yml)).

## History

- **Round 1 (Oct):** first walkable classroom, 20.7 dB. Still online at https://round1.namma-space-7ny.pages.dev
- **Round 2 (Nov):** places, search, routes, tours, bird's-eye view, live tagging. The submitted code is the git
  tag [`round2-submission`](https://github.com/TheCodeNotTakenT-T/namma-space/tree/round2-submission).
- **Round 3 preparation (Dec):**
  - long multi-room walks: learned features, GPU matching, the classic-3DGS fallback, steps per frame;
  - the walking fixes for real buildings (shiny floors, a phone held low);
  - the recipe freeze to plain gsplat MCMC after benchmark calibration, then depth and normal priors back on once
    off-path haze could be measured (12 Dec);
  - the phone layout and AR;
  - the capture app, with one exposure chosen for the whole room.

## Licences

Our code: MIT ([LICENSE](LICENSE)). Every pipeline and viewer component allows commercial use; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
