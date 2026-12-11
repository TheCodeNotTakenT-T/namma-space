# Operating guide

How to take a building from footage to a live link, and what to do when something goes wrong. Read
[ARCHITECTURE.md](ARCHITECTURE.md) first if you want to know how the parts fit; this page is about using them.

- [1. What you need](#1-what-you-need)
- [2. Film](#2-film)
- [3. Build with the studio on molab](#3-build-with-the-studio-on-molab)
- [4. Build with one command on a GPU machine](#4-build-with-one-command-on-a-gpu-machine)
- [5. After the build](#5-after-the-build)
- [6. Rebuild, retune, republish](#6-rebuild-retune-republish)
- [7. When something goes wrong](#7-when-something-goes-wrong)
- [8. Working on the code](#8-working-on-the-code)
- [9. How long things take](#9-how-long-things-take)

## 1. What you need

| For | You need | Cost |
| --- | --- | --- |
| filming | a phone (1080p 30 fps; a gimbal helps) | – |
| the studio route | a Google account (Drive holds the videos and every backup) and a [molab](https://molab.marimo.io) account with a GPU machine | free |
| the one-command route | Linux or WSL2, an NVIDIA GPU with a driver for CUDA 13.0, ~100 GB free disk, internet for the first setup | your machine |
| the live link | a Cloudflare account and an API token with *Account › Cloudflare Pages › Edit*, *Account › Workers KV Storage › Edit* and *Account › Account Settings › Read* | free plan |

Without a Cloudflare token you still get the website as `site.zip`, which any static host can serve; places
are then edited in the browser and exported as `venue.json`.

## 2. Film

The capture decides the result more than any setting. [CAPTURE_SOP.md](CAPTURE_SOP.md) is the full procedure.
The rules that matter most:

1. **Lock exposure and focus** (press and hold on the screen), HDR video off, main lens, 1080p 30 fps.
2. **Walk slowly at eye level**, the phone steady, and turn slowly: about one step a second.
3. **Close the loop:** end where you started, and pause in doorways.
4. Film rooms, then the passages between them; give plain corridors something textured in view.
5. Ceiling fans off, people out of the shot, curtains drawn on moving sunlight.
6. Each video under 4 GB (about 30 minutes at 1080p). Several videos join into one space when each starts where the previous one ended.
7. **Test one room first.** A 7-minute room filmed this way scored 30.2 dB; the same rooms filmed fast in the evening scored 17.9.

Before uploading, `python -m namma capture-check <folder>` on a laptop flags blurry, too-fast, badly exposed or
unjoined clips while you can still film again.

## 3. Build with the studio on molab

**Start.** On molab: *Import notebook* → *From GitHub* → paste
`https://github.com/TheCodeNotTakenT-T/namma-space/blob/round2/notebooks/namma_space.py` → *Download*. In the new
notebook open the compute menu (top right, "4 CPU · 32 GiB"), pick the RTX Pro 6000 GPU and *Apply and restart*.
If the cells stay grey, reload the page once. The notebook's first cell clones this repository's `round2` branch into
`/opt/namma-space` (a `namma-space.bundle` uploaded next to the notebook wins, for code not on GitHub yet).
**Use the studio as an app:** *Run as app* in the notebook's menu, or add `/app` to its address
(`https://molab.marimo.io/notebooks/<id>/app`). The app view shows the studio alone and its buttons work reliably;
in the code editor some buttons do nothing. **Keep the studio open in one browser tab only:** a second tab on the
same notebook makes the first one read-only, and molab answers clicks there with "Failed update value".

**01 Engine.**
- Press **Connect Google Drive**, sign in in the tab that opens, paste the code Google shows, press **Connect**.
- The engine (`molab_setup.sh`) then installs by itself. The status board shows GPU, Drive and engine; the engine
  is ready when it says so.
- If it fails, the studio offers the setup logs as a download.

**02 Footage.**
- Type the Drive folder that holds the videos (e.g. `NammaVideos/library`), press **Find videos**.
- The videos are joined in file-name order; untick any to leave out.
- Name the space; the name becomes the live address (`library.pages.dev`, or `library-<hash>` if taken).

**03 Build.**
- Paste the Cloudflare token once; it is checked straight away. *Remember* keeps it in
  `NammaSpaceBackups/_settings/` on your Drive.
- *Advanced settings* take JSON overrides (section 6); leave them empty normally.
- **Build the space.** A route shows each stage with live numbers and training previews: frames, cameras,
  depth, splats, collision, website.
- **Keep the tab open:** molab stops a notebook after 90 idle minutes.
- Buttons under the route:
  - **Stop the build** ends it and marks it stopped, so nothing resumes it.
  - **Carry on** continues a stopped or failed build.
  - **Keep this result** finishes a build whose training scored under 16 dB, after you have looked at the preview.

**04 Your space.**
- The **live link** to share.
- The private **editor link**; keep it to yourself, since anyone with it can change the places.
- **Put it online** if there was no token at build time.
- The website as one zip.

**If molab stopped while building:** open the notebook again (or a duplicate of it, see section 7) and
connect Drive. The studio finds the remembered build and carries on. Finished stages come back from Drive, and
training resumes from its last checkpoint.

## 4. Build with one command on a GPU machine

```bash
git clone -b round2 https://github.com/TheCodeNotTakenT-T/namma-space.git && cd namma-space
bash build_space.sh ~/videos/library --title "Library"            # a folder: videos in name order
bash build_space.sh 01_entrance.mp4 02_hall.mp4 --title "Library"  # or the files in walking order
```

- **First run:** installs the environment (`molab_setup.sh`), which compiles gsplat for your GPU: 20-60 minutes.
  Without root it keeps everything inside this folder. `--setup` reinstalls. It compiles with at most 4 parallel
  jobs (each can take several GB of memory); on a big machine `MAX_JOBS=16 bash build_space.sh ...` is faster.
- **The build:**
  - a smoke test on the first 20 seconds (`--no-smoke` skips it), then every stage;
  - a status line per stage and about once a minute while training, with the time left;
  - logs in `build-logs/` and `spaces/<job>/logs/`.
- **Stopped?** Run the same command again: it carries on.
- **Result:** `spaces/<job>/site` and `site.zip`; the last lines give the scores, the walkable area and how to
  open the site locally.
- **Online:** `export CLOUDFLARE_API_TOKEN=...` before the command, and the output ends with the live and editor
  links. Or publish later: `CLOUDFLARE_API_TOKEN=... .venv/bin/python -m namma.publish --job spaces/<job>`.

## 5. After the build

1. **Read the scores:** `.venv/bin/python -m namma.diagnose --job <job>` prints what every stage learned on one page:
   - frames per video and how many got camera poses;
   - lens and field of view, and depth scale;
   - held-out PSNR / SSIM / LPIPS;
   - collision area, eye height and safety-net notes.
2. **Rough guide for held-out PSNR:** 30+ excellent, 25-30 good, 20-25 usable but soft in places, under 20 look
   hard at the capture.
3. **Walk it** in a desktop browser before sharing:
   - does it open at a sensible spot and height;
   - can you walk through doorways;
   - are walls solid?
4. **Check the places found automatically:** the build already labelled what it recognised (doors, boards, stairs,
   washrooms, water, extinguishers...), each seen in at least 3 frames. In the editor, rename them ("Door 2" →
   "Room 204"), move or delete them; `places/detections.json` in the job says which frame saw each one best.
5. **Tag places:**
   - editor link → **Tag places** → click a spot (place) or the corners of an area (zone) → name it → **Save**;
   - visitors see the places within a minute;
   - places drive search, routes and the AR sheet's list of destinations.
6. **Try it on a phone:** the yellow **AR** button opens a sheet that says what this phone can do (True AR, Camera
   AR, or "open on your phone"), lists the places nearest first, and starts directions.

## 6. Rebuild, retune, republish

- **Same videos, different settings:** pass *Advanced settings* / `--settings`. Only stages whose settings
  changed run again; for example, a different number of training steps redoes training, mesh and site.
- **Settings worth knowing** (all in `namma/config.py`, with the measurement behind each):

  | Setting | Use when |
  | --- | --- |
  | `{"train": {"max_steps": 80000, "steps_per_frame": 20}}` | long walks (the default already scales with frames) |
  | `{"train": {"strategy": "default"}}` | classic 3DGS; the build switches to it by itself if MCMC does not converge |
  | `{"train": {"appearance": true}}` | footage whose brightness jumps (exposure was not locked) |
  | `{"sfm": {"features": "aliked"}}` | plain walls or long corridors where SIFT leaves frames unplaced |
  | `{"frames": {"start_s": 5, "end_s": 300}}` | trim a single video |
  | `{"places": {"enabled": false}}` | no automatic places (`places.threshold`, `min_views` tune how strict it is) |
  | `{"mesh": {"path_corridor": 0.5}}` | a narrow passage that should be walkable |

- **New viewer, same model:** rebuilding a finished job reruns only the `site` stage (seconds), because the site's
  hash includes the built viewer. Then publish again: the same address and editor key are reused, so places stay.
- **Compare settings properly:** `notebooks/quality_experiment.py` (or `python -m namma.experiment`) retrains a
  finished space under several settings on the same frames and camera solve, and shows held-out photos side by
  side. Change one thing at a time: a run that bundled eight changes collapsed and cost a night.

## 7. When something goes wrong

| What you see | What it means | What to do |
| --- | --- | --- |
| The molab notebook page is grey, "Kernel not found", "Something went wrong", cells stay *queued* | molab's page or session is stuck | Reload once ("Try again", then "Take over" if asked). If it keeps happening, **Duplicate** the notebook from *Your notebooks* (⋯ menu) and use the copy. Then shut the old one down (⋯ → Shutdown) so two machines don't compete. |
| "Failed update value", or a button that does nothing | the same notebook is open in two tabs (or in the editor and the app view at once) | Close the other tabs and reload the app view (`…/app`). If the numbers simply stop moving (a tab left in the background), reload: the build itself carries on. |
| The machine is reclaimed while the engine installs ("5 of 9", extensions) | molab reclaims sandboxes that compile gsplat from source (11 Dec: four times in a row, with 20 and with 4 compile jobs; cause not found) | Connect Google Drive first: a compiled build saved there by an earlier session is restored in seconds and nothing compiles. A fresh Google account has none yet: publish the compiled build as the `gsplat-prebuilt` release (docs/MOLAB_SETUP.md, last section), then every setup downloads it. |
| A fresh session, `/opt` empty | molab reclaimed the machine | Open the notebook, connect Drive: the remembered build resumes. With nobody at the studio, `scripts/molab_recover.sh` does the same. |
| The machine is reclaimed during the cameras stage | memory: COLMAP's CPU matcher on a GPU-less path | Make sure `sfm.sift_matcher` is `"auto"` or `"gpu"` (the default since 10 Dec). |
| "Smoke test failed, full run not started" | the first 20 s could not get through the pipeline | Read `logs/` of the `-smoke` job; usually a broken or HDR video, or the engine not ready. |
| "Video too large" | one video over the size limit | Split or re-export it at 1080p. |
| Only part of the space got cameras / a video "did not join" | the clips do not overlap or a stretch has no texture | Re-film a joining stretch, or try `{"sfm": {"features": "aliked"}}`. |
| Training stopped under 16 dB | the capture is too weak for a good model | Look at the preview; **Keep this result** to finish anyway, or re-film. |
| Walking: eye in the ceiling, stuck in the floor, or a tiny walkable area | the floor estimate was fooled (shiny floors, stacked layers) | Rebuild with the current code; the walkway under the filmed path is cleared and the eye height comes from how high the phone was held. |
| The live site shows an error such as "Invalid saved eye height" | a site packaged with an older viewer | Rebuild (only `site` runs) and publish again. |
| The site is black in a headless or remote browser | no GPU in that browser | Open it in a normal desktop browser. |
| Publishing failed | token permissions or a name clash | The space is built; fix the token and press **Put it online** (or run `namma.publish`). |

Always open the published link and walk a few steps before telling anyone it works; checking the data files has
missed a viewer error before.

## 8. Working on the code

- **Branches:**
  - `round2` is the working branch and the one the studio and `build_space.sh` use;
  - the tag `round2-submission` is exactly what was submitted for Round 2;
  - `main` holds an older merge and is not used.
- **Tests:**
  - `cd viewer && npm test` runs 77 tests;
  - `python tests/run_local_pipeline.py ...` and the `tests/test_*.py` files run without a GPU (see the README);
  - CI runs the viewer tests, the build and a lint on every push.
- **Code not on GitHub yet, on molab:**
  - `git bundle create namma-space.bundle round2`;
  - upload it next to the notebook (or at the bottom of the studio); the newest bundle wins over GitHub;
  - a running build keeps its code until it finishes.
- **Where to change what:**

  | To change | Look in |
  | --- | --- |
  | what the studio shows | `namma/studio.py` (HTML strings), `notebooks/namma_space.py` (cells) |
  | how a build starts, resumes, backs up | `namma/driver.py`, `namma/resume.py`, `namma/backup.py` |
  | a stage | `namma/<stage>.py`; its settings in `namma/config.py` |
  | the viewer | `viewer/aholo/` (app, wayfinding UI, AR) and `viewer/src/` (venue, search, navigation, routes, AR maths) |
  | how the site is packaged | `namma/site.py`, `viewer/scripts/` |

- **New settings:** add the field to its dataclass in `namma/config.py`. If old jobs should not rerun because of
  it, add its old value to `LATER_DEFAULTS`.

## 9. How long things take

Measured on molab's RTX PRO 6000 (4 CPU cores, 32 GB), with the defaults of 10 Dec:

| Footage | Frames | Cameras | Training | Total |
| --- | --- | --- | --- | --- |
| 7-min phone video, one room | ~830 keyframes | GPU matching, ~15 min | 30k steps | ~1.5 h |
| 4:47 DSLR classroom (Round 1 timings) | 613 | 32 min (CPU matcher then) | 14 min | ~1 h |
| 33-min phone walk, several rooms | 3,969 | 6.5 h (two solves; now ALIKED first) | 80k steps | ~10 h |

Add about 10 minutes for the smoke test, and 10-60 minutes for the engine setup on a fresh machine.
