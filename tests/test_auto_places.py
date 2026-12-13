"""Places found automatically (namma.places), without a GPU or the detector: a synthetic room with known objects,
cameras walking past them and a stand-in detector that reports each object's box where it projects.

Checks that places land where the objects are (from the depth priors, and from the collision mesh ray when a frame
has no depth), that a one-frame false alarm never becomes a place, that a class in rows (five benches) is left out
while two doors become "Door 1" and "Door 2" in walk order, and that the venue passes the viewer's own validation.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from namma import places  # noqa: E402
from namma.config import Config  # noqa: E402

W, H, F = 640, 480, 500.0
K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1]])
OBJECTS = {  # name -> (class, world position)
    "door-a": ("door", np.array([-2.0, 0.0, 6.0])),
    "board": ("whiteboard", np.array([0.5, -0.3, 6.5])),
    "door-b": ("door", np.array([3.0, 0.0, 6.0])),
    **{f"bench-{k}": ("desk", np.array([-2.0 + k, 0.8, 4.0])) for k in range(5)},
}


def look(position):
    """c2w for a camera at `position` looking along +z (OpenCV: x right, y down, z forward)."""
    c2w = np.eye(4)
    c2w[:3, 3] = position
    return c2w


class Frame:
    def __init__(self, i, position, with_depth=True):
        self.name, self.K, self.c2w, self.width, self.height = f"f{i:03d}.jpg", K, look(position), W, H
        self.image = np.zeros((H, W, 3), np.uint8)
        self.has_depth = with_depth
        self.depth = np.zeros((H // 4, W // 4), np.float32)  # priors are stored smaller than the photo
        self.boxes = []
        w2c = np.linalg.inv(self.c2w)
        for name, (cls, xyz) in OBJECTS.items():
            p = w2c[:3, :3] @ xyz + w2c[:3, 3]
            if p[2] <= 0.5:
                continue
            u, v = F * p[0] / p[2] + W / 2, F * p[1] / p[2] + H / 2
            half = 30.0
            if half <= u < W - half and half <= v < H - half:
                box = [u - half, v - half, u + half, v + half]
                self.boxes.append((cls, 0.6, box))
                self.depth[int((v - half) / 4):int((v + half) / 4) + 1, int((u - half) / 4):int((u + half) / 4) + 1] = p[2]


def fake_detector(frames, false_alarm_frame):
    by_image = {id(f.image): f for f in frames}

    def detect(rgb, threshold):
        frame = by_image[id(rgb)]
        found = list(frame.boxes)
        if frame is false_alarm_frame:
            found.append(("extinguisher", 0.9, [100, 100, 140, 160]))
        return found
    return detect


def main():
    root = Path(tempfile.mkdtemp(prefix="namma-places-"))
    try:
        frames = [Frame(i, np.array([-1.5 + 0.25 * i, 0.0, 0.0]), with_depth=(i % 4 != 3)) for i in range(16)]
        for f in frames:  # the stand-in detector looks frames up by their photo
            f.image = np.zeros((H, W, 3), np.uint8)
        detector = fake_detector(frames, frames[5])

        def mesh_ray(origin, direction):  # the collision "mesh": the true object nearest to the ray
            best = min((np.linalg.norm(np.cross(xyz - origin, direction)), xyz) for _, xyz in OBJECTS.values())
            return best[1] if best[0] < 0.05 else None

        logs = []
        ws = SimpleNamespace(root=root, job={"title": "Test room", "job_id": "t"}, status=lambda **k: None, log=logs.append)
        cfg = Config()
        metrics, outputs = places.run(ws, cfg, detector=detector, frames=frames, mesh_ray=mesh_ray, verifier=False)
        assert not metrics.get("error"), metrics
        venue = json.loads((root / "places" / "venue.json").read_text())
        names = [p["name"] for p in venue["pois"]]
        print("places:", names, "| log:", logs[-1][:160])

        assert names == ["Door 1", "Whiteboard", "Door 2"], names   # walk order (when the walk passes them), doors numbered
        assert not any("Fire" in n for n in names), "a one-frame false alarm became a place"
        assert not any("Desk" in n for n in names), "five desks in a row should be left out"
        where = {p["name"]: np.array(p["position"]) for p in venue["pois"]}
        for name, key in (("Door 1", "door-a"), ("Whiteboard", "board"), ("Door 2", "door-b")):
            error = np.linalg.norm(where[name] - OBJECTS[key][1])
            assert error < 0.05, f"{name} is {error:.3f} m off"
        assert {p["category"] for p in venue["pois"]} == {"entrance", "display"}

        # Without the depth priors every point comes from the collision mesh ray, and lands in the same places
        for f in frames:
            f.has_depth = False
        metrics2, _ = places.run(ws, cfg, detector=detector, frames=frames, mesh_ray=mesh_ray, verifier=False)
        venue2 = json.loads((root / "places" / "venue.json").read_text())
        assert [p["name"] for p in venue2["pois"]] == names, venue2["pois"]

        # Without priors but with depth rendered from the splats (here: the true depth), places land on the objects
        # even when the mesh ray would miss
        places.run(ws, cfg, detector=detector, frames=frames, mesh_ray=lambda o, d: None, rendered=lambda f: f.depth,
                   verifier=False)
        venue3 = json.loads((root / "places" / "venue.json").read_text())
        where3 = {p["name"]: np.array(p["position"]) for p in venue3["pois"]}
        assert [p["name"] for p in venue3["pois"]] == names, venue3["pois"]
        assert np.linalg.norm(where3["Whiteboard"] - OBJECTS["board"][1]) < 0.05

        # The venue passes the viewer's own validation (viewer/src/venue.js), when Node.js is here
        node = shutil.which("node")
        if node:
            check = ("import {validateVenue} from './viewer/src/venue.js'; import fs from 'node:fs'; "
                     "const v = validateVenue(JSON.parse(fs.readFileSync(0, 'utf8'))); console.log(v.pois.length);")
            result = subprocess.run([node, "--input-type=module", "-e", check], cwd=REPO, capture_output=True, text=True,
                                    input=json.dumps(venue))
            assert result.returncode == 0 and result.stdout.strip() == "3", result.stderr
            print("viewer validation: ok")

        # A model load or inference failure retains the three suggestions for
        # local review, without leaking unchecked names into the website.
        from unittest.mock import patch
        for failure in (OSError("no weights"), MemoryError("out of memory")):
            with patch("namma.place_check.Verifier") as model:
                if isinstance(failure, OSError):
                    model.side_effect = failure
                else:
                    model.return_value.side_effect = failure
                failed, paths = places.run(ws, cfg, detector=detector, frames=frames, mesh_ray=mesh_ray)
                assert failed["places"] == 0 and failed["warnings"] and "error" not in failed, failed
                assert not json.loads(paths[0].read_text())["pois"]
                review = json.loads((root / "places" / "review.json").read_text())
                assert sum(g["reason"] == "verification unavailable" for g in review) == len(names)

        # Turned off: an empty venue, nothing detected
        cfg.places.enabled = False
        metrics3, _ = places.run(ws, cfg, detector=detector, frames=frames, mesh_ray=mesh_ray)
        assert metrics3["places"] == 0 and not json.loads((root / "places" / "venue.json").read_text())["pois"]

        # A detector that breaks leaves an empty venue and a warning, not a failed build
        cfg.places.enabled = True
        def broken(rgb, threshold):
            raise RuntimeError("no GPU")
        metrics4, _ = places.run(ws, cfg, detector=broken, frames=frames, mesh_ray=mesh_ray)
        assert metrics4["places"] == 0 and "no GPU" in metrics4["error"]
        # The collision-mesh ray without any ray library: a square wall at z=5 in front of a triangle at z=9
        V = np.array([[-1, -1, 5], [1, -1, 5], [1, 1, 5], [-1, 1, 5], [-1, -1, 9], [1, -1, 9], [1, 1, 9]], float)
        Fc = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]])
        assert np.allclose(places.ray_hit_numpy(V, Fc, np.zeros(3), np.array([0, 0, 1.0])), [0, 0, 5])
        assert places.ray_hit_numpy(V, Fc, np.zeros(3), np.array([0, 1.0, 0])) is None
        assert np.allclose(places.ray_hit_numpy(V, Fc, np.array([0.5, -0.5, 6]), np.array([0, 0, 1.0])), [0.5, -0.5, 9])
        print("test_auto_places: OK")
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
