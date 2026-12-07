"""The DL3DV benchmark scene (namma.benchmark) without Hugging Face: a stand-in server holds a small COLMAP model and
its frames. Checks the scene lookup by prefix, the files fetched and kept, the token sent with every request and
never stored, the refused-token message, and the job made from them (frames and cameras recorded as done, the
benchmark protocol). Needs pycolmap and Pillow.

    python tests/test_benchmark_dl3dv.py SPARSE_MODEL_DIR FRAMES_DIR
    (e.g. a finished job's sfm/sparse and frames/images, as tests/run_local_pipeline.py leaves them)
"""
import io
import json
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from namma import benchmark  # noqa: E402

FULL = "5c3af581" + "0" * 56


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        sys.exit(1)


def main(model, frames):
    import pycolmap
    from PIL import Image
    model, frames = Path(model), Path(frames)
    photos = sorted(p for p in frames.iterdir() if p.suffix.lower() in (".jpg", ".png"))
    served = {f"{FULL}/colmap/images_4/{p.name}": p for p in photos}
    served.update({f"{FULL}/colmap/colmap/sparse/0/{n}": model / n for n in ("cameras.bin", "images.bin", "points3D.bin")})
    requests = []

    def get(url, token):
        requests.append((url, token))
        if url == benchmark.DL3DV_API:
            return json.dumps([{"path": FULL, "type": "directory"}, {"path": "cbd44beb" + "1" * 56, "type": "directory"},
                               {"path": "cc08c0bd" + "2" * 56, "type": "directory"},
                               {"path": "meta.csv", "type": "file"}]).encode()
        if url == f"{benchmark.DL3DV_API}/{FULL}/colmap/images_4":
            return json.dumps([{"path": path, "type": "file", "size": file.stat().st_size}
                               for path, file in served.items() if "/images_4/" in path]).encode()
        prefix = f"{benchmark.DL3DV}/resolve/main/"
        return served[url[len(prefix):]].read_bytes()

    with tempfile.TemporaryDirectory() as root:
        data = benchmark.fetch_dl3dv("5c3af581", root, "hf_secret", get=get)
        check(data.name == "dl3dv-5c3af581" and (data / "FETCHED").exists(), f"scene found by its prefix: {data.name}")
        check(sorted(p.name for p in (data / "photos").iterdir()) == [p.name for p in photos]
              and all((data / "sparse" / "0" / n).exists() for n in ("cameras.bin", "images.bin", "points3D.bin")),
              f"{len(photos)} frames and the COLMAP model fetched")
        check(all(token == "hf_secret" for _, token in requests), "the token goes with every request")
        check("hf_secret" not in "".join(p.read_text(errors="ignore") for p in Path(root).rglob("*.json")),
              "the token is not written anywhere")
        before = len(requests)
        benchmark.fetch_dl3dv("5c3af581", root, "hf_secret", get=get)
        check(len(requests) == before + 1, "a second fetch only looks the scene up again (files kept)")
        try:
            benchmark.fetch_dl3dv("c", root, "hf_secret", get=get)
            check(False, "a prefix naming several scenes is refused")
        except RuntimeError as error:
            check("2 of the sample's scenes" in str(error), f"a prefix naming several scenes is refused ({error})")

        ws = benchmark.import_scene(data, root, data.name, "plain")
        job = ws.job
        with Image.open(photos[0]) as first:
            size = first.size
        check(job["job_id"] == "bench-dl3dv-5c3af581-plain" and job["config"]["train"]["test_every"] == 8
              and job["config"]["priors"]["image_long_side"] == max(size)
              and job["config"]["train"]["appearance"] is False, "the job uses the benchmark protocol and the plain recipe")
        frames_receipt, sfm_receipt = ws.receipt("frames"), ws.receipt("sfm")
        posed = len([i for i in pycolmap.Reconstruction(str(model)).images.values() if i.has_pose])
        check(frames_receipt["metrics"]["selected"] == len(photos) and sfm_receipt["metrics"]["registered"] == posed,
              f"frames and cameras recorded as done ({len(photos)} frames, {posed} posed)")
        cameras = pycolmap.Reconstruction(str(ws.sfm / "sparse")).cameras.values()
        check(all((c.width, c.height) == size for c in cameras), f"the cameras are rescaled to the frames ({size})")
        print(benchmark.report(ws, data.name, "plain"))
        check(benchmark.DL3DV_PUBLISHED in benchmark.report(ws, data.name, "plain"), "the report gives DL3DV's averages")

    def refused(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO())
    urlopen, urllib.request.urlopen = urllib.request.urlopen, refused
    try:
        benchmark._hf_get(benchmark.DL3DV_API, "bad")
        check(False, "a refused token says what to do")
    except RuntimeError as error:
        check("HF_TOKEN" in str(error), f"a refused token says what to do ({error})")
    finally:
        urllib.request.urlopen = urlopen
    print("ALL PASSED")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
