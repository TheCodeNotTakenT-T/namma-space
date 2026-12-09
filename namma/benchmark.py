"""Calibration on a public benchmark scene with published scores. For testing only: never part of a submission.

    python -m namma benchmark --scene room --variant plain [--root /opt/namma-bench] [--steps N]
    HF_TOKEN=... python -m namma benchmark --scene dl3dv:5c3af581 --variant plain

Mip-NeRF 360 (Barron et al., CVPR 2022, Google Research) is the set nearly every Gaussian-splatting paper reports on.
One scene is fetched from the official 12.5 GB archive with HTTP range requests: only its half-resolution photos
(images_2, the standard resolution for the indoor scenes) and its COLMAP model, about 320 MB for room. It becomes a
job whose keyframes and cameras are the dataset's own (the frames and cameras stages are recorded as done), trained
with the standard protocol: every 8th photo held out, scored on the plain render. Published gsplat scores for the
same protocol are printed next to ours, so a pipeline that is sound lands near them and a gap is our own bug.

DL3DV-10K (Ling et al., CVPR 2024) scenes come from its gated Hugging Face sample (DL3DV/DL3DV-10K-Sample; terms
believed non-commercial, testing only): the curated frames at 960x540 (colmap/images_4) and the COLMAP model, about
270 MB, with a read token of an account that accepted the terms in HF_TOKEN (never printed or stored). The same
scene's video.mp4 through the whole pipeline then shows what our video front end (frame choice, camera solve,
resolution) costs against the dataset's own frames and cameras. Only DL3DV-140 averages are published.

Variants:
  plain  gsplat's MCMC recipe as published: SfM points only, no depth or normal priors, no colour maps or pose
         correction, no needle penalty or carving, 1M Gaussians, 30,000 steps;
  ours   our defaults (namma.config), only the protocol changed (held-out split, image size).
"""
import argparse
import io
import json
import os
import shutil
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

URL = "http://storage.googleapis.com/gresearch/refraw360/360_v2.zip"
# Held-out PSNR at the standard resolution: gsplat paper (arXiv 2409.06765) appendix, default strategy and MCMC with
# 3M Gaussians, and gsplat's benchmark page (30k steps). Every 8th photo held out.
PUBLISHED = {"room": (31.23, 32.40, 31.75), "kitchen": (31.37, 32.21, 31.54), "bonsai": (32.21, 33.13, 32.26),
             "counter": (29.01, 29.65, 29.19)}
DL3DV = "https://huggingface.co/datasets/DL3DV/DL3DV-10K-Sample"
DL3DV_API = "https://huggingface.co/api/datasets/DL3DV/DL3DV-10K-Sample/tree/main"
# DL3DV-140 benchmark (the DL3DV-10K paper), averages over its 140 scenes at 960P: no per-scene scores are published.
DL3DV_PUBLISHED = "DL3DV-140 averages (140 scenes at 960P, not this scene): 3DGS 29.82 dB, Zip-NeRF 31.22 dB"
PLAIN = {"steps_per_frame": 0, "steps": 30_000, "cap_max": 1_000_000, "max_splats": 1_000_000, "init": "sparse",
         "depth_lambda": 0.0, "depth_lambda_end": 0.0, "normal_lambda": 0.0, "appearance": False, "pose_opt": False,
         "erank_lambda": 0.0, "carve_radius": 0.0}


class RangeFile(io.RawIOBase):
    """A seekable read-only view of a file on a web server that honours byte ranges (zipfile needs only seek and read)."""

    def __init__(self, url):
        self.url, self.pos = url, 0
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60) as response:
            if response.headers.get("Accept-Ranges") != "bytes":
                raise RuntimeError(f"{url} does not serve byte ranges")
            self.size = int(response.headers["Content-Length"])

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = {0: offset, 1: self.pos + offset, 2: self.size + offset}[whence]
        return self.pos

    def readinto(self, buffer):
        if self.pos >= self.size or not len(buffer):
            return 0
        end = min(self.size, self.pos + len(buffer)) - 1
        for attempt in range(5):
            try:
                request = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-{end}"})
                with urllib.request.urlopen(request, timeout=120) as response:
                    data = response.read()
                break
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(2 * (attempt + 1))
        buffer[:len(data)] = data
        self.pos += len(data)
        return len(data)


def fetch(scene, root, url=URL, log=print):
    """The scene's images_2 photos and sparse/0 model under root/data/<scene> (kept for later runs)."""
    target = Path(root) / "data" / scene
    if (target / "FETCHED").exists():
        return target
    archive = zipfile.ZipFile(io.BufferedReader(RangeFile(url), buffer_size=4 << 20))
    wanted = [info for info in archive.infolist() if not info.is_dir()
              and (info.filename.startswith(f"{scene}/images_2/") or info.filename.startswith(f"{scene}/sparse/0/"))]
    if not wanted:
        raise RuntimeError(f"No scene {scene!r} in {url}")
    total = sum(info.file_size for info in wanted)
    log(f"benchmark: fetching {len(wanted)} files of {scene} ({total / 2**20:.0f} MB) from the archive")
    for info in wanted:
        dest = target / info.filename[len(scene) + 1:]
        dest.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as source, open(dest, "wb") as out:
            shutil.copyfileobj(source, out, 4 << 20)
    (target / "FETCHED").write_text(json.dumps({"url": url, "files": len(wanted), "bytes": total}))
    return target


def _hf_get(url, token, timeout=120):
    """One file or listing from Hugging Face with the read token; retried, and a clear error when access is refused."""
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                raise RuntimeError("Hugging Face refused the download: set HF_TOKEN to a read token of an account "
                                   "that accepted the DL3DV-10K-Sample terms") from None
            if error.code == 404 or attempt == 4:
                raise
        except OSError:
            if attempt == 4:
                raise
        time.sleep(2 * (attempt + 1))


def fetch_dl3dv(scene, root, token, log=print, get=_hf_get):
    """A DL3DV sample scene (its hash or a prefix): the 960x540 frames as root/data/dl3dv-<hash8>/photos and the
    COLMAP model as sparse/0 (kept for later runs). A scene already fetched under root needs no token."""
    if len(scene) >= 8 and (Path(root) / "data" / f"dl3dv-{scene[:8]}" / "FETCHED").exists():
        return Path(root) / "data" / f"dl3dv-{scene[:8]}"
    listed = [entry["path"] for entry in json.loads(get(DL3DV_API, token)) if entry["type"] == "directory"]
    full = [path for path in listed if path.startswith(scene)]
    if len(full) != 1:
        raise RuntimeError(f"{scene!r} names {len(full)} of the sample's scenes: {', '.join(p[:8] for p in listed)}")
    full = full[0]
    target = Path(root) / "data" / f"dl3dv-{full[:8]}"
    if (target / "FETCHED").exists():
        return target
    frames = [entry for entry in json.loads(get(f"{DL3DV_API}/{full}/colmap/images_4", token)) if entry["type"] == "file"]
    model = [f"{full}/colmap/colmap/sparse/0/{name}" for name in ("cameras.bin", "images.bin", "points3D.bin")]
    wanted = [(entry["path"], target / "photos" / Path(entry["path"]).name) for entry in frames]
    wanted += [(path, target / "sparse" / "0" / Path(path).name) for path in model]
    log(f"benchmark: fetching {len(frames)} frames of DL3DV {full[:8]} "
        f"({sum(entry.get('size', 0) for entry in frames) / 2**20:.0f} MB) and its COLMAP model")
    for k, (path, dest) in enumerate(wanted, 1):
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        part.write_bytes(get(f"{DL3DV}/resolve/main/{path}", token))
        part.replace(dest)
        if k % 50 == 0:
            log(f"benchmark: {k} of {len(wanted)} files")
    (target / "FETCHED").write_text(json.dumps({"source": f"{DL3DV}/tree/main/{full}", "files": len(wanted)}))
    return target


def apply_sets(overrides, items):
    """--set section.key=value items on top of overrides; values are read as JSON (numbers, true/false) or text."""
    for item in items:
        key, _, value = item.partition("=")
        section, _, name = key.partition(".")
        if not (section and name and _):
            raise ValueError(f"--set wants section.key=value, got {item!r}")
        try:
            value = json.loads(value)
        except ValueError:
            pass
        overrides = _merge(overrides, {section: {name: value}})
    return overrides


def _merge(base, extra):
    out = {section: dict(values) for section, values in base.items()}
    for section, values in extra.items():
        out.setdefault(section, {}).update(values)
    return out


def import_scene(data, root, scene, variant, overrides=None):
    """A job made from the dataset's photos and COLMAP model, its frames and cameras stages recorded as done."""
    import pycolmap
    from PIL import Image
    from namma.config import Config
    from namma.pipeline import SECTIONS, create_job
    from namma.workspace import Workspace
    photos = Path(data) / "images_2"  # Mip-NeRF 360; a DL3DV scene keeps its 960x540 frames in photos/
    photos = photos if photos.exists() else Path(data) / "photos"
    names = sorted(p.name for p in photos.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    with Image.open(photos / names[0]) as first:
        width, height = first.size
    settings = _merge({"train": PLAIN} if variant == "plain" else {},
                      {"train": {"test_every": 8}, "priors": {"image_long_side": max(width, height)}})
    settings = _merge(settings, overrides or {})
    job_id = f"bench-{scene}-{variant}"
    job_dir = Path(root) / "jobs" / job_id
    create_job(job_dir, job_id, f"{scene} ({variant})", [], overrides=settings)
    ws = Workspace(job_dir)
    frames = ws.frames / "images"
    shutil.rmtree(frames, ignore_errors=True)
    frames.mkdir(parents=True)
    for name in names:  # a hard link costs no space (a copy where links are not possible)
        try:
            os.link(photos / name, frames / name)
        except OSError:
            shutil.copy2(photos / name, frames / name)
    (ws.frames / "frame_metrics.csv").write_text("name\n" + "".join(f"{n}\n" for n in names))
    rec = pycolmap.Reconstruction(str(Path(data) / "sparse" / "0"))
    factors = {}
    for camera_id, camera in rec.cameras.items():  # the model is for the full-size photos
        factors[camera_id] = (width / camera.width, height / camera.height)
        camera.rescale(width, height)
    # Its keypoints too: the depth-scale fit (namma.priors) reads them at the camera's size. Until 7 Dec 15:30 they
    # stayed at the full size, so the priors were fitted at the wrong pixels: 125 of room's 311 frames got a scale
    # (2x off), none of a DL3DV scene's (4x off, priors disabled).
    for image in rec.images.values():
        fx, fy = factors[image.camera_id]
        if (fx, fy) != (1.0, 1.0):
            for point in image.points2D:
                point.xy = point.xy * [fx, fy]
    sparse = ws.sfm / "sparse"
    shutil.rmtree(sparse, ignore_errors=True)
    sparse.mkdir(parents=True)
    rec.write(str(sparse))
    marker = ws.sfm / "keypoints-rescaled"
    if not marker.exists() and ws.receipt("priors"):  # a job imported before the fix: its priors and training go
        ws.invalidate_from("priors")
        if ws.train.exists():
            ws.train.rename(ws.root / f"train-before-keypoint-fix-{int(time.time())}")
    marker.touch()
    for folder in ("undistorted/sparse", "undistorted/images"):  # what the cameras stage lists; nothing later reads them
        (ws.sfm / folder).mkdir(parents=True, exist_ok=True)
    cfg = Config.from_dict(ws.job["config"], stored=True)
    started = time.time()
    ws.finish("frames", cfg.stage_hash(*SECTIONS["frames"]), [frames, ws.frames / "frame_metrics.csv"],
              {"selected": len(names), "source": "benchmark photos"}, started)
    ws.finish("sfm", cfg.stage_hash(*SECTIONS["sfm"]),
              [sparse, ws.sfm / "undistorted" / "sparse", ws.sfm / "undistorted" / "images"],
              {"registered": len([i for i in rec.images.values() if i.has_pose]), "total": len(names),
               "source": "benchmark COLMAP model"}, started)
    return ws


def report(ws, scene, variant):
    metrics = (ws.receipt("train") or {}).get("metrics", {})
    default, mcmc, page = PUBLISHED.get(scene, (None, None, None))
    lines = [f"benchmark {scene} ({variant}): held-out PSNR {metrics.get('psnr', float('nan')):.2f} dB, "
             f"SSIM {metrics.get('ssim', float('nan')):.3f}, LPIPS {metrics.get('lpips', float('nan')):.3f} "
             f"over {metrics.get('views')} photos, {metrics.get('gaussians', 0):,} Gaussians, {metrics.get('minutes')} min"]
    if default:
        lines.append(f"published gsplat on {scene}: {default} dB (default strategy), {mcmc} dB (MCMC, 3M Gaussians), "
                     f"{page} dB (gsplat benchmark page)")
    if scene.startswith("dl3dv-"):
        lines.append(DL3DV_PUBLISHED)
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m namma benchmark")
    parser.add_argument("--scene", default="room", help="a Mip-NeRF 360 scene (room, kitchen, bonsai, counter, ...) or "
                                                        "dl3dv:<hash or prefix> from the DL3DV sample (needs HF_TOKEN)")
    parser.add_argument("--variant", choices=("plain", "ours"), default="plain")
    parser.add_argument("--root", default="/opt/namma-bench")
    parser.add_argument("--steps", type=int, help="fewer steps for a quick check (scores then sit below the published ones)")
    parser.add_argument("--settings", help="JSON overrides on top of the variant")
    parser.add_argument("--set", action="append", default=[], metavar="SECTION.KEY=VALUE",
                        help="one override without JSON quoting, e.g. --set train.appearance=false (repeatable)")
    args = parser.parse_args(argv)
    from namma import pipeline
    if args.scene.startswith("dl3dv:"):
        data = fetch_dl3dv(args.scene.split(":", 1)[1], args.root, os.environ.pop("HF_TOKEN", "").strip())
    else:
        data = fetch(args.scene, args.root)
    scene = data.name
    overrides = apply_sets(json.loads(args.settings) if args.settings else {}, args.set)
    if args.steps:
        overrides = _merge(overrides, {"train": {"steps_per_frame": 0, "steps": args.steps}})
    ws = import_scene(data, args.root, scene, args.variant, overrides)
    code = pipeline.run(ws.root, until="train")
    print(report(ws, scene, args.variant), flush=True)
    return code
