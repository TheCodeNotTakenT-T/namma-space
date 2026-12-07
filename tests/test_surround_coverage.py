"""Surround coverage (namma.mesh.surround_coverage): cameras turned on the spot keep their position, turn about the
vertical, and a scene filmed in one direction only scores full on its path and low around it. No GPU.

    python tests/test_surround_coverage.py
"""
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from namma.mesh import surround_coverage, turned  # noqa: E402


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        sys.exit(1)


class Cam:
    def __init__(self, x):
        self.c2w = torch.eye(4, dtype=torch.float64)
        self.c2w[0, 3] = x


def main():
    cam = Cam(1.5).c2w
    for degrees in (90, 180, 270):
        t = turned(cam, degrees)
        forward = t[:3, 2].numpy()
        check(torch.equal(t[:3, 3], cam[:3, 3]) and abs(forward[1]) < 1e-9
              and np.isclose(np.degrees(np.arccos(np.clip(forward @ cam[:3, 2].numpy(), -1, 1))), degrees % 360 if degrees <= 180 else 360 - degrees),
              f"turned {degrees}°: same position, level, forward rotated by {degrees}°")
    check(np.isclose(np.linalg.det(turned(cam, 90)[:3, :3].numpy()), 1.0), "the turned camera is still a rotation")

    frames = [Cam(x) for x in np.linspace(0, 5, 40)]
    # A scene filmed facing +Z only: a view sees the scene when it faces within 60° of +Z.
    def covered(frame, c2w):
        return 1.0 if c2w[:3, 2].numpy() @ np.array([0, 0, 1.0]) > 0.5 else 0.0
    one_way = surround_coverage(covered, frames)
    check(one_way["on_path"] == 1.0 and one_way["surround"] == 0.0 and one_way["views"] == 24,
          f"filmed one way: full along the path, empty around it ({one_way})")
    everywhere = surround_coverage(lambda f, c2w: 0.9, frames)
    check(everywhere == {"on_path": 0.9, "surround": 0.9, "views": 24}, "filmed everywhere: the same all round")
    print("ALL PASSED")


if __name__ == "__main__":
    main()
