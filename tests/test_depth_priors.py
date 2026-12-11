"""Depth priors without MoGe (11 Dec 2026: its weights left their public repositories and became non-commercial).

Checks, on synthetic data and without a GPU:
  - fit_inverse_depth turns a relative (affine-invariant) disparity map into depth in camera-solve units from the frame's
    own triangulated points, despite outliers, and refuses a frame whose points do not fit;
  - phone_height_scale finds the floor under the cameras (not the denser furniture tops above it) and turns the phone's
    height into camera-solve units per metre, and gives up when there is no floor.
"""
import sys
import types
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
for missing in ("pycolmap", "cv2"):  # the pure functions tested here need neither; the GPU environment has both
    try:
        __import__(missing)
    except ImportError:
        sys.modules[missing] = types.ModuleType(missing)
sys.modules.setdefault("namma.sfm", types.ModuleType("namma.sfm"))
if not hasattr(sys.modules["namma.sfm"], "cam_from_world"):
    sys.modules["namma.sfm"].cam_from_world = lambda img: img.pose

from namma import priors  # noqa: E402

rng = np.random.default_rng(7)


def check(ok, what):
    if not ok:
        raise AssertionError(what)
    print("ok:", what)


def test_fit():
    H, W = 120, 160
    z_true = 1.5 + 3.0 * rng.random((H, W))                   # 1.5-4.5 units
    disparity = (2.0 / z_true - 0.1) * 7.0                      # relative: unknown scale 7 and shift
    n = 300
    vi, ui = rng.integers(0, H, n), rng.integers(0, W, n)
    z = z_true[vi, ui] * (1 + 0.01 * rng.standard_normal(n))
    bad = rng.random(n) < 0.2
    z[bad] *= rng.uniform(0.3, 3.0, bad.sum())                  # 20% wrongly triangulated points
    depth, mask, fit = priors.fit_inverse_depth(disparity, ui, vi, z, np.ones(n), min_points=30)
    err = np.abs(depth[mask] / z_true[mask] - 1)
    check(fit["reliable"] and np.median(err) < 0.02, f"relative disparity fitted to depth (median error {np.median(err):.3%}, "
          f"{fit['inlier_fraction']:.0%} inliers)")
    noise = rng.uniform(1, 5, n)
    _, _, fit2 = priors.fit_inverse_depth(disparity, ui, vi, noise, np.ones(n), min_points=30)
    check(not fit2["reliable"], "points that do not fit the map: frame marked unreliable")
    _, mask3, fit3 = priors.fit_inverse_depth(disparity, ui[:10], vi[:10], z[:10], np.ones(10), min_points=30)
    check(not fit3["reliable"] and not mask3.any(), "too few points: no depth")


class Pose:
    def __init__(self, R, t):
        self._R, self.translation = R, t

    @property
    def rotation(self):
        return types.SimpleNamespace(matrix=lambda: self._R)


def scene(floor=True, roll_mix=False):
    """Cameras at height 0 looking along z (OpenCV: +y is down), a floor 2.0 units below, dense furniture tops 1.2 below."""
    images, points = {}, {}
    for k in range(40):
        c = np.array([rng.uniform(-3, 3), rng.normal(0, 0.05), rng.uniform(-3, 3)])
        yaw = rng.uniform(-np.pi, np.pi)
        R = np.array([[np.cos(yaw), 0, -np.sin(yaw)], [0, 1, 0], [np.sin(yaw), 0, np.cos(yaw)]])  # turns about +y only
        if roll_mix and k % 2:
            R = np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]]) @ R   # half the cameras upside down: no agreed "down"
        images[k] = types.SimpleNamespace(has_pose=True, pose=Pose(R, -R @ c))
    def add(xyz):
        points[len(points)] = types.SimpleNamespace(xyz=xyz, error=0.5, track=types.SimpleNamespace(length=lambda: 4))
    if floor:
        for _ in range(900):
            add(np.array([rng.uniform(-4, 4), 2.0 + rng.normal(0, 0.01), rng.uniform(-4, 4)]))
    for _ in range(2500):                                      # benches: denser than the floor, but higher
        add(np.array([rng.uniform(-3, 3), 1.2 + rng.normal(0, 0.01), rng.uniform(-3, 3)]))
    for _ in range(1500):                                      # walls
        add(np.array([rng.choice([-4.0, 4.0]), rng.uniform(-1.5, 2.0), rng.uniform(-4, 4)]))
    return types.SimpleNamespace(images=images, points3D=points)


def test_floor():
    found = priors.phone_height_scale(scene(), 1.45)
    check(found is not None and abs(found["camera_height_units"] - 2.0) < 0.05,
          f"floor found 2.0 units below the cameras, not at the bench tops ({found and found['camera_height_units']:.3f})")
    check(abs(found["units_per_metre"] - 2.0 / 1.45) < 0.05, "1.45 m phone height -> units per metre")
    check(priors.phone_height_scale(scene(floor=False), 1.45) is None or
          abs(priors.phone_height_scale(scene(floor=False), 1.45)["camera_height_units"] - 2.0) > 0.5,
          "no floor filmed: never reports the floor at 2.0")
    check(priors.phone_height_scale(scene(roll_mix=True), 1.45) is None, "cameras disagree on down: no scale")


if __name__ == "__main__":
    test_fit()
    test_floor()
    print("test_depth_priors: OK")
