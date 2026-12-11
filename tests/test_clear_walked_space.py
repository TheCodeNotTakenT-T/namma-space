"""Clearing the space the filmer walked through (namma.mesh.clear_walked_space), 10 Dec: on a 33-min walk a glossy floor
came back as a band of noisy layers and the walkway laid at the lowest one was buried. Surfaces inside the walked
space go; the walkway level, walls beside the path, the ceiling and everything away from the path stay. No GPU.

    python tests/test_clear_walked_space.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from namma.mesh import clear_walked_space, path_corridor  # noqa: E402


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        sys.exit(1)


def square(x, y, z, size=0.1, wall=False):
    """Two triangles: a horizontal square at height y (world up is -Y), or a vertical one facing +X."""
    if wall:
        v = [(x, y - size, z - size), (x, y - size, z + size), (x, y + size, z + size), (x, y + size, z - size)]
    else:
        v = [(x - size, y, z - size), (x + size, y, z - size), (x + size, y, z + size), (x - size, y, z + size)]
    return v, [(0, 1, 2), (0, 2, 3)]


def build(parts):
    vertices, faces, labels = [], [], []
    for label, (v, f) in parts:
        faces += [(a + len(vertices), b + len(vertices), c + len(vertices)) for a, b, c in f]
        labels += [label] * len(f)
        vertices += v
    return np.array(vertices, np.float32), np.array(faces, np.int64), np.array(labels)


def main():
    # A walk along +X at z = 0; the lowest floor layer at y = 0 and the phone 1.09 m above it.
    walk = np.stack([np.linspace(0, 6, 60), np.full(60, -1.09), np.zeros(60)], 1)
    floor = {"y": 0.0}
    parts = []
    for x in np.arange(0.5, 5.6, 0.5):
        parts.append(("top layer on the path", square(x, -0.33, 0.0)))     # noisy layer 0.33 m above the walkway
        parts.append(("thin noise on the path", square(x, -0.12, 0.0)))    # 12 cm above it (0.1-0.25 m seen on that walk)
        parts.append(("haze by the phone", square(x, -1.0, 0.1)))           # a blob 0.09 m below the phone
        parts.append(("walkway level", square(x, 0.0, 0.0)))                # the layer the walkway is laid on
        parts.append(("ceiling", square(x, -2.6, 0.0)))                     # 1.5 m above the phone
        parts.append(("away from the path", square(x, -0.33, 1.5)))         # the same layer 1.5 m to the side
        parts.append(("wall beside the path", square(x, -0.8, 0.5, wall=True)))  # 0.5 m to the side
    vertices, faces, labels = build(parts)
    walk[:, 1] += 0.15 * np.sin(np.arange(60))  # the hand bobs 15 cm up and down while walking
    walk[20:35, 1] -= 0.25  # and holds the phone 25 cm higher for a while (0.66 m spread seen)
    keep = clear_walked_space(vertices, faces, walk, floor, metric=True)
    for label in ("top layer on the path", "thin noise on the path", "haze by the phone"):
        check(not keep[labels == label].any(), f"{label}: cleared")
    for label in ("walkway level", "ceiling", "away from the path", "wall beside the path"):
        check(keep[labels == label].all(), f"{label}: kept")
    _, _, info = path_corridor(walk, floor, metric=True)
    check(abs(info["phone_height"] - 1.09) < 0.1, f"the walkway stays where the phone height puts it ({info['phone_height']} m)")

    # Walk on the floor, then up stairs that climb 2 m: the steps under the feet stay, floaters above them go.
    stairs = np.stack([np.linspace(0, 6, 60), np.full(60, -1.45), np.zeros(60)], 1)
    stairs[30:, 1] -= np.linspace(0, 2.0, 30)
    rise = lambda x: 0.0 if x < 3 else -2.0 * (x - 3) / 3  # noqa: E731 - the step height under the walker
    parts = [("step", square(x, rise(x), 0.0)) for x in np.arange(0.5, 5.6, 0.5)]
    parts += [("floater over the steps", square(x, rise(x) - 0.6, 0.0)) for x in np.arange(0.5, 5.6, 0.5)]
    vertices, faces, labels = build(parts)
    keep = clear_walked_space(vertices, faces, stairs, {"y": 0.0}, metric=True)
    steps = np.repeat([rise(x) for x in np.arange(0.5, 5.6, 0.5)], 2)  # two triangles per step
    # The first steps, within the hand's sway of the floor, look like sway and are cleared: the walkway ramps up
    # under them instead. Higher steps stay.
    check(keep[labels == "step"][steps < -0.8].all(), "stairs: the steps above the hand's sway stay")
    check(not keep[labels == "floater over the steps"].any(), "stairs: floaters above them go")
    v, f, _ = path_corridor(stairs, {"y": 0.0}, metric=True)
    heights = v.reshape(-1, 4, 3)[:, 0, 1]
    check(np.abs(np.diff(heights)).max() < 0.3 and heights.min() < -1.6,
          f"stairs: the walkway climbs to {-heights.min():.2f} m in steps of at most {np.abs(np.diff(heights)).max():.2f} m")

    # Gaps between neighbouring frames up to 2 m get walkway; a longer jump does not.
    from namma.mesh import bridge_gaps
    jumpy = np.array([[0, -1.45, 0], [1.4, -1.45, 0], [5.0, -1.45, 0]], float)
    v, f, info = path_corridor(jumpy, {"y": 0.0}, metric=True)
    xs = np.unique(np.round(v[:, 0].reshape(-1, 4).mean(1), 3))
    check(np.all(np.diff(xs[xs <= 1.4]) <= 0.24) and not np.any((xs > 1.5) & (xs < 4.9)),
          f"a 1.4 m gap is bridged, a 3.6 m jump is not ({len(xs)} patches)")
    check(len(bridge_gaps(jumpy, 0.175, 2.0)) == 3 + 7, "bridge_gaps adds points every 17.5 cm along short gaps only")

    # Nothing says where the floor is and the units are unknown: nothing is cleared.
    check(clear_walked_space(vertices, faces, stairs, None, metric=False).all(), "no floor, no scale: nothing cleared")
    print("all clear_walked_space checks passed")


if __name__ == "__main__":
    main()
