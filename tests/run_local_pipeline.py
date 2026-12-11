"""Local end-to-end test of the pipeline plumbing with a stand-in renderer (tests/fake_gsplat.py).

    python tests/run_local_pipeline.py VIDEO WORK_DIR

The video is cut into two overlapping clips, as if filmed in two goes that meet at a doorway. Checks:
both clips join one camera solve with a camera model each; every stage runs; training is killed after its
first checkpoint and resumes from it; the export matches the importer contract; the website stage writes a
hostable site (Node.js and the built viewer must be available, as after molab_setup.sh); Drive backup to a
local folder, restore into a fresh job, and the rerun skips finished stages. Not a quality test and not a
gsplat/GPU validation.
"""
import json
import shutil
import subprocess
import sys
import time
import zipfile
from fractions import Fraction
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
SETTINGS = {"sfm": {"train_long_side": 48, "min_registered": 0.4, "loop_detection": False, "max_image_size": 1280},
            "priors": {"enabled": False, "image_long_side": 48, "prior_long_side": 48},
            "train": {"steps": 240, "steps_per_frame": 0, "cap_max": 4000, "part_frames": 30, "checkpoint_every": 80, "preview_every": 80, "normal_start": 40,
                      "sh_degree_interval": 40, "test_every": 8, "min_psnr": 0.0},
            "mesh": {"render_long_side": 48, "max_views": 16, "voxel": 0.05, "target_triangles": 20000},
            "places": {"enabled": False}}  # the detector is tested by tests/test_auto_places.py; no 600 MB download here


def child(job, until):
    """Run the pipeline with the stand-in renderer (separate process so it can be killed)."""
    import namma.trainer as T
    sys.path.insert(0, str(REPO / "tests"))
    import fake_gsplat
    T.BACKEND = fake_gsplat.BACKEND
    from namma import pipeline
    return pipeline.run(job, until or None)


def run_child(job, until="", kill_when=None):
    proc = subprocess.Popen([sys.executable, __file__, "--child", job, until], cwd=REPO)
    if kill_when:
        while proc.poll() is None and not kill_when():
            time.sleep(0.5)
        if proc.poll() is None:
            proc.kill()
            proc.wait()
            return "killed"
    return proc.wait()


def fake_priors(job):
    """MoGe cannot run here; write plausible priors so the depth/normal losses execute."""
    import numpy as np
    from namma.workspace import Workspace
    ws = Workspace(job)
    for img in sorted((ws.dataset / "images").glob("*.jpg")):
        import cv2
        h, w = cv2.imread(str(img)).shape[:2]
        normal = np.zeros((h, w, 3), np.float16)
        normal[..., 2] = -1
        np.savez(ws.priors / f"{img.name}.npz", depth=np.full((h, w), 2.0, np.float16), mask=np.ones((h, w), bool), normal=normal)


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        sys.exit(1)


def split_walk(video, out_dir, spans=((0, 18), (12, 30))):
    """Overlapping clips of one walk (seconds), re-encoded with FFmpeg's own MPEG-4 encoder."""
    import av
    out_dir.mkdir(parents=True, exist_ok=True)
    clips = []
    for k, (start, end) in enumerate(spans, 1):
        target = out_dir / f"{k:02d}_part.mp4"
        with av.open(str(video)) as src, av.open(str(target), "w") as dst:
            stream = src.streams.video[0]
            fps = round(float(stream.average_rate or 30))
            out = dst.add_stream("mpeg4", rate=fps)
            out.width, out.height, out.pix_fmt, out.bit_rate = stream.codec_context.width, stream.codec_context.height, "yuv420p", 25_000_000
            out.codec_context.time_base = Fraction(1, fps)
            index = 0
            for frame in src.decode(stream):
                t = float(frame.pts * stream.time_base)
                if t >= end:
                    break
                if t >= start:
                    picture = frame.reformat(format="yuv420p")
                    picture.pts, picture.time_base = index, Fraction(1, fps)
                    index += 1
                    dst.mux(out.encode(picture))
            dst.mux(out.encode(None))
        clips.append(target)
    return clips


def main(video, work):
    work = Path(work)
    shutil.rmtree(work, ignore_errors=True)
    clips = split_walk(Path(video), work / "incoming")
    import torch
    from namma import backup, pipeline
    from namma.workspace import Workspace
    info = pipeline.prepare(clips, work / "jobs", "Classroom, two clips", SETTINGS)
    job = info["job"]
    ws = Workspace(job)

    def camera_step_halfway():  # the first clip's features are in the database
        try:
            message = json.loads((ws.root / "status.json").read_text()).get("message") or ""
        except (OSError, ValueError):
            return False
        return "(video 2/2)" in message or "Matching" in message
    check(run_child(job, "priors", kill_when=camera_step_halfway) == "killed", "camera step interrupted part-way")
    check(run_child(job, "priors") == 0, "frames, sfm, priors stages")
    log = (ws.logs / "pipeline.log").read_text()
    check("continuing the camera database of an interrupted run" in log and "were extracted before" in log,
          "the camera step continued the interrupted run's database instead of starting again")
    frames = sorted(p.name for p in (ws.frames / "images").glob("*.jpg"))
    check({n.split("_")[0] for n in frames} == {"v01", "v02"}, f"frames named by video ({len(frames)} frames)")
    solve = ws.receipt("sfm")["metrics"]
    check(len(solve["videos"]) == 2 and all(v["fraction"] > 0.5 for v in solve["videos"]),
          f"both clips joined one camera solve: {[(v['name'], v['fraction']) for v in solve['videos']]}")
    import pycolmap
    check(len(pycolmap.Reconstruction(ws.sfm / "sparse").cameras) == 2, "one camera model per video")
    fake_priors(job)
    ckpt = ws.train / "ckpt" / "step_000080.pt"
    check(run_child(job, "train", kill_when=ckpt.exists) == "killed", "training interrupted after its first checkpoint")
    first_part = ws.train / "parts" / "part_00.pt"
    check(run_child(job, "train", kill_when=first_part.exists) == "killed", "training interrupted after its first part")
    check(run_child(job) == 0, "rerun resumes and finishes all stages")
    log = (ws.logs / "pipeline.log").read_text()
    check("Resumed training at step 80" in log, "training resumed from step 80")
    trained = ws.receipt("train")["metrics"]
    count = len(trained["parts"])
    check("whole space: already trained" in log and f"part 1 of {count}: already trained" in log,
          "after a stop, the whole-space pass and the finished part are not trained again")
    parts = [torch.load(f, weights_only=False)["splats"]["means"].shape[0] for f in sorted((ws.train / "parts").glob("part_*.pt"))]
    check("all parts together" in log and trained["joint_steps"] > 0,
          f"after the merge the parts trained together ({trained['joint_steps']} steps)")
    check(count >= 2 and len(parts) == count and sum(parts) == trained["gaussians"],
          f"79 frames trained in {count} parts ({[p['frames'] for p in trained['parts']]} frames) and merged: "
          f"{parts} Gaussians = {trained['gaussians']}")
    check("frames: already done" in log and "sfm: already done" in log, "finished stages skipped on rerun")

    download = next((ws.export / "DOWNLOAD_THIS").iterdir())
    archives = list(download.glob("*.zip")) or [download / json.loads(next(download.glob("*.parts.json")).read_text())["archive"]]
    with zipfile.ZipFile(archives[0]) as zf:
        names = set(zf.namelist())
        result = json.loads(zf.read("namma-result.json"))
        ply = zf.read("assets/room.ply")
        glb = zf.read("assets/room.glb")
    check({"namma-result.json", "cameras.json", "assets/room.ply", "assets/room.glb", "assets/views.json"} <= names, "archive layout")
    header = ply[: ply.index(b"end_header\n")].decode()
    count = int(header.split("element vertex ")[1].split()[0])
    check(header.count("property float") == 62 and len(ply) - len(header) - 11 == count * 62 * 4, f"PLY layout ({count} splats, 62 floats)")
    import hashlib
    check(result["artifacts"]["splat"]["sha256"] == hashlib.sha256(ply).hexdigest(), "splat sha256 in namma-result.json")
    check(result["artifacts"]["mesh"]["coordinateSpace"] == "raw-ply-v1", "mesh coordinate space")
    import trimesh
    mesh = trimesh.load(trimesh.util.wrap_as_stream(glb), file_type="glb", force="mesh")
    check(len(mesh.faces) == result["artifacts"]["mesh"]["triangleCount"] > 0, f"GLB loads ({len(mesh.faces)} triangles)")

    site = ws.root / "site"
    manifest = json.loads((site / "scene" / "scene.json").read_text())
    check((site / "index.html").exists() and manifest["title"] == "Classroom, two clips", "website with the space's title")
    check(manifest["venue"] == {"file": "venue.json"} and json.loads((site / "scene" / "venue.json").read_text())["pois"] == [],
          "an empty, replaceable places file")
    check(any((site / "scene").glob("preview.spz*")) and (site / "scene" / "collision.glb").exists(), "compressed splats and collision")
    walking = ws.receipt("site")["metrics"]["walking"]
    check(("walkingSetup" in manifest) == bool(walking), f"walking setup {'derived: ' + json.dumps(walking) if walking else 'not derivable here (free flight)'}")
    with zipfile.ZipFile(ws.root / "site.zip") as zf:
        check("scene/scene.json" in zf.namelist(), "site.zip holds the site")

    drive = work / "drive"
    check(backup.upload_loop(job, f"NammaSpaceBackups/{info['job_id']}", f"local:{drive}", once=True) == 0, "upload to local 'Drive'")
    verified = list(drive.rglob("VERIFIED.json"))
    check(len(verified) >= 9, f"{len(verified)} verified backup entries")

    fresh = work / "fresh"
    shutil.copytree(work / "incoming", fresh / "incoming")
    info2 = pipeline.prepare(sorted((fresh / "incoming").glob("*.mp4")), fresh / "jobs", "Classroom, two clips", SETTINGS)
    check(info2["job_id"] == info["job_id"], "the same videos give the same job id")
    restored = backup.restore(info2["job"], f"NammaSpaceBackups/{info['job_id']}", f"local:{drive}")
    print(restored)
    check({"frames", "sfm", "priors", "train", "mesh", "export", "places", "site"} <= set(restored["restored"]), "restore brought every stage back")
    check(run_child(info2["job"]) == 0, "restored job reruns")
    log2 = (Workspace(info2["job"]).logs / "pipeline.log").read_text()
    check("train: already done" in log2 and "priors: repair mode" not in log2 or "train: already done" in log2,
          "training not repeated after restore")
    print("ALL LOCAL PIPELINE CHECKS PASSED")


if __name__ == "__main__":
    if sys.argv[1] == "--child":
        sys.exit(child(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""))
    main(sys.argv[1], sys.argv[2])
