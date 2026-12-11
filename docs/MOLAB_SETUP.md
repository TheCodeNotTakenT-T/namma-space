# Namma Space Studio on Molab: videos to a walkable 3D website

One notebook, [`notebooks/namma_space.py`](../notebooks/namma_space.py), does everything. Its code cells are
hidden, so it opens as the studio. Every Molab session starts empty; the studio fetches the code (branch
`round2`) into `/opt/namma-space` each time it opens: from a git bundle uploaded next to the notebook
(`namma-space*.bundle`, the newest one wins; for code that is not on GitHub yet), otherwise from
https://github.com/TheCodeNotTakenT-T/namma-space.

## Use

1. Upload `notebooks/namma_space.py` to Molab, and choose a **GPU** runtime.
   - While the code is private, also upload `namma-space.bundle` next to it (`git bundle create namma-space.bundle round2`). The studio's first screen asks for it if it is missing, and Molab keeps it with the notebook.
   - From then on the notebook can be opened as an app (Molab's *Run as app*, or `/app` after its address). That view shows only the studio: no code and no Files panel.
   - A newer bundle can be uploaded at the bottom of the studio. While a build runs, the new code waits until the build has finished.
2. **01 Engine:**
   - **Connect Google Drive** opens Google's sign-in in a new tab. Paste the code Google shows into the studio and press **Connect** (`namma/drive_login.py`).
   - This is the same sign-in that Molab's Files panel (*Remote storage*, *Google Drive*) runs, and that way works too.
   - The engine then installs by itself (or press **Install now**): compiled builds saved on Drive by an earlier session are pulled first, then `molab_setup.sh` runs.
   - The status board at the top shows GPU, Drive and engine.
3. **02 Footage:** the Drive folder holding the videos, then **Find videos**. Videos are joined in file-name
   order; untick any to leave out. An absolute path (`/home/...`) means a folder on this machine instead.
4. **03 Build:** a Cloudflare API token pasted here is checked at once (read-only calls) and, with *Remember*,
   kept in `NammaSpaceBackups/_settings/` on Drive for later sessions. **Build** starts `python -m namma.driver`
   detached, with the notebook's Python (it holds the Drive login).
   It copies the videos (while the engine may still be installing), waits for the engine, creates the job
   (`/opt/namma-jobs/<first video>-<hash of all videos>`), restores anything already verified on Drive, starts
   the uploaders, runs the smoke test (first 20 s of the first video, tiny settings) and then the full job
   (`python -m namma run`, GPU venv), then, with a token, `namma.publish`: the space's own Cloudflare Pages
   project with the live-places function and its KV store. *Advanced settings* take a PPISP switch and JSON
   setting overrides.
5. **04 Your space:** the live link, the editor link (tag places there and press **Save**; visitors see them
   within a minute), **Put it online** when no token was given at build time, and the website as a zip.

If Molab stops, open the notebook again and connect Drive. The driver keeps the build in `NammaSpaceBackups/_settings/last-build.json`: the videos, name, settings, job id and job.json, and how the build ended.
- A build left "running" there is picked up by itself (`namma.driver --resume --automatic`), at most 3 times per build and within 48 hours.
- A running driver re-saves that record every 2 minutes, with its owner (machine:pid:start). A session that finds the record saved less than 10 minutes ago leaves the build alone and says it is being built elsewhere. It takes over only once the record has gone quiet.
- The heartbeat stops when another session's build takes the record over.
- Molab itself stops a notebook after 90 minutes idle and after 12 hours, so keep its tab open while it builds. When the job's keyframes are verified on Drive it restores the job and skips copying the
videos and the smoke test; otherwise it starts from the videos. Finished stages and the newest training checkpoint
come back from Drive either way, because the job id comes from the videos' content. Buttons under the route:
**Stop the build** (ends the driver and its stage process, and marks the build stopped so nothing picks it up),
**Carry on** (`--resume` after a stop or an error), and **Keep this result** when training scored under
`train.min_psnr` (creates `train/keep-low-score`, then carries on: only the later stages run).

## What setup does

`bash molab_setup.sh`, logs in `setup-logs/<time>/` (the studio shows its progress and offers the log archive
if it fails):

| Stage | Detail |
|---|---|
| preflight | Linux, `nvidia-smi`, driver CUDA ≥ 13.0, git/gcc/curl/flock, uv; CPU/RAM/disk |
| python | `uv venv --python 3.12` at `.venv`; exact `env/requirements.lock.txt` (Torch 2.11.0+cu130, NumPy 1.26.4, Open3D 0.19.0, pycolmap 4.2.1, PyAV, cuda-toolkit 13.0.2, nodejs-wheel 24.19.0, …) |
| cuda-environment | `CUDA_HOME` = the venv's `nvidia/cu13`; nvcc must equal Torch's CUDA; arch from this GPU; `MAX_JOBS` from CPUs/RAM |
| gsplat-source | gsplat at a pinned commit in `/opt/namma-src/gsplat` + `env/patches/gsplat-relocation-sign.patch` (sm_120 fix, upstream PR #1060) |
| ppisp-source | PPISP at a pinned commit in `/opt/namma-src/ppisp` (Apache-2.0; optional colour model, `train.ppisp`) |
| extensions | builds gsplat (required) and PPISP (optional), each reused when toolchain and sources match and cached in `/opt/namma-cache` |
| moge | MoGe (MoGe-3 and MoGe-2 models) + utils3d and LightGlue at pinned commits, `--no-deps` (keeps NumPy 1.26.4; kornia is in the lock file); FlexGEMM (MIT, Triton) for MoGe-3, optional: without it the priors use MoGe-2 |
| viewer | `npm ci` and `npm run build` in `viewer/` with the venv's Node.js (also installs wrangler, used to publish); skipped when this viewer source was already built |
| gpu-checks | `python -m namma check`: environment, torch_cuda, gsplat (render + backward, relocation kernel, depth→normal), ppisp (passes as not installed when absent), pipeline_imports (incl. pycolmap without CUDA), matching (ALIKED + LightGlue on a synthetic pair, which also caches their weights and the DINOv2 retrieval model; passes as unavailable when they cannot load, and the camera solve then uses SIFT), open3d_tsdf, website (Node.js, built viewer, walking-setup, packager and live-places tests) |

## Stages and what survives a Molab stop

Everything is uploaded with a checksum check and VERIFIED.json, to `NammaSpaceBackups/<job>/` on Drive:

| Stage | Work | Backed up |
|---|---|---|
| frames | sharp, overlapping keyframes from every video, at least 2 per second (PyAV + OpenCV), upright, HDR converted to ordinary colours, named `v01_…`, `v02_…` | frames + metrics |
| sfm | CPU SIFT features with a camera model per video (progress per 250 frames); matching with COLMAP's rule on the GPU whenever there is one, for walk neighbours and DINOv2 look-alikes (namma.matching), checked by COLMAP with fewer RANSAC trials (COLMAP's CPU matcher only without a GPU: on 10 Dec it passed 50 GB on a 7-minute video); ALIKED + LightGlue on the GPU when SIFT leaves frames unplaced (walks of 2,500+ frames try ALIKED first); global mapper refined by re-triangulation and bundle adjustment, incremental mapper for shorter walks (longer ones only when the global solve fails); gravity levelling, undistortion; reports how much of each video joined. A stop part-way keeps the database on this machine and the next run continues it (not on Drive: a lost machine starts the step again) | sparse models, undistorted images |
| priors | undistorts the original frames at `priors.image_long_side` (2880 px); MoGe-3 (else MoGe-2) metric depth + normals (stored at 960 px) aligned to the SfM points; scene scaled to metres (estimated) | metric model + per-frame scales (maps are recomputed) |
| train | gsplat MCMC: 1M Gaussians, L1+SSIM, 20 steps per training frame within 30k-80k; since 12 Dec depth (0.2 → 0.02) and normal (0.05) losses against the priors, a dense start from them, a needle penalty and floaters cleared within 25 cm of the walked path (no colour maps or pose refinement; each is a setting), frames read from disk as needed, checkpoints every 2,500 steps, PSNR/SSIM/LPIPS on held-out frames; a collapse rolls back to the best checkpoint, and if MCMC does not converge the stage retrains with classic 3DGS; more than 3,000 frames with cameras spanning more than 25 m train in parts, then merged and trained together; a room or hall is always one model | every checkpoint, the whole-space model, each finished part and the joint model, final model |
| mesh | TSDF fusion of rendered depth (Open3D 0.19; 2 cm grid and 8 cm surface band on the GPU, CPU fallback), depth priors fill faint walls, edge pixels left out, cleanup, ≤200k triangles, GLB | room.glb |
| export | `DOWNLOAD_THIS/result-<id>/` zip (parts ≤ 90 MiB) in the desktop importer's format | the files themselves |
| places | OWLv2 open-vocabulary detection on up to 300 frames, each find lifted to 3D with the frame's MoGe depth (or a ray on the collision mesh), kept when 3 frames agree, written as places (`namma/places.py`) | `places/` |
| site | the website: compressed splats, collision, automatic walking setup, empty places file, viewer, licences; a newer viewer remakes it | the site, and `site.zip` as a plain file |
| (publish) | not a stage: after a build with a Cloudflare token, the site goes online (`namma/publish.py`) | `publish.json`: address and editor link |

## Licences (commercial use)

gsplat (Apache-2.0), OWLv2 weights via transformers (Apache-2.0), pycolmap/COLMAP CPU path (BSD-3; GPU SIFT is never used), LightGlue code and weights
(Apache-2.0), ALIKED (BSD-3), kornia (Apache-2.0), DINOv2 weights via timm (Apache-2.0), MoGe-2 and MoGe-3 code and weights (MIT), FlexGEMM (MIT),
PyAV (BSD-3), OpenCV (Apache-2.0), Open3D (MIT), trimesh (MIT), PyTorch (BSD), Node.js via nodejs-wheel (MIT),
wrangler (MIT or Apache-2.0; a publishing tool, not part of the site). wrangler's local emulator pulls in sharp,
whose prebuilt libvips binaries are LGPL-3.0 (dynamically linked, unmodified, never shipped in a site).
The vocabulary tree used for loop detection is downloaded from COLMAP's release page; its licence is unstated
(set `sfm.loop_detection` false to avoid it). MoGe's weights are MIT-licensed, but they were trained partly on
research-only datasets; that is a general legal uncertainty, not a stated restriction.

## Publishing the compiled gsplat (so nobody has to compile it)

Compiling gsplat for the RTX PRO 6000 takes over an hour. After one setup has compiled it, every later setup
can download it instead, if it is published as a GitHub release asset:

1. After a setup that PASSED, the files `/opt/namma-cache/gsplat-<signature>.tar` and
   `gsplat-<signature>.tar.sha256` exist on Molab. They are also on Google Drive in
   `NammaSpaceBackups/_build-cache/` after a build starts. Download both.
2. On GitHub, in `TheCodeNotTakenT-T/namma-space`, create a release with the tag `gsplat-prebuilt`
   and attach both files unchanged (needs write access to the repository).
3. Every later setup looks for `https://github.com/TheCodeNotTakenT-T/namma-space/releases/download/gsplat-prebuilt/gsplat-<signature>.tar`,
   checks its SHA-256 and installs it in seconds. To use another repository, set `NAMMA_PREBUILT_BASE`.

The signature covers Python, PyTorch, CUDA compiler, gcc, GPU architecture, build flags and the gsplat
source, so a published build is only used where it is exactly valid; anything else compiles from the
pinned source. gsplat is Apache-2.0, so redistributing the build is allowed (its licence file is inside).
