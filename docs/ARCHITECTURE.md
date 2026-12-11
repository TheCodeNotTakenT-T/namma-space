# How Namma Space works: data flow

This page follows the data from a phone video to a shared link, then shows what happens inside each part. The
diagrams are Mermaid, so GitHub draws them; each one has a short table or list underneath naming the real files
and modules.

- [1. The whole system](#1-the-whole-system)
- [2. Inside one build: the eight stages](#2-inside-one-build-the-eight-stages)
- [Places found automatically](#places-found-automatically)
- [3. Surviving a lost session](#3-surviving-a-lost-session)
- [4. In the visitor's browser](#4-in-the-visitors-browser)
- [5. Places saved live](#5-places-saved-live)
- [6. Where every file lives](#6-where-every-file-lives)

## 1. The whole system

```mermaid
flowchart LR
    cam["Phone or DSLR video<br/>(one or several clips,<br/>filmed per docs/CAPTURE_SOP.md)"]
    check["capture-check<br/>(laptop, before uploading)"]
    drive[("Google Drive<br/>footage folder")]
    subgraph molab["molab notebook: free cloud GPU"]
        studio["Namma Space Studio<br/>notebooks/namma_space.py"]
        driver["namma.driver<br/>(one build, detached)"]
        pipe["namma run<br/>7 stages in the GPU venv"]
    end
    subgraph own["Any Linux GPU machine"]
        bs["build_space.sh"]
        local["namma.local"]
    end
    backups[("Google Drive<br/>NammaSpaceBackups/<br/>verified copies of every stage")]
    cf["Cloudflare Pages<br/>(free plan): the space's own site<br/>+ Pages Function + KV"]
    visitor["Visitor's browser:<br/>walk, search, routes, AR"]
    editor["Editor link<br/>(private key after #)"]

    cam --> check --> drive --> studio --> driver --> pipe
    cam -.-> bs --> local --> pipe
    pipe <--> backups
    driver -- "namma.publish<br/>(wrangler)" --> cf
    local -- "with CLOUDFLARE_API_TOKEN" --> cf
    local -- "otherwise" --> zip["spaces/&lt;job&gt;/site.zip<br/>(any static host)"]
    cf --> visitor
    editor -- "Save places" --> cf
```

There are two ways in, and both run the same pipeline:

| Route | Who it is for | What runs |
| --- | --- | --- |
| **Studio on molab** | anyone with a Google account and no GPU | `notebooks/namma_space.py` → `namma.driver` → `python -m namma run` → `namma.publish` |
| **One command** | a Linux machine with an NVIDIA GPU (the organisers' machines, a lab PC, WSL2) | `build_space.sh` → `molab_setup.sh` (first time) → `namma.local` → `python -m namma run` |

The pipeline itself (`namma/pipeline.py`) knows nothing about molab, Drive or Cloudflare. It reads `job.json`
and a videos folder, and writes one job folder.

## 2. Inside one build: the eight stages

```mermaid
flowchart TB
    v["input/v01_*.mp4, v02_*.mp4 …<br/>(job copies, deleted after frames)"]
    f["<b>frames</b> · namma/frames.py<br/>sharp keyframes, ≥ 2 per second,<br/>upright, HDR → SDR"]
    s["<b>sfm</b> · namma/sfm.py + matching.py<br/>SIFT (ALIKED + LightGlue rescue),<br/>matched on the GPU, GLOMAP + refinement"]
    p["<b>priors</b> · namma/priors.py<br/>undistort at 2880 px,<br/>Depth Anything V2 depth + normals,<br/>metric scale from the phone height"]
    t["<b>train</b> · namma/trainer.py<br/>gsplat MCMC, 1M Gaussians,<br/>30k-80k steps, held-out scores"]
    m["<b>mesh</b> · namma/mesh.py<br/>TSDF of rendered depth → collision,<br/>walkway kept clear under the filmed path"]
    e["<b>export</b> · namma/export.py<br/>DOWNLOAD_THIS/result-&lt;id&gt;/"]
    pl["<b>places</b> · namma/places.py<br/>OWLv2 open-vocabulary detection,<br/>lifted to 3D, agreed across views"]
    w["<b>site</b> · namma/site.py<br/>compress splats, find floor + entrance,<br/>package the viewer"]

    v --> f -->|"frames/images/*.jpg<br/>frame_metrics.csv"| s
    s -->|"sfm/database.db, sparse/0<br/>undistorted cameras"| p
    p -->|"dataset/images (2880 px)<br/>priors/ depth + normal maps,<br/>dataset/priors_scales.json"| t
    t -->|"train/ckpt/ checkpoints, splats .ply<br/>metrics: PSNR / SSIM / LPIPS"| m
    m -->|"mesh/room.glb<br/>(≤ 200k triangles)"| e
    e --> pl
    pl -->|"places/venue.json<br/>(doors, boards, stairs, water…)"| w
    w -->|"site/ + site.zip:<br/>scene/preview.spz, collision,<br/>walking setup, venue.json, viewer"| out(["publish"])
```

### Places found automatically

```mermaid
flowchart LR
    K["keyframes<br/>(up to 300, along the walk)"] --> O["OWLv2 detector<br/>fixed indoor vocabulary:<br/>door, exit sign, whiteboard,<br/>screen, stairs, lift, toilet,<br/>water cooler, extinguisher…"]
    O -->|"box + class + score ≥ 0.3"| L["lift to 3D:<br/>ray through the box centre<br/>× metric depth prior<br/>(or the collision mesh)"]
    L --> G["group per class<br/>within 0.5-1.5 m"]
    G -->|"seen in ≥ 3 frames"| C["choose:<br/>drop crowded rows (benches),<br/>merge same kind, same spot,<br/>name in walk order"]
    C --> V["places/venue.json<br/>search, labels, routes, AR"]
    V --> E["editor link:<br/>rename, move, delete,<br/>add more by hand"]
```

- **Detection:** OWLv2 (`google/owlv2-base-patch16-ensemble`, Apache-2.0) is an open-vocabulary detector: it is given
  phrases ("a door", "a fire extinguisher") instead of a fixed class list, so the vocabulary (`namma/places.py`
  `VOCABULARY`) maps straight onto the viewer's place kinds (`viewer/src/venue.js` `CATEGORIES`).
- **Placement:** the 3D point is the box centre at the depth prior's value there (Depth Anything V2, fitted to the camera solve); that depth is metric and aligned
  to the camera solve, so places land on the real surface. A frame without depth uses the first hit of the ray on
  the collision mesh, the same surface a person clicks when tagging by hand.
- **Agreement:** a place must be seen in at least 3 different frames (`places.min_views`), so a one-frame false
  alarm never becomes a place. Classes that come in rows (chairs, benches, desks) are kept only when there are
  three or fewer.
- **Labelling:** names come from the class ("Door 1", "Door 2" in the order the walk passes them); each place also
  gets its class's other phrases as search aliases, and a note saying it was found automatically.
- **Failure:** the stage never fails a build: without the detector the site simply has no automatic places.

Rules every stage follows (`namma/workspace.py`, `namma/pipeline.py`):

- **Receipts:** a stage that finishes writes a receipt with the hash of the settings it used and the list of
  its outputs. A rerun skips every stage whose receipt matches the current settings and whose outputs exist, so
  running the same command again after a stop carries on from where it stopped.
- **Settings are frozen per job:** `job.json` keeps the settings the job was created with. Changing a default in
  `namma/config.py` only affects new jobs.
- **A newer viewer only remakes the website:** the site stage's hash includes the built viewer's identity
  (`site.viewer_build()`), so a viewer change reruns `site` and nothing else (seconds, not hours).
- **Safety nets in `train`:**
  - held-out PSNR under 16 dB stops the build before meshing (a person can still keep the result);
  - a training collapse rolls back to the best checkpoint;
  - if MCMC does not converge at all, the stage trains again with classic 3DGS densification.
- **Memory:** frames are read from disk as training needs them, and SIFT is matched on the GPU whenever there is
  one. On 10 Dec, COLMAP's CPU matcher used more than 50 GB on a 7-minute video, and molab reclaimed the machine
  three times; the GPU path stays around 5 GB.

## 3. Surviving a lost session

molab machines vanish: after 90 idle minutes, after 12 hours, or when memory runs out. Everything below exists so
that a build survives that without a person babysitting it.

```mermaid
sequenceDiagram
    participant S as Studio (notebook)
    participant D as namma.driver
    participant U as uploader (namma.backup)
    participant G as Google Drive
    participant P as namma run (stages)
    S->>D: Build (videos, title, settings)
    D->>G: _settings/last-build.json = this build, "running"
    loop every 2 minutes
        D->>G: heartbeat (owner = machine:pid:start)
    end
    D->>P: smoke test (first 20 s, tiny settings), then the full job
    P-->>U: each finished stage and every 2,500-step checkpoint
    U->>G: copy, check SHA-256, write VERIFIED.json
    Note over S,P: the machine is reclaimed here
    S->>G: new session: read last-build.json
    S->>D: --resume --automatic (record quiet for 10 minutes)
    D->>G: restore verified stages and the newest checkpoint
    D->>P: carry on: finished stages are skipped, training resumes
    D->>G: "finished"
```

- The job id is a hash of the videos' content, so a resumed build finds its own backups.
- When the keyframes are already on Drive, a resume skips copying the videos and the smoke test.
- An automatic resume happens at most 3 times per build, and only within 48 hours.
- `scripts/molab_recover.sh` does the same with nobody at the studio: code, Drive login, GPU environment, then
  `namma.driver --resume`.

## 4. In the visitor's browser

```mermaid
flowchart LR
    subgraph files["Static files of the site"]
        spz["scene/preview.spz<br/>(compressed splats)"]
        col["collision mesh"]
        setup["walking setup:<br/>floor, scale, entrance, eye height"]
        venue["venue.json<br/>(places, zones, levels)"]
    end
    kv[("Workers KV:<br/>places saved live")]
    fn["Pages Function<br/>functions/scene/venue.json.js"]

    spz --> render["Splat renderer<br/>(Aholo / three.js)"]
    col --> bvh["BVH<br/>src/bvh.js: picking, sight lines"]
    col --> nav["Navigation mesh<br/>src/navigation.js (recast)"]
    setup --> walk["Walking camera<br/>(WASD, stick, gravity)"]
    kv --> fn --> places["Places<br/>src/venue.js, spatial-index.js"]
    venue --> places
    places --> search["Search<br/>src/search.js"]
    search --> route["Route + steps<br/>src/route.js, tour.js"]
    nav --> route
    route --> ui["Labels, floor arrows, radar,<br/>map, bird's-eye view<br/>aholo/wayfinding/"]
    route --> ar["AR directions<br/>aholo/wayfinding/ar.js + src/ar-guide.js"]
    bvh --> ui
    render --> ui
    walk --> render
```

- **Places:** the site asks the Pages Function for live places first, and falls back to the `venue.json` shipped
  with the site.
- **AR has two modes**, chosen by what the phone can do (`?ar=xr` or `?ar=sensor` forces one):
  - **True AR** (WebXR `immersive-ar`, ARCore phones): chevrons are laid on the real floor.
  - **Camera AR** (any phone with a camera and motion sensors, iPhones included): the camera fills the screen, a
    compass arrow points the way, and steps are counted.
- **Phones** start at Auto resolution, and the 3D scene is not drawn while AR is open: drawing both froze a phone
  on 10 Dec.

## 5. Places saved live

```mermaid
sequenceDiagram
    participant E as Editor (browser, key after #)
    participant F as Pages Function
    participant K as Workers KV
    participant V as Visitor
    E->>F: PUT venue.json (Authorization: Bearer key)
    F->>F: SHA-256(key) == stored hash?
    F->>K: save places
    V->>F: GET scene/venue.json
    F->>K: read
    F-->>V: places (within a minute)
```

- The key stays in the browser, after `#`, so it is never sent in a request URL or written to a server log. The
  site stores only its SHA-256.
- A rebuild publishes to the same address with the same key (`publish.json` is kept with the job's backups), so
  places survive retraining.

## 6. Where every file lives

| Where | What |
| --- | --- |
| `/opt/namma-space` (molab) or this folder | the code; `.venv` is the GPU environment from `molab_setup.sh` |
| `/opt/namma-jobs/<job>/` or `spaces/<job>/` | one job: `job.json`, `status.json`, `input/`, `frames/`, `sfm/`, `dataset/`, `priors/`, `train/`, `mesh/`, `places/` (found places and what each was seen in), `export/` (DOWNLOAD_THIS), `site/`, `site.zip`, `stages/` (receipts), `logs/`, `outbox/` (waiting for Drive) |
| Drive `NammaSpaceBackups/<job>/` | verified copies of each stage, numbered entries with `VERIFIED.json`, plus `publish.json` |
| Drive `NammaSpaceBackups/_settings/` | `last-build.json` (the build to resume), the remembered Cloudflare token |
| Drive `NammaSpaceBackups/_build-cache/` | compiled gsplat, so the next session's setup skips the hour of compiling |
| Cloudflare | one Pages project per space, `<name>.pages.dev`, and its KV namespace for places |
