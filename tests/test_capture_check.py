"""Capture check on synthetic clips: a steady pan passes; blur, an exposure jump, fast turning and a gap are flagged.

    python tests/test_capture_check.py

The clips pan across a wide textured strip, so motion is known exactly: PAN pixels per second of a 1920-pixel frame.
Needs the pipeline's own libraries (PyAV, OpenCV, NumPy) and takes about a minute on a laptop CPU.
"""
import sys
import tempfile
from pathlib import Path

import av
import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from namma import capture_check as cc  # noqa: E402

W, H, FPS = 1920, 1080, 30


def strip():
    rng = np.random.default_rng(7)
    world = cv2.GaussianBlur((rng.random((H, 9000)) * 255).astype(np.uint8), (0, 0), 1.5)
    for _ in range(900):  # furniture-like blocks give corners and SIFT features
        x, y = int(rng.integers(0, 8900)), int(rng.integers(0, H - 80))
        cv2.rectangle(world, (x, y), (x + int(rng.integers(12, 90)), y + int(rng.integers(12, 70))),
                      int(rng.integers(0, 255)), -1)
    return world


def clip(path, world, seconds=22, start=0, pan=60.0, blur=None, bright=None):
    """`pan` pixels per second from x = `start`; `blur` / `bright` are (from, to) seconds."""
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libx264", rate=FPS)
        stream.width, stream.height, stream.pix_fmt = W, H, "yuv420p"
        stream.options = {"crf": "18", "preset": "ultrafast"}
        for i in range(int(seconds * FPS)):
            t = i / FPS
            x = int(start + pan * t)
            image = world[:, x:x + W].copy()
            if blur and blur[0] <= t < blur[1]:
                image = cv2.blur(image, (31, 31))
            if bright and bright[0] <= t < bright[1]:
                image = cv2.convertScaleAbs(image, alpha=1.9)
            frame = av.VideoFrame.from_ndarray(cv2.cvtColor(image, cv2.COLOR_GRAY2RGB), format="rgb24")
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def problems(entry):
    return " | ".join(p["saw"] for p in entry["problems"])


def main():
    world = strip()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        clip(tmp / "a_steady.mp4", world)
        clip(tmp / "b_blur.mp4", world, blur=(10, 13))
        clip(tmp / "c_bright.mp4", world, bright=(10, 13))
        clip(tmp / "d_fast.mp4", world, pan=1400.0, seconds=4.5)
        clip(tmp / "e_next.mp4", world, start=60 * 20)        # starts where a_steady is at 20 s: overlaps
        clip(tmp / "f_elsewhere.mp4", world, start=7000)      # a different part of the strip: no overlap

        steady = cc.check([tmp / "a_steady.mp4"], say=lambda s: None)[0]
        assert steady["verdict"] == "good", problems(steady)
        assert steady["median_turn_deg_s"] < 5, steady["median_turn_deg_s"]

        blur = cc.check([tmp / "b_blur.mp4"], say=lambda s: None)[0]
        assert "blurry" in problems(blur) and "0:10" in problems(blur), problems(blur)

        bright = cc.check([tmp / "c_bright.mp4"], say=lambda s: None)[0]
        assert "brightness jumped" in problems(bright), problems(bright)

        fast = cc.check([tmp / "d_fast.mp4"], say=lambda s: None)[0]
        assert "turning too fast" in problems(fast), problems(fast)

        joined = cc.check([tmp / "a_steady.mp4", tmp / "e_next.mp4"], say=lambda s: None)[1]
        assert joined["join_inliers"] >= cc.JOIN_GOOD and "does not start" not in problems(joined), problems(joined)

        apart = cc.check([tmp / "a_steady.mp4", tmp / "f_elsewhere.mp4"], say=lambda s: None)[1]
        assert "does not start" in problems(apart) and apart["verdict"] == "re-film", problems(apart)
    print("capture check: 6 cases pass")


if __name__ == "__main__":
    main()
