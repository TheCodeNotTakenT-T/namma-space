"""What each stage of a job learned, in one page: to see where a build goes wrong without reading every log.

    python -m namma.diagnose --job /opt/namma-jobs/<job>

Per video: size, rotation, HDR transfer, frames kept. Cameras: the lens model and field of view the camera solve
settled on for each video (a phone's real horizontal field of view is about 65-80 degrees on its 1x lens). Depth
priors: whether a metric scale was found and how many frames agreed on it. Training, collision and walking: the
numbers the studio shows, plus the safety net's notes from the pipeline log.
"""
import argparse
import json
import math
import sys
from pathlib import Path

from namma.workspace import read_json


def metrics(job, stage):
    return (read_json(Path(job) / "stages" / f"{stage}.json") or {}).get("metrics", {})


def cameras(job):
    """[(camera id, model, width, height, focal px, horizontal fov degrees, distortion params)] of the camera solve."""
    import pycolmap
    sparse = Path(job) / "sfm" / "sparse"
    if not sparse.exists():
        return []
    rec = pycolmap.Reconstruction(str(sparse))
    rows = []
    for cid, cam in sorted(rec.cameras.items()):
        params = list(cam.params)
        fx = params[0]
        fov = math.degrees(2 * math.atan(cam.width / (2 * fx)))
        used = sum(1 for img in rec.images.values() if img.camera_id == cid and img.has_pose)
        rows.append({"camera": cid, "model": cam.model_name, "size": [cam.width, cam.height], "fx": round(fx, 1),
                     "fov_x": round(fov, 1), "params": [round(p, 4) for p in params[2:]], "images": used})
    return rows


def report(job):
    job = Path(job)
    lines = [f"job {job.name}"]
    frames = metrics(job, "frames")
    for video in frames.get("videos", []):
        lines.append(f"  video {video.get('name')}: " + json.dumps({k: video.get(k) for k in (
            "rotation", "hdr", "video_fps", "seconds", "decoded_frames", "selected", "median_rel_sharpness",
            "gaps_over_2_5x_shift") if k in video}))
    first = next(iter(sorted((job / "frames" / "images").glob("*.jpg"))), None)
    if first:
        from PIL import Image
        with Image.open(first) as image:
            lines.append(f"  keyframe size: {image.size[0]}x{image.size[1]} ({first.name})")
    sfm = metrics(job, "sfm")
    lines.append("  cameras: " + json.dumps({k: sfm.get(k) for k in ("registered", "total", "mean_reprojection_error",
                                                                    "points", "mean_track_length") if k in sfm}))
    try:
        for row in cameras(job):
            lines.append(f"    camera {row['camera']} {row['model']} {row['size'][0]}x{row['size'][1]}: fx {row['fx']} px, "
                         f"horizontal fov {row['fov_x']} deg, distortion {row['params']}, {row['images']} frames")
    except Exception as error:  # pycolmap missing (notebook Python): the rest still helps
        lines.append(f"    (cameras not read: {type(error).__name__}: {error})")
    priors = metrics(job, "priors")
    lines.append("  depth priors: " + json.dumps({k: priors.get(k) for k in (
        "priors", "metric_scale", "metres_per_original_unit", "scale_spread_mad_log", "frames",
        "frames_with_reliable_scale", "model") if k in priors}))
    train = metrics(job, "train")
    lines.append("  training: " + json.dumps({k: train.get(k) for k in (
        "psnr", "ssim", "lpips", "cc_psnr", "gaussians", "steps", "scene_scale", "pose_correction", "exported_gaussians")
        if k in train}))
    mesh = metrics(job, "mesh")
    lines.append("  collision: " + json.dumps({k: mesh.get(k) for k in ("floor", "corridor", "coverage", "triangles")
                                               if k in mesh}))
    walking = (metrics(job, "site").get("walking") or {})
    lines.append("  walking: " + json.dumps(walking))
    log = job / "logs" / "pipeline.log"
    if log.exists():
        notes = [line for line in log.read_text(errors="replace").splitlines()
                 if "WARNING" in line or "collapsing" in line or "floaters" in line or "scale" in line]
        lines += ["  log notes:"] + ["    " + line for line in notes[-15:]]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m namma.diagnose")
    parser.add_argument("--job", required=True)
    args = parser.parse_args(argv)
    print(report(args.job))
    return 0


if __name__ == "__main__":
    sys.exit(main())
