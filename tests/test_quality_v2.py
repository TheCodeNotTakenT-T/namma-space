"""Checks for the 6 Dec quality changes (no GPU, no data):

    python tests/test_quality_v2.py

1. Steps per pass grow with the training frames between train.steps and train.max_steps; the GPU budget leaves a CPU
   run's cap alone.
2. The needle penalty is ~0 for spheres and disks and large for needles, and it pushes a needle's scales apart less.
3. near_cameras matches a brute-force distance check; a carved Gaussian is below MCMC's relocation threshold.
4. Collision depth: edge pixels between two surfaces are dropped, a slanted floor is kept, faint pixels take the prior,
   depth beyond the limit is dropped.
5. Normals from a point map of a plane are that plane's normal; MoGe versions are read from the model name.
6. Settings: an existing job (old defaults) keeps every stage hash; new jobs keep the frames and camera hashes (the
   church's saved frames and camera solve are reused) and change priors, train and mesh (they run again).
"""
import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import torch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from namma import config as C  # noqa: E402
from namma import trainer as T  # noqa: E402
from namma import mesh as M  # noqa: E402
from namma import priors as P  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        failures.append(name)


# 1. steps and budget
tc = C.TrainConfig(steps_per_frame=45.0)  # the per-frame option (default 0 since 9 Dec: plain recipe)
check("church: 1,275 training frames -> 57,000 steps", T.effective_steps(tc, 1275) == 57_000, T.effective_steps(tc, 1275))
check("short walk keeps the minimum 30,000", T.effective_steps(tc, 200) == 30_000)
check("long walk capped at max_steps", T.effective_steps(tc, 5000) == tc.max_steps)
tc0 = C.TrainConfig(steps=1500, steps_per_frame=0)
check("steps_per_frame 0 = plain steps (smoke test)", T.effective_steps(tc0, 5000) == 1500)
check("CPU device: cap unchanged", T.gpu_cap(5_000_000, "cpu") == 5_000_000)

# 2. needle penalty
def penalty(scales):
    return float(T.erank_penalty(torch.log(torch.tensor(scales, dtype=torch.float32))))

sphere, disk, needle = penalty([[1.0, 1.0, 1.0]]), penalty([[1.0, 1.0, 1e-4]]), penalty([[1.0, 1e-3, 1e-3]])
check("sphere and disk cost nothing", sphere == 0.0 and disk < 1e-3, f"{sphere:.4f}, {disk:.4f}")
check("needle costs ~11.5", 10.0 < needle < 12.0, f"{needle:.2f}")
log_scales = torch.log(torch.tensor([[1.0, 0.05, 0.05]])).requires_grad_(True)
T.erank_penalty(log_scales).backward()
g = log_scales.grad[0]
check("gradient widens a needle's short axes", bool(g[1] < 0 and g[2] < 0 and g[0] > 0), g.tolist())

# 3. carving
rng = np.random.default_rng(0)
cams = torch.tensor(np.c_[np.linspace(0, 10, 50), np.full(50, -1.5), np.zeros(50)], dtype=torch.float32)
means = torch.tensor(rng.uniform([-2, -3, -2], [12, 0, 2], size=(20000, 3)), dtype=torch.float32)
brute = torch.cdist(means, cams).min(1).values < 0.25
fast = T.near_cameras(means, cams, 0.25)
check("near_cameras = brute force", bool((brute == fast).all()), f"{int(fast.sum())} near of {len(means)}")
check("radius 0 carves nothing", not T.near_cameras(means, cams, 0.0).any())
check("carved opacity is under MCMC's 0.005", torch.sigmoid(torch.tensor(T.CARVED_LOGIT)).item() < 0.005)
fades = [T.fade_at(s, 10_000, 0.6) for s in (0, 6_000, 8_000, 10_000)]
check("late fade: full until 60%, half at 80%, none at the end", np.allclose(fades, [1.0, 1.0, 0.5, 0.0]), fades)
check("late fade off at 1.0", T.fade_at(9_999, 10_000, 1.0) == 1.0)
_colour = torch.eye(3).repeat(5, 1, 1) * 0.8  # every frame's colour map dimmed alike: a drifted scene, not exposure
_colour[4] = torch.eye(3) * 3.0               # a held-out frame's row (never trained) stays as it is
T.gauge_center(_colour, [0, 1, 2, 3], torch.eye(3))
_pose = torch.tensor([[0.1] * 9, [0.3] * 9, [0.2] * 9])
T.gauge_center(_pose, [0, 1, 2])
check("gauge: colour maps' mean back to identity, other rows untouched",
      torch.allclose(_colour[:4].mean(0), torch.eye(3)) and torch.allclose(_colour[4], torch.eye(3) * 3.0))
check("gauge: pose corrections' mean back to zero, spread kept", torch.allclose(_pose.mean(0), torch.zeros(9), atol=1e-7)
      and torch.allclose(_pose[1] - _pose[0], torch.full((9,), 0.2)))
check("collapse: two checks under the best, or one twice as far", T.collapsing(2, 1.6, 1.5) and T.collapsing(1, 3.1, 1.5)
      and not T.collapsing(1, 2.0, 1.5) and not T.collapsing(0, 0.0, 1.5))

# 4. collision depth
mc = C.MeshConfig()
h, w = 60, 80
depth = np.full((h, w), 2.0, np.float32)
depth[:, 40:] = 5.0                                   # a step: object at 2 m in front of a wall at 5 m
alpha = np.ones((h, w), np.float32)
edge = M.edge_mask(depth, mc.edge_filter)
check("step edge flagged", bool(edge[10:50, 39:41].all()) and not edge[10:50, 10:30].any())
yy = np.arange(h, dtype=np.float32)[:, None].repeat(w, 1)
floor = 1.0 + 0.02 * yy                               # a floor seen at a slant: 2% deeper per row
check("slanted floor kept", not M.edge_mask(floor, mc.edge_filter)[5:-5, 5:-5].any())
alpha2 = alpha.copy()
alpha2[:, :20] = 0.1                                  # a faint wall on the left
prior = np.full((h // 2, w // 2), 3.0, np.float16)    # priors are stored smaller than the render
far = depth.copy()
far[50:, :] = 30.0
fused, filled = M.fusion_depth(far, alpha2, prior.astype(np.float32), mc, max_depth=8.0)
check("faint pixels take the prior", bool(np.allclose(fused[5:45, 2:18], 3.0)) and filled > 0, f"filled {filled}")
check("beyond max depth dropped", bool((fused[52:, 25:35] == 0).all()))
no_fill = C.MeshConfig(fill_from_priors=False)
fused2, filled2 = M.fusion_depth(far, alpha2, prior.astype(np.float32), no_fill, max_depth=8.0)
check("fill off: faint pixels stay empty", filled2 == 0 and (fused2[5:45, 2:18] == 0).all())
bands = {v: round(v * M.band_voxels(mc, v, True), 4) for v in (0.02, 0.03, 0.06)}
check("surface band: 8 cm, never under 3 voxels", bands == {0.02: 0.08, 0.03: 0.09, 0.06: 0.18}, bands)
check("surface band: an explicit trunc_voxels wins", M.band_voxels(C.MeshConfig(trunc_voxels=4), 0.06, True) == 4.0)
check("surface band: 4 voxels without metric scale", M.band_voxels(mc, 0.013, False) == 4.0)
o3d = M.o3d
pieces = np.random.default_rng(1).uniform(0, 10, size=(120_000, 1, 3))  # scattered scraps: decimation stalls on them
scraps = (pieces + np.random.default_rng(2).normal(0, 0.01, size=(120_000, 3, 3))).reshape(-1, 3)
fragmented = o3d.geometry.TriangleMesh(o3d.utility.Vector3dVector(scraps),
                                       o3d.utility.Vector3iVector(np.arange(len(scraps)).reshape(-1, 3)))
fitted = M.fit_budget(fragmented, 50_000, 0.02, log=lambda *_: None)
check("a fragmented mesh still fits the triangle budget", 0 < len(fitted.triangles) <= 50_000, f"{len(fitted.triangles):,}")


merges = []  # a decimation that gets nowhere, as on the collapsed church (514,974 left)
fitted = M.fit_budget(fragmented, 50_000, 0.02, log=merges.append, decimate=lambda m, n: m)
check("stalled decimation: merged on coarser grids until it fits", 0 < len(fitted.triangles) <= 50_000 and merges,
      f"{len(fitted.triangles):,} after {len(merges)} merges")

# 5. normals and MoGe versions
u, v = np.meshgrid(np.linspace(-1, 1, 40), np.linspace(-1, 1, 30))
points = torch.tensor(np.stack([u, v, 2.0 + 0.5 * u], -1), dtype=torch.float32)  # the plane z = 2 + 0.5 x
n = P.normals_from_points(points)[5:-5, 5:-5].reshape(-1, 3)
want = torch.nn.functional.normalize(torch.tensor([-0.5, 0.0, 1.0]), dim=0)
error = float((n @ want).abs().min())
check("plane normals are the plane's normal", error > 0.9999, f"min |cos| {error:.6f}")
check("border normals are zero (masked later)", float(P.normals_from_points(points)[0].norm(dim=-1).max()) == 0.0)
check("MoGe versions", P.moge_version("Ruicheng/moge-3-vitl") == 3 and P.moge_version("Ruicheng/moge-2-vitl-normal") == 2)

# 6. settings hashes against earlier commits' config.py: 982ab27 (before quality v2) and 5a2d266 (quality v2)
def old_config(commit):
    with tempfile.TemporaryDirectory() as tmp:
        src = subprocess.run(["git", "-C", str(REPO), "show", f"{commit}:namma/config.py"], capture_output=True, text=True, check=True).stdout
        path = Path(tmp) / f"config_{commit}.py"
        path.write_text(src, encoding="utf-8")
        spec = importlib.util.spec_from_file_location(f"config_{commit}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


sections = {"frames": ("frames",), "sfm": ("frames", "sfm"), "priors": ("frames", "sfm", "priors"),
            "train": ("frames", "sfm", "priors", "train"), "mesh": ("frames", "sfm", "priors", "train", "mesh")}
# sfm (and everything after it): long walks try ALIKED first for new jobs since 10 Dec (sfm.aliked_first_frames)
rerun = {"982ab27": {"frames": False, "sfm": True, "priors": True, "train": True, "mesh": True},
         # train: colour maps off by default for new jobs since 9 Dec (Room +0.48 dB); existing jobs keep theirs (above)
         "5a2d266": {"frames": False, "sfm": True, "priors": True, "train": True, "mesh": True}}
for commit, want in rerun.items():
    old = old_config(commit)
    existing = old.Config().to_dict()  # what a job.json made by that commit holds
    same = {s: C.Config.from_dict(existing, stored=True).stage_hash(*secs) == old.Config.from_dict(existing).stage_hash(*secs)
            for s, secs in sections.items()}
    # mesh.path_corridor (7 Dec) is deliberately not a LATER_DEFAULT: an older job redoes only its collision mesh.
    check(f"jobs made by {commit}: every stage hash unchanged but the collision mesh's", same == {
        "frames": True, "sfm": True, "priors": True, "train": True, "mesh": False}, same)
    moved = {s: C.Config().stage_hash(*secs) != old.Config().stage_hash(*secs) for s, secs in sections.items()}
    check(f"new jobs against {commit}: only the expected stages run again", moved == want, moved)
smoke = C.smoke_config()
check("smoke test keeps its 1,500 steps", T.effective_steps(smoke.train, 10_000) == 1500)

# Exposure-only colour maps (7 Dec): a gain per frame, no hue shift, no offset.
A = torch.tensor([[[1.2, 0.1, 0.0], [0.0, 0.9, 0.2], [0.1, 0.0, 1.2]], [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]])
b = torch.tensor([[0.1, -0.2, 0.05], [0.0, 0.0, 0.0]])
T.exposure_only(A, b)
check("exposure-only maps keep one gain per frame and no offset",
      torch.allclose(A[0], torch.eye(3) * (1.2 + 0.9 + 1.2) / 3) and torch.allclose(A[1], torch.eye(3)) and not b.any(), A[0].tolist())
check("appearance_mode at its default leaves every job's hash alone",
      C.Config().stage_hash("frames", "sfm", "priors", "train") == C.Config.from_dict(
          {**C.Config().to_dict(), "train": {k: v for k, v in C.Config().to_dict()["train"].items() if k != "appearance_mode"}}
      ).stage_hash("frames", "sfm", "priors", "train"), "")

print(f"\n{'ALL PASSED' if not failures else 'FAILED: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
