"""The walkable corridor under the filmed path (namma.mesh.path_corridor): patches at the floor on a flat walk,
climbing with the walker up stairs, scaled in a scene without metric units, skipped when nothing says where the
floor is, and facing up. No GPU.

    python tests/test_path_corridor.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from namma.mesh import path_corridor  # noqa: E402


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        sys.exit(1)


def up_facing(v, f):
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    return bool(np.all(n[:, 1] < 0) and np.allclose(n[:, [0, 2]], 0))  # world up is -Y


def main():
    walk = np.stack([np.linspace(0, 6, 40), np.full(40, -1.45), np.zeros(40)], 1)  # floor at y = 0, phone 1.45 m up
    v, f, info = path_corridor(walk, {"y": 0.0}, metric=True)
    check(len(f) == 2 * info["patches"] and np.allclose(v[:, 1], 0.0), f"flat walk: {info['patches']} patches on the floor")
    check(up_facing(v, f), "every patch faces up")
    check(v[:, 0].min() < -0.3 and v[:, 0].max() > 6.0 + 0.35 - 0.175 and abs(v[:, 2]).max() < 0.36,
          "the corridor follows the walk end to end, 0.7 m wide")

    stairs = walk.copy()
    stairs[20:, 1] -= np.linspace(0, 2.0, 20)  # the second half climbs 2 m
    v, f, info = path_corridor(stairs, {"y": 0.0}, metric=True)
    tops = v[np.argsort(v[:, 0])][-4:, 1]
    check(np.allclose(v[v[:, 0] < 2, 1], 0.0) and np.all(tops < -1.6), f"on stairs the patches climb ({tops.max():.2f} m)")

    v, f, info = path_corridor(walk * 0.5, {"y": 0.0}, metric=False)  # units half a metre: the phone is 0.725 units up
    check(info["phone_height"] == 1.45 and abs(v[:, 2]).max() < 0.36 * 0.5 and np.allclose(v[:, 1], 0.0),
          "without metric scale the corridor is scaled by the phone height")
    v, f, info = path_corridor(walk, None, metric=False)
    check(len(f) == 0 and "skipped" in info, f"no floor and no scale: no corridor ({info['skipped']})")
    v, f, info = path_corridor(walk, {"y": 4.0}, metric=True)  # a floor estimate 5.45 m below the phone is wrong
    check(info["phone_height"] == 1.45 and np.allclose(v[:, 1], 0.0), "an implausible floor falls back to the phone height")
    print("ALL PASSED")


if __name__ == "__main__":
    main()
