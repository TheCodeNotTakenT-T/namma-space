"""Gaussian Splatting training on gsplat (Apache-2.0), resumable.

Follows gsplat's examples/simple_trainer.py recipe (MCMC densification with a fixed Gaussian budget,
L1 + SSIM, opacity/scale regularisation, SH degree warm-up) and adds:
  * per-frame affine colour correction for video exposure / white-balance drift (training only; the
    exported model keeps the uncorrected colours), or optionally NVIDIA PPISP (Apache-2.0): exposure,
    vignetting, colour and camera response per frame, with a controller that predicts them for new views,
  * log-depth and normal-consistency losses against the aligned MoGe priors (namma.priors),
  * camera pose refinement: a small learned correction per training frame (gsplat's CameraOptModule recipe), as
    phone video poses are slightly off (rolling shutter, blur); held-out frames take their neighbours' correction,
  * a dense start: besides the SfM points, points back-projected from the aligned depth priors, away from depth
    edges and one per few centimetres, so plain walls and floors (few SfM points) start covered,
  * coarse-to-fine training: early steps fit the large shapes at 1/4 and 1/2 resolution (fewer pixels, faster;
    DashGaussian, CVPR 2025, schedules resolution the same way), and SelectiveAdam (gsplat; Taming 3DGS) updates only
    the Gaussians a view sees,
  * non-finite loss/gradient guards and full-state checkpoints for resuming after a Molab shutdown,
  * training in parts for large spaces (one model stays healthy up to its cap_max of 1M Gaussians; above that
    it collapsed): first the whole space (half the steps), then each part, a cluster of camera positions on
    the floor plane, refined at its own budget from the whole-space Gaussians in and around its cell, with the
    rest of the space drawn as a fixed background and the whole pass's colour correction held fixed. Each part
    keeps the Gaussians in its own cell (Voronoi on the floor plane); the parts are merged and then trained all
    together (`joint_steps`): a part trained in front of a frozen neighbour grows Gaussians that hide the
    neighbour's errors, and those show as smears and seams once the neighbour is replaced by its own refined part
    (the Round 1 classroom split in two scored 19.7 dB with a smeared foreground, against 20.7 dB as one model).
    A space whose cameras span less than `part_min_extent` (one room or hall, however long the walk) is one model,
  * frames are read from disk as training uses them, a few ahead in the background, instead of all being held in
    memory (decoded with their depth maps they took ~10 MB each: ~60 GB for a 6,000-frame floor).
"""
import bisect
import hashlib
import json
import math
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import cv2
import numpy as np
import pycolmap
import torch
import torch.nn.functional as F

from namma.sfm import cam_from_world
from namma.workspace import sha256_file, write_json

SH_C0 = 0.28209479177387814
PPISP_CONTROLLER_START = 25_000 / 30_000  # gsplat simple_trainer: the last sixth trains PPISP's controller, Gaussians frozen
OUTLIER_FACTOR = 6.0  # same rule as namma.sfm.outlier_cameras
PREFETCH = 6  # training frames read ahead in the background
BACKEND = None  # tests may install a stand-in renderer here


def backend():
    global BACKEND
    if BACKEND is None:
        from gsplat.losses import ssim_loss
        from gsplat.optimizers import SelectiveAdam
        from gsplat.rendering import rasterization
        from gsplat.strategy import DefaultStrategy, MCMCStrategy
        from gsplat.utils import depth_to_normal
        BACKEND = SimpleNamespace(rasterization=rasterization, DefaultStrategy=DefaultStrategy, MCMCStrategy=MCMCStrategy,
                                  ssim_loss=ssim_loss, depth_to_normal=depth_to_normal, SelectiveAdam=SelectiveAdam)
    return BACKEND


@dataclass
class Frame:
    """One view. Its photo and depth maps stay on disk and are read when used."""
    name: str
    K: torch.Tensor          # [3, 3]
    c2w: torch.Tensor        # [4, 4] OpenCV convention
    width: int
    height: int
    image_path: Optional[Path] = None   # the photo (the dataset's undistorted image)
    prior_path: Optional[Path] = None   # .npz: depth [h, w] float16 metres (0 = invalid), normal [h, w, 3] float16
    camera: int = 0                     # which video's camera model (0, 1, ...), for PPISP's per-camera terms
    depth_scale: float = 1.0            # depths are divided by this (the training normalisation)

    @property
    def image(self):
        """[H, W, 3] uint8 (CPU)."""
        bgr = cv2.imread(str(self.image_path))
        if bgr is None:
            raise RuntimeError(f"Cannot read {self.image_path}")
        if bgr.shape[:2] != (self.height, self.width):
            raise RuntimeError(f"{self.image_path} is {bgr.shape[1]}x{bgr.shape[0]}; its camera is {self.width}x{self.height}")
        return torch.from_numpy(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))

    @property
    def has_depth(self):
        return self.prior_path is not None

    def _prior(self, key):
        if self.prior_path is None:
            return None
        with np.load(self.prior_path) as data:
            return torch.from_numpy(data[key]) if key in data else None

    @property
    def depth(self):
        """[h, w] float16 in training units (0 = invalid), or None."""
        depth = self._prior("depth")
        return depth if depth is None or self.depth_scale == 1.0 else depth / self.depth_scale

    @property
    def normal(self):
        """[h, w, 3] float16, camera frame, facing the camera, or None."""
        return self._prior("normal")


def load_dataset(ws, with_priors=True):
    rec = pycolmap.Reconstruction(ws.dataset / "sparse")
    images = sorted((img for img in rec.images.values() if img.has_pose), key=lambda img: img.name)
    camera_index = {camera_id: i for i, camera_id in enumerate(sorted(rec.cameras))}

    def load(img):
        cam = rec.cameras[img.camera_id]
        fx, fy, cx, cy = cam.params[:4] if cam.model_name == "PINHOLE" else (cam.params[0],) * 2 + tuple(cam.params[1:3])
        pose = cam_from_world(img)
        w2c = np.eye(4)
        w2c[:3, :3] = np.asarray(pose.rotation.matrix())
        w2c[:3, 3] = np.asarray(pose.translation)
        prior = ws.priors / f"{img.name}.npz"
        return Frame(img.name, torch.tensor([[fx, 0, cx], [0, fy, cy], [0, 0, 1]], dtype=torch.float32),
                     torch.from_numpy(np.linalg.inv(w2c)).float(), int(cam.width), int(cam.height),
                     image_path=ws.dataset / "images" / img.name,
                     prior_path=prior if with_priors and prior.exists() else None, camera=camera_index[img.camera_id])

    # A few cameras (and points) placed absurdly far away by SfM would set the scene scale, learning rates
    # and initial Gaussians for the whole room: leave them out.
    centers = np.array([np.asarray(cam_from_world(img).rotation.matrix()).T @ -np.asarray(cam_from_world(img).translation)
                        for img in images])
    middle = np.median(centers, axis=0)
    dist = np.linalg.norm(centers - middle, axis=1)
    keep = dist <= OUTLIER_FACTOR * max(float(np.median(dist)), 1e-9)
    images = [img for img, k in zip(images, keep) if k]
    frames = [load(img) for img in images]
    if frames:
        frames[0].image  # the photos must match their cameras' sizes (raises otherwise)
    reach = 4 * max(float(dist[keep].max()), 1e-6) + 20 * max(float(np.median(dist)), 1e-6)
    xyz, rgb = [], []
    for point in rec.points3D.values():
        if point.track.length() >= 2 and np.linalg.norm(point.xyz - middle) <= reach:
            xyz.append(point.xyz)
            rgb.append(point.color)
    if (~keep).any():
        print(f"load_dataset: ignored {int((~keep).sum())} outlier cameras", flush=True)
    return frames, np.array(xyz, np.float32), np.array(rgb, np.float32) / 255.0


def split(frames, test_every):
    test = list(range(0, len(frames), test_every)) if len(frames) >= 3 * test_every else []
    train = [i for i in range(len(frames)) if i not in set(test)]
    return train, test


# ---- large spaces: parts --------------------------------------------------------------------------------------
@dataclass
class Part:
    index: int
    frames: list   # indices into the frame list: the frames inside its cell and those looking into it
    cap: int       # its Gaussian budget


def floor_xz(points):
    """Positions on the floor plane (up is -Y after namma.sfm's levelling)."""
    return points[:, [0, 2]].float()


def nearest(xz, centers):
    """For each point, the part whose centre is nearest on the floor plane: its cell (Voronoi)."""
    return torch.cdist(xz, centers.to(xz.device)).argmin(1)


def in_cell(splats, index, centers):
    """The Gaussians whose centre lies in part `index`'s cell (CPU)."""
    inside = nearest(floor_xz(splats["means"].detach()), centers) == index
    return {k: v.detach()[inside].cpu() for k, v in splats.items()}


def observed_points(ws, frames, center, norm):
    """The sparse points each frame observes, in the training (normalised) frame."""
    rec = pycolmap.Reconstruction(ws.dataset / "sparse")
    by_name = {img.name: img for img in rec.images.values()}
    seen = []
    for frame in frames:
        ids = [p.point3D_id for p in by_name[frame.name].points2D if p.has_point3D()]
        xyz = torch.tensor(np.array([rec.points3D[i].xyz for i in ids], np.float32).reshape(-1, 3))
        seen.append((xyz - center) / norm)
    return seen


def _lloyd(cams, centers, rounds=30):
    for _ in range(rounds):
        label = nearest(cams, centers)
        centers = torch.stack([cams[label == j].mean(0) if (label == j).any() else centers[j] for j in range(len(centers))])
    return centers


def plan_parts(trainer, tc):
    """Split a space with more than tc.part_frames frames into parts of about that many: k-means of the camera
    positions on the floor plane, started from consecutive stretches of the walk (frames are in walking order) so
    a stray camera cannot claim a part; a part under a quarter of the target size is folded into its neighbour.
    A metric space whose cameras span less than tc.part_min_extent on the floor is never split.
    A part trains on the frames in its cell and on any frame with a quarter of its observed sparse points in the
    cell. Returns (centres, parts), or (None, []) when one model suffices."""
    frames = trainer.frames
    if tc.strategy != "mcmc" or tc.part_frames <= 0 or len(frames) <= tc.part_frames:
        return None, []
    cams = floor_xz(torch.stack([f.c2w[:3, 3] for f in frames]))
    if trainer.metric and tc.part_min_extent > 0:
        extent = float((torch.quantile(cams, 0.98, dim=0) - torch.quantile(cams, 0.02, dim=0)).max()) * trainer.norm
        if extent < tc.part_min_extent:
            trainer.ws.log(f"{len(frames)} frames, cameras spanning {extent:.1f} m: one model (parts above {tc.part_min_extent:g} m)")
            return None, []
    k = min(tc.max_parts, math.ceil(len(frames) / tc.part_frames))
    centers = _lloyd(cams, torch.stack([cams[chunk].mean(0) for chunk in torch.tensor_split(torch.arange(len(cams)), k)]))
    while len(centers) > 1:
        counts = torch.bincount(nearest(cams, centers), minlength=len(centers))
        if int(counts.min()) >= tc.part_frames // 4:
            break
        small = int(counts.argmin())
        centers = _lloyd(cams, torch.cat([centers[:small], centers[small + 1:]]))
    if len(centers) == 1:
        return None, []
    k, label = len(centers), nearest(cams, centers)
    seen = observed_points(trainer.ws, frames, trainer.center, trainer.norm)
    looks_in = [nearest(floor_xz(pts), centers) if len(pts) else torch.zeros(0, dtype=torch.long) for pts in seen]
    cap = min(trainer.cap, tc.max_splats // k)
    parts = [Part(j, sorted(i for i in range(len(frames)) if label[i] == j or (looks_in[i] == j).float().mean() >= 0.25), cap)
             for j in range(k)]
    return centers, [p for p in parts if p.frames]


def scene_scale(frames):
    centers = torch.stack([f.c2w[:3, 3] for f in frames])
    return float((centers - centers.median(0).values).norm(dim=1).max()) * 1.1 + 1e-6


def normalise(frames, xyz):
    """Move and scale the scene in place so the median camera distance from the median camera centre is 1,
    as gsplat's simple_trainer does (normalize_world_space). Its MCMC position noise is covariance times the
    means learning rate, so in a metric room it would grow with the square of the room's size."""
    centers = torch.stack([f.c2w[:3, 3] for f in frames])
    center = centers.median(0).values
    norm = float((centers - center).norm(dim=1).median().clamp_min(1e-6))
    for f in frames:
        f.c2w = f.c2w.clone()
        f.c2w[:3, 3] = (f.c2w[:3, 3] - center) / norm
        f.depth_scale = f.depth_scale * norm  # depths are read in training units from here on
    xyz -= center.numpy()
    xyz /= norm
    return center, norm


def _agrees(world, f, tolerance):
    """Points not contradicted by frame f's depth prior: out of its view, where it has no depth, or within
    `tolerance` (relative) of the depth it sees there."""
    d = f.depth.float()
    h, w = d.shape
    w2c = torch.linalg.inv(f.c2w)
    cam = world @ w2c[:3, :3].T + w2c[:3, 3]
    z = cam[:, 2]
    sx, sy = w / f.width, h / f.height
    u = (f.K[0, 0] * cam[:, 0] / z.clamp_min(1e-6) + f.K[0, 2]) * sx
    v = (f.K[1, 1] * cam[:, 1] / z.clamp_min(1e-6) + f.K[1, 2]) * sy
    seen = (z > 1e-3) & (u >= 0) & (u < w) & (v >= 0) & (v < h)
    there = torch.zeros_like(z)
    there[seen] = d[v[seen].long(), u[seen].long()]
    return ~seen | (there <= 0) | ((z - there).abs() <= tolerance * there)


def depth_points(frames, ids, voxel, max_depth, limit, seed=0, tolerance=0.03):
    """Starting points from the aligned depth priors: each frame's depth back-projected on a coarse pixel grid, minus
    depth edges (where inverse depth, linear across any flat surface, bends sharply: a depth jump) and far pixels,
    minus points the depth priors of the frames two before and two after contradict (MoGe's shape errors differ
    from frame to frame; agreeing points lie on real surfaces), then one point per voxel and at most `limit`.
    Returns (xyz, rgb) as float32 arrays in the frames' world."""
    points, colours = [], []
    ids = [i for i in ids if frames[i].has_depth]
    for k, i in enumerate(ids):
        f = frames[i]
        d = f.depth.float()
        h, w = d.shape
        step = max(2, int(math.sqrt(h * w / 6000)))
        ys, xs = torch.meshgrid(torch.arange(step, h - step, step), torch.arange(step, w - step, step), indexing="ij")
        z = d[ys, xs]
        inv = torch.where(d > 0, 1.0 / d.clamp_min(1e-6), torch.zeros_like(d))
        bend = torch.maximum((inv[ys, xs - step] - 2 * inv[ys, xs] + inv[ys, xs + step]).abs(),
                             (inv[ys - step, xs] - 2 * inv[ys, xs] + inv[ys + step, xs]).abs())
        neighbours_valid = (d[ys, xs - step] > 0) & (d[ys, xs + step] > 0) & (d[ys - step, xs] > 0) & (d[ys + step, xs] > 0)
        ok = (z > 0) & (z < max_depth) & neighbours_valid & (bend < 0.05 * inv[ys, xs])
        if not ok.any():
            continue
        sx, sy = w / f.width, h / f.height  # the prior may be stored smaller than the image
        u, v, z = xs[ok].float() + 0.5, ys[ok].float() + 0.5, z[ok]
        cam = torch.stack([(u - f.K[0, 2] * sx) / (f.K[0, 0] * sx) * z, (v - f.K[1, 2] * sy) / (f.K[1, 1] * sy) * z, z], -1)
        world = cam @ f.c2w[:3, :3].T + f.c2w[:3, 3]
        keep = torch.ones(len(world), dtype=torch.bool)
        for j in (k - 2, k + 2):
            if 0 <= j < len(ids):
                keep &= _agrees(world, frames[ids[j]], tolerance)
        points.append(world[keep])
        iu = (u[keep] / sx).long().clamp(max=f.width - 1)
        iv = (v[keep] / sy).long().clamp(max=f.height - 1)
        colours.append(f.image[iv, iu].float() / 255.0)
    if not points:
        return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.float32)
    xyz, rgb = torch.cat(points), torch.cat(colours)
    _, cell = torch.unique(torch.floor(xyz / voxel).long(), dim=0, return_inverse=True)
    first = torch.full((int(cell.max()) + 1,), len(xyz), dtype=torch.long).scatter_reduce(0, cell, torch.arange(len(xyz)), "amin")
    xyz, rgb = xyz[first], rgb[first]
    if len(xyz) > limit:
        keep = torch.randperm(len(xyz), generator=torch.Generator().manual_seed(seed))[:limit]
        xyz, rgb = xyz[keep], rgb[keep]
    return xyz.numpy().astype(np.float32), rgb.numpy().astype(np.float32)


IDENTITY_6D = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


def rotation_6d_to_matrix(d6):
    """6D rotation (Zhou et al., CVPR 2019) to a matrix by Gram-Schmidt, as in gsplat's examples/utils.py."""
    a1, a2 = d6[..., :3], d6[..., 3:]
    b1 = F.normalize(a1, dim=-1)
    b2 = F.normalize(a2 - (b1 * a2).sum(-1, keepdim=True) * b1, dim=-1)
    return torch.stack((b1, b2, torch.cross(b1, b2, dim=-1)), dim=-2)


def corrected(c2w, delta):
    """A camera pose with a learned correction (3 translation + 6D rotation) applied in the camera's own frame, as
    gsplat's CameraOptModule applies it."""
    rot = rotation_6d_to_matrix(delta[3:] + torch.tensor(IDENTITY_6D, device=delta.device, dtype=delta.dtype))
    bottom = torch.tensor([[0.0, 0.0, 0.0, 1.0]], device=delta.device, dtype=delta.dtype)
    return c2w @ torch.cat([torch.cat([rot, delta[:3, None]], 1), bottom], 0)


def train_scale(step, steps):
    """Coarse to fine: 1/4 resolution for the first tenth of a pass, 1/2 until 30%, then full."""
    return 0.25 if step < 0.1 * steps else 0.5 if step < 0.3 * steps else 1.0


def scaled_view(frame, scale):
    """The frame's camera at a fraction of its resolution (pixel coordinates scale with the image)."""
    if scale >= 1.0:
        return frame
    width, height = max(8, round(frame.width * scale)), max(8, round(frame.height * scale))
    K = frame.K.clone()
    K[0] *= width / frame.width
    K[1] *= height / frame.height
    return SimpleNamespace(name=frame.name, K=K, c2w=frame.c2w, width=width, height=height, camera=frame.camera)


def init_splats(xyz, rgb, tc, scale, device, faint=0):
    """Gaussians at the starting points; the last `faint` (depth-prior points) start nearly transparent, so any that
    sit off a surface fade and MCMC recycles them instead of leaving haze."""
    from scipy.spatial import cKDTree
    points = torch.from_numpy(xyz)
    dist, _ = cKDTree(xyz).query(xyz, k=4)
    dist_avg = torch.from_numpy(np.sqrt((dist[:, 1:] ** 2).mean(1))).float().clamp_min(1e-7)
    n = len(points)
    shs = torch.zeros(n, (tc.sh_degree + 1) ** 2, 3)
    shs[:, 0] = (torch.from_numpy(rgb) - 0.5) / SH_C0
    params = {
        "means": (points, 1.6e-4 * scale),
        "scales": (torch.log(dist_avg * tc.value("init_scale"))[:, None].repeat(1, 3), 5e-3),
        "quats": (F.normalize(torch.rand(n, 4), dim=-1), 1e-3),
        "opacities": (torch.logit(torch.cat([torch.full((n - faint,), tc.value("init_opacity")),
                                             torch.full((faint,), min(0.1, tc.value("init_opacity")))])), 5e-2),
        "sh0": (shs[:, :1], 2.5e-3),
        "shN": (shs[:, 1:], 2.5e-3 / 20),
    }
    return {k: v for k, (v, _) in params.items()}, {k: lr for k, (_, lr) in params.items()}


def make_optimizers(splats, lrs, selective=False):
    """Adam per parameter; SelectiveAdam (same state, fused kernel) updates only the Gaussians a view saw."""
    if selective:
        return {k: backend().SelectiveAdam([{"params": splats[k], "lr": lrs[k], "name": k}], eps=1e-15, betas=(0.9, 0.999))
                for k in splats}
    return {k: torch.optim.Adam([{"params": splats[k], "lr": lrs[k], "name": k}], eps=1e-15) for k in splats}


def render(splats, frame, sh_degree, device, mode="RGB+ED", c2w=None):
    """c2w: the pose to render from (a corrected pose while training), else the frame's own."""
    viewmat = torch.linalg.inv(frame.c2w.to(device) if c2w is None else c2w)[None]
    colors = torch.cat([splats["sh0"], splats["shN"]], 1)
    renders, alphas, info = backend().rasterization(
        means=splats["means"], quats=splats["quats"], scales=torch.exp(splats["scales"]),
        opacities=torch.sigmoid(splats["opacities"]), colors=colors, viewmats=viewmat, Ks=frame.K.to(device)[None],
        width=frame.width, height=frame.height, sh_degree=sh_degree, render_mode=mode, packed=False,
        rasterize_mode="classic")
    return renders, alphas, info


def _fit(prior, frame):
    """[h, w, c] prior map -> [H, W, c] at the frame's size (nearest, so invalid zeros do not smear)."""
    if prior.shape[:2] == (frame.height, frame.width):
        return prior
    return F.interpolate(prior.permute(2, 0, 1)[None], size=(frame.height, frame.width), mode="nearest")[0].permute(1, 2, 0)


def lambda_at(step, steps, start, end):
    t = min(max(step / max(steps, 1), 0.0), 1.0)
    return start * (end / start) ** t if start > 0 and end > 0 else start


@torch.no_grad()
def exposure_only(A, b):
    """Keep only a brightness gain per frame: each colour map becomes (mean of its diagonal) x identity and its offset
    zero. Phone auto-exposure scales brightness; a full affine map can also shift hue and contrast, and on DL3DV's
    well-exposed frames it cost 2.1 dB held out (7 Dec: ours 31.35, without colour maps 33.48, plain 33.68)."""
    gain = A.diagonal(dim1=-2, dim2=-1).mean(-1)
    A.copy_(gain[:, None, None] * torch.eye(3, device=A.device, dtype=A.dtype))
    b.zero_()


@torch.no_grad()
def gauge_center(param, ids, neutral=None):
    """Shift the training frames' rows of a per-frame correction so that their mean is `neutral` (0 by default).
    A shared offset of every frame's colour map or pose correction is the same as changing the scene itself, and the
    renders a visitor sees (and held-out frames) use no correction: removing it keeps the scene where the photos are."""
    rows = param[ids]
    shift = rows.mean(0) - (0 if neutral is None else neutral)
    param[ids] = rows - shift


def fade_at(step, steps, start):
    """1 until `start` (a fraction of the steps), then linearly down to 0 at the last step (train.fade_start)."""
    t = min(max(step / max(steps, 1), 0.0), 1.0)
    return 1.0 if start >= 1 or t <= start else max(0.0, (1.0 - t) / (1.0 - start))


def ssim_value(a, b):
    return 1.0 - float(backend().ssim_loss(a.permute(0, 3, 1, 2), b.permute(0, 3, 1, 2)))


def color_matched(rgb, gt):
    """The render after the best affine colour map onto the photo (least squares, like gsplat's cc_psnr).
    It removes exposure and white-balance differences, so what is left is detail and geometry error."""
    x = rgb.reshape(-1, 3).double()
    X = torch.cat([x, torch.ones_like(x[:, :1])], 1)
    y = gt.reshape(-1, 3).double()
    W = torch.linalg.solve(X.T @ X + 1e-6 * torch.eye(4, dtype=X.dtype, device=X.device), X.T @ y)
    return (X @ W).float().clamp(0, 1).reshape(rgb.shape)


def psnr_value(a, b):
    return float(-10 * torch.log10(F.mse_loss(a, b).clamp_min(1e-10)))


# ---- quality v2 (6 Dec): budget, length, needles, floaters ----------------------------------------------------------
GAUSSIANS_PER_GIB = 60_000  # ~5.7M on the 96 GB RTX PRO 6000, 1.4M on 24 GB; training at 2880 px used well under this
CARVED_LOGIT = math.log(0.001 / 0.999)  # opacity 0.001: under the 0.005 below which MCMC relocates a Gaussian


def effective_steps(tc, train_frames):
    """Steps per pass: tc.steps, or tc.steps_per_frame per training frame when that is more, at most tc.max_steps."""
    if not tc.steps_per_frame:
        return tc.steps
    by_frames = int(round(tc.steps_per_frame * train_frames / 1000.0)) * 1000
    return max(tc.steps, min(tc.max_steps, by_frames))


def gpu_cap(cap, device):
    """The Gaussian budget: cap, but at most what this GPU holds (GAUSSIANS_PER_GIB)."""
    if not str(device).startswith("cuda") or not torch.cuda.is_available():
        return cap
    gib = torch.cuda.get_device_properties(torch.device(device)).total_memory / 2**30
    return max(100_000, min(cap, int(gib * GAUSSIANS_PER_GIB)))


def erank_penalty(log_scales, eps=1e-5):
    """Mean over Gaussians of max(-log(erank - 1 + eps), 0), erank = exp(entropy of the normalised variances) (Hyung et
    al., NeurIPS 2024): 0 for disks and spheres (erank >= 2), about 11.5 for a needle (erank -> 1)."""
    variances = torch.exp(2 * log_scales)
    q = variances / variances.sum(-1, keepdim=True).clamp_min(1e-30)
    erank = torch.exp(-(q * torch.log(q.clamp_min(1e-30))).sum(-1))
    return torch.clamp(-torch.log(erank - 1 + eps), min=0).mean()


def near_cameras(means, cams, radius):
    """[N] bool: Gaussian centres within `radius` of any camera position (means [N, 3], cams [M, 3], same device)."""
    near = torch.zeros(len(means), dtype=torch.bool, device=means.device)
    if radius <= 0 or not len(means) or not len(cams):
        return near
    lo, hi = cams.min(0).values - radius, cams.max(0).values + radius
    candidates = ((means >= lo) & (means <= hi)).all(1).nonzero().squeeze(1)
    for chunk in candidates.split(max(1024, int(2e7 // len(cams)))):
        near[chunk] = torch.cdist(means[chunk].float(), cams.float()).min(1).values < radius
    return near


class Trainer:
    def __init__(self, ws, cfg, device="cuda", *, dataset=None, partitions=None):
        """Loads the data and prepares training the whole space for train.steps."""
        self.ws, self.cfg, self.tc, self.device = ws, cfg, cfg.train, device
        sparse = ws.dataset / "sparse"
        fingerprint = "".join(sha256_file(p) for p in sorted(sparse.glob("*.bin")))
        self.base_settings = cfg.stage_hash("frames", "sfm", "priors", "train") + ":" + fingerprint[:32]
        self.frames, xyz, rgb = load_dataset(ws) if dataset is None else dataset
        if len(xyz) < 100:
            raise RuntimeError(f"Only {len(xyz)} sparse points to initialise from")
        self.center, self.norm = normalise(self.frames, xyz) if self.tc.normalize_world else (torch.zeros(3), 1.0)
        self.all_train_ids, self.all_test_ids = split(self.frames, self.tc.test_every) if partitions is None else partitions
        self.scale = scene_scale(self.frames)
        self.has_priors = any(f.has_depth for f in self.frames)
        self.metric = self.has_priors and bool((ws.receipt("priors") or {}).get("metrics", {}).get("metric_scale"))
        self.total_steps = effective_steps(self.tc, len(self.all_train_ids))
        self.cap = gpu_cap(self.tc.cap_max, device)
        ws.log(f"train: {self.total_steps:,} steps per pass for {len(self.all_train_ids):,} training frames, up to "
               f"{self.cap:,} Gaussians" + (f" (this GPU's share of the {self.tc.cap_max:,} asked for)" if self.cap < self.tc.cap_max else ""))
        # The camera walked through the space around its positions: nothing solid is there (training units).
        self.cam_centers = torch.stack([f.c2w[:3, 3] for f in self.frames]).to(device)
        self.carve_units = self.tc.carve_radius / self.norm if self.metric and self.tc.carve_radius > 0 else 0.0
        self.carved, self.exported_gaussians = 0, None
        self.start_points = {"sfm": len(xyz), "depth": 0}
        if self.tc.init == "dense" and self.has_priors:
            # The scene is in metres after the priors stage; the normalisation divided everything by self.norm.
            extra, extra_rgb = depth_points(self.frames, self.all_train_ids, self.tc.init_voxel / self.norm, 10.0 / self.norm,
                                            int(self.tc.init_fraction * self.cap))
            xyz, rgb = np.concatenate([xyz, extra]), np.concatenate([rgb, extra_rgb])
            self.start_points["depth"] = len(extra)
        # Positions learn at 1.6e-4 x lr_scale per step (and MCMC's position noise follows that rate).
        self.lr_scale = self.tc.means_lr_scale or self.scale
        if self.lr_scale != self.scale:
            ws.log(f"train: position learning rate at scale {self.lr_scale:.3g} instead of the scene scale {self.scale:.3g}")
        params, self.lrs = init_splats(xyz, rgb, self.tc, self.lr_scale, device, faint=self.start_points["depth"])
        n = len(self.frames)
        # Per-frame pose corrections (3 translation + 6D rotation, zero = SfM pose); held-out frames borrow theirs.
        self.pose = torch.nn.Parameter(torch.zeros(n, 9, device=device)) if self.tc.pose_opt else None
        self.pose_opt = torch.optim.Adam([self.pose], lr=self.tc.pose_opt_lr, weight_decay=self.tc.pose_opt_reg) \
            if self.pose is not None else None
        self.app_A = torch.nn.Parameter(torch.eye(3, device=device).repeat(n, 1, 1))
        self.app_b = torch.nn.Parameter(torch.zeros(n, 3, device=device))
        self.app_opt = torch.optim.Adam([self.app_A, self.app_b], lr=1e-3)
        self.isp, self.isp_opts, self.isp_scheds, self.frozen, self._pixel_cache = None, [], [], False, {}
        if self.tc.ppisp:
            from ppisp import PPISP, PPISPConfig
            self.isp = PPISP(num_cameras=1 + max(f.camera for f in self.frames), num_frames=n,
                             config=PPISPConfig(controller_activation_ratio=PPISP_CONTROLLER_START)).to(device)
            self.isp_opts = self.isp.create_optimizers()
            self.isp_scheds = self.isp.create_schedulers(self.isp_opts, max_optimization_iters=self.total_steps)
        # A part trains in front of a fixed background and starts from trained Gaussians and colours ("warm").
        self.background, self.warm, self.offset = None, False, 0
        self.train_ids, self.test_ids, self.settings = self.all_train_ids, self.all_test_ids, self.base_settings
        self._pool, self._ahead = ThreadPoolExecutor(2), deque()
        self._begin(params, self.cap, ws.train / "ckpt", self.total_steps)

    def _begin(self, params, cap, ckpt_dir, steps, means_lr=1.0):
        """Fresh optimisation state for one pass of `steps` over self.train_ids (positions at means_lr x the usual rate)."""
        self.ckpt_dir, self.steps = ckpt_dir, steps
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        self._ahead.clear()
        self._set_params(params, means_lr)
        start = min(500, steps // 10)
        if self.tc.strategy == "mcmc":
            self.strategy = backend().MCMCStrategy(cap_max=cap, refine_stop_iter=int(steps * 0.83), refine_start_iter=start)
            self.strategy_state = self.strategy.initialize_state()
        else:  # the original 3DGS split/clone/prune schedule, at gsplat simple_trainer's settings
            self.strategy = backend().DefaultStrategy(refine_start_iter=start, refine_stop_iter=steps // 2)
            self.strategy_state = self.strategy.initialize_state(scene_scale=self.scale)
        self.strategy.check_sanity(self.splats, self.optimizers)
        self.step, self.order, self.cursor, self.bad_steps = 0, [], 0, 0
        self.rng = np.random.default_rng(0)

    def _set_params(self, tensors, means_lr=1.0):
        self.splats = torch.nn.ParameterDict({k: torch.nn.Parameter(v.to(self.device).contiguous()) for k, v in tensors.items()})
        self.optimizers = make_optimizers(self.splats, self.lrs, self.tc.visible_adam)
        for group in self.optimizers["means"].param_groups:
            group["lr"] *= means_lr
        self.scheduler = torch.optim.lr_scheduler.ExponentialLR(self.optimizers["means"], gamma=0.01 ** (1.0 / self.steps))

    def draw(self, frame, sh_degree, mode="RGB+ED", c2w=None):
        """Render this pass's Gaussians, with a part's fixed background among them."""
        if self.background is None:
            return render(self.splats, frame, sh_degree, self.device, mode, c2w)
        return render({k: torch.cat([v, self.background[k]]) for k, v in self.splats.items()}, frame, sh_degree, self.device,
                      mode, c2w)

    def camera(self, index):
        """The pose to render frame `index` from: its SfM pose with its learned correction. A held-out frame has no
        correction of its own and takes the mean of the nearest training frames before and after it in the same video
        (a video's pose errors drift smoothly), so its score is not hurt by the training frames having moved."""
        c2w = self.frames[index].c2w.to(self.device)
        if self.pose is None:
            return c2w
        if index in self._train_set:
            return corrected(c2w, self.pose[index])
        video = self.frames[index].name.split("_", 1)[0]
        same = self._train_by_video.get(video, [])
        at = bisect.bisect_left(same, index)
        around = [same[k] for k in (at - 1, at) if 0 <= k < len(same)]
        return corrected(c2w, self.pose[around].mean(0).detach()) if around else c2w

    @property
    def _train_set(self):
        if getattr(self, "_train_cache", None) is None:
            by_video = {}
            for i in self.all_train_ids:
                by_video.setdefault(self.frames[i].name.split("_", 1)[0], []).append(i)
            self._train_cache = (set(self.all_train_ids), by_video)
        return self._train_cache[0]

    @property
    def _train_by_video(self):
        self._train_set  # builds the cache
        return self._train_cache[1]

    # ---- parts ------------------------------------------------------------------------------------
    def focus(self, part, centers, whole, folder, steps, offset):
        """Train one part next: it starts from the whole-space Gaussians in its cell or within a margin of it (15% of
        the typical distance between part centres); the rest of the space is a fixed background. False when the part
        has nothing to train (no Gaussians near its cell, or no training frames)."""
        xz = floor_xz(whole["means"])
        dist = torch.cdist(xz, centers)
        gaps = torch.cdist(centers, centers) + torch.eye(len(centers)) * 1e9
        near = dist[:, part.index] - dist.min(1).values <= 0.15 * float(gaps.min(1).values.median())
        member = set(part.frames)
        train_ids = [i for i in self.all_train_ids if i in member]
        if not near.any() or not train_ids:
            return False
        self.background = {k: v[~near].to(self.device) for k, v in whole.items()}
        self.train_ids, self.test_ids = train_ids, [i for i in self.all_test_ids if i in member]
        self.warm, self.offset = True, offset
        # Positions learn at a rate set by this part's own extent, as if it were a scene of its own (large-scene
        # splatting trains blocks this way). The whole walk's extent set it 30 Nov: on the 6,016-frame Gyan Mandir walk
        # (scene scale 6.84) every part's held-out PSNR fell while the rate was high and rose only as it decayed.
        local = min(1.0, max(0.1, scene_scale([self.frames[i] for i in part.frames]) / self.scale))
        signature = hashlib.sha256(json.dumps([centers.tolist(), part.frames, round(local, 4)]).encode()).hexdigest()[:16]
        self.settings = f"{self.base_settings}:part{part.index}:{signature}"
        self._begin({k: v[near] for k, v in whole.items()}, part.cap, folder / "ckpt", steps, means_lr=local)
        self.ws.log(f"part {part.index + 1}: {len(train_ids)} training frames, positions at {local:.2f}x the "
                    f"whole-space learning rate (its own extent)")
        return True

    def merge(self, pieces):
        """Back to the whole space, holding the parts' Gaussians together (for evaluation and export)."""
        self.background, self.warm = None, False
        self.train_ids, self.test_ids, self.settings = self.all_train_ids, self.all_test_ids, self.base_settings
        self._set_params({k: torch.cat([p[k] for p in pieces]) for k in pieces[0]})

    def unite(self, folder, steps, offset):
        """After the merge: every Gaussian trains on every training frame, so that the seams between parts, and what a
        part grew to hide its frozen neighbour's errors, are corrected. The Gaussians are trained already: positions
        move at a tenth of the usual rate, none are added (MCMC only recycles dead ones) and colours stay fixed."""
        merged = self.snapshot()
        self.background, self.warm, self.offset = None, True, offset
        self.train_ids, self.test_ids = self.all_train_ids, self.all_test_ids
        self.settings = f"{self.base_settings}:joint"
        self._begin(merged, len(merged["means"]), folder / "ckpt", steps, means_lr=0.1)

    # ---- checkpoints ----------------------------------------------------------------------
    def save(self):
        path = self.ckpt_dir / f"step_{self.step:06d}.pt"
        state = {"step": self.step, "splats": {k: v.detach().cpu() for k, v in self.splats.items()},
                 "optimizers": {k: o.state_dict() for k, o in self.optimizers.items()},
                 "scheduler": self.scheduler.state_dict(), "strategy_state": self.strategy_state,
                 "app": {"A": self.app_A.detach().cpu(), "b": self.app_b.detach().cpu(), "opt": self.app_opt.state_dict()},
                 "isp": None if self.isp is None else {"model": self.isp.state_dict(), "opts": [o.state_dict() for o in self.isp_opts],
                                                       "scheds": [s.state_dict() for s in self.isp_scheds]},
                 "pose": None if self.pose is None else {"delta": self.pose.detach().cpu(), "opt": self.pose_opt.state_dict()},
                 "order": self.order, "cursor": self.cursor, "rng": self.rng.bit_generator.state,
                 "torch_rng": torch.get_rng_state(), "cuda_rng": torch.cuda.get_rng_state_all() if torch.cuda.is_available() else None,
                 "frames": [f.name for f in self.frames], "settings": self.settings}
        tmp = path.with_suffix(".tmp")
        torch.save(state, tmp)
        tmp.replace(path)
        older = sorted(p for p in self.ckpt_dir.glob("step_*.pt") if p != path and int(p.stem[5:]) < self.step)
        for old in older[:-1]:  # keep this one and the previous one
            old.unlink(missing_ok=True)
        return path

    def resume(self):
        ckpts = sorted(self.ckpt_dir.glob("step_*.pt"))
        for path in reversed(ckpts):
            try:
                state = torch.load(path, map_location="cpu", weights_only=False)
            except Exception as error:  # a checkpoint cut off by a shutdown
                self.ws.log(f"Skipping unreadable checkpoint {path.name}: {error}")
                continue
            if state.get("frames") != [f.name for f in self.frames] or state.get("settings") != self.settings:
                self.ws.log(f"Removing checkpoint {path.name}: it belongs to different frames/settings")
                path.unlink(missing_ok=True)
                continue
            self._set_params(state["splats"])
            for k, opt in self.optimizers.items():
                opt.load_state_dict(state["optimizers"][k])
            self.scheduler.load_state_dict(state["scheduler"])
            self.strategy_state = {k: (v.to(self.device) if torch.is_tensor(v) else v) for k, v in state["strategy_state"].items()}
            with torch.no_grad():
                self.app_A.copy_(state["app"]["A"])
                self.app_b.copy_(state["app"]["b"])
            self.app_opt.load_state_dict(state["app"]["opt"])
            if self.pose is not None and state.get("pose"):
                self.set_pose(state["pose"]["delta"])
                self.pose_opt.load_state_dict(state["pose"]["opt"])
            if self.isp is not None:
                self.isp.load_state_dict(state["isp"]["model"])
                for opt, saved in zip(self.isp_opts, state["isp"]["opts"]):
                    opt.load_state_dict(saved)
                for sched, saved in zip(self.isp_scheds, state["isp"]["scheds"]):
                    sched.load_state_dict(saved)
            self.order, self.cursor = state["order"], state["cursor"]
            self.rng.bit_generator.state = state["rng"]
            torch.set_rng_state(state["torch_rng"])
            if state.get("cuda_rng") is not None and torch.cuda.is_available():
                torch.cuda.set_rng_state_all(state["cuda_rng"])
            self.step = state["step"]
            self.ws.log(f"Resumed training at step {self.step} from {path.name} ({len(self.splats['means'])} Gaussians)")
            return True
        return False

    def set_pose(self, delta):
        if self.pose is not None and delta is not None:
            with torch.no_grad():
                self.pose.copy_(delta.to(self.device))

    # ---- one optimisation step ---------------------------------------------------------------
    def _read(self, index):
        frame = self.frames[index]
        return frame.image, frame.depth, frame.normal

    def _next_view(self):
        """The next training frame with its photo and priors; the frames after it are read in the background."""
        while len(self._ahead) < PREFETCH:
            index = self._next_frame()
            self._ahead.append((index, self._pool.submit(self._read, index)))
        index, pending = self._ahead.popleft()
        return index, pending.result()

    def _next_frame(self):
        if self.cursor >= len(self.order):
            self.order = [int(i) for i in self.rng.permutation(self.train_ids)]
            self.cursor = 0
        index = self.order[self.cursor]
        self.cursor += 1
        return index

    def _pixels(self, frame):
        """Pixel centres [H, W, 2] for PPISP's vignetting."""
        key = (frame.width, frame.height)
        if key not in self._pixel_cache:
            y, x = torch.meshgrid(torch.arange(frame.height, device=self.device) + 0.5,
                                  torch.arange(frame.width, device=self.device) + 0.5, indexing="ij")
            self._pixel_cache[key] = torch.stack([x, y], dim=-1)
        return self._pixel_cache[key]

    def apply_isp(self, rgb, frame, index=None):
        """PPISP on a [1, H, W, 3] render: a training frame's own corrections, or (index None) the controller's prediction."""
        return self.isp(rgb=rgb[0], pixel_coords=self._pixels(frame), resolution=(frame.width, frame.height),
                        camera_idx=frame.camera, frame_idx=index)[None]

    def train_step(self):
        tc, step = self.tc, self.step
        if self.isp is not None and not self.frozen and step >= int(PPISP_CONTROLLER_START * self.steps):
            # Only PPISP's controller learns from here on (it learns to predict corrections for new views).
            for p in self.splats.values():
                p.requires_grad_(False)
            self.frozen = True
            self.ws.log(f"step {step}: Gaussians frozen; PPISP controller distillation")
        index, (image, depth_prior, normal_prior) = self._next_view()
        frame = self.frames[index]
        c2w = self.camera(index)
        scale = train_scale(step, self.steps) if tc.coarse_to_fine and not self.warm else 1.0
        view = scaled_view(frame, scale)
        gt = image.to(self.device, non_blocking=True).float()[None] / 255.0
        if scale < 1.0:
            gt = F.interpolate(gt.permute(0, 3, 1, 2), size=(view.height, view.width), mode="area").permute(0, 2, 3, 1)
        sh_degree = tc.sh_degree if self.warm else min(step // tc.sh_degree_interval, tc.sh_degree)
        renders, alphas, info = self.draw(view, sh_degree, c2w=c2w)
        if self.tc.strategy != "mcmc" and not self.frozen:  # frozen Gaussians have no gradients to record
            self.strategy.step_pre_backward(self.splats, self.optimizers, self.strategy_state, step, info)
        rgb, depth = renders[..., :3], renders[..., 3:4]
        if self.isp is not None:
            rgb = self.apply_isp(rgb, view, index)
        elif tc.appearance and (self.warm or step >= 1000):  # a part uses the whole pass's colours, fixed
            rgb = torch.einsum("bhwc,dc->bhwd", rgb, self.app_A[index]) + self.app_b[index]
        rgb_c = rgb.clamp(0, 1)
        l1 = (rgb - gt).abs().mean()
        loss = (1 - tc.ssim_lambda) * l1 + tc.ssim_lambda * backend().ssim_loss(rgb_c.permute(0, 3, 1, 2), gt.permute(0, 3, 1, 2))
        terms = {"l1": l1.item()}
        fade = fade_at(step, self.steps, tc.fade_start)  # priors and the needle penalty give way to the photos late on
        if depth_prior is not None and not self.frozen and fade > 0:
            prior = _fit(depth_prior.to(self.device).float()[..., None], view)[None]
            valid = (prior > 0) & (depth > 1e-4) & (alphas > 0.5)
            if valid.sum() > 100:
                depth_loss = (torch.log(depth[valid]) - torch.log(prior[valid])).abs().mean()
                loss = loss + fade * lambda_at(step, self.steps, tc.depth_lambda, tc.depth_lambda_end) * depth_loss
                terms["depth"] = depth_loss.item()
            if normal_prior is not None and step >= tc.normal_start:
                normal_world = backend().depth_to_normal(depth, c2w[None], view.K.to(self.device)[None])
                prior_n = _fit(normal_prior.to(self.device).float(), view) @ c2w[:3, :3].detach().T
                h, w = normal_world.shape[1:3]
                if (h, w) != prior_n.shape[:2]:  # some depth_to_normal versions crop the border
                    dy, dx = (prior_n.shape[0] - h) // 2, (prior_n.shape[1] - w) // 2
                    prior_n = prior_n[dy:dy + h, dx:dx + w]
                    valid_n = valid[0, dy:dy + h, dx:dx + w, 0]
                else:
                    valid_n = valid[0, ..., 0]
                if valid_n.sum() > 100:
                    cos = (F.normalize(normal_world[0], dim=-1) * prior_n).sum(-1).abs()
                    normal_loss = (1 - cos[valid_n]).mean()
                    loss = loss + fade * tc.normal_lambda * normal_loss
                    terms["normal"] = normal_loss.item()
        if tc.value("opacity_reg") and not self.frozen:
            loss = loss + tc.value("opacity_reg") * torch.sigmoid(self.splats["opacities"]).mean()
        if tc.value("scale_reg") and not self.frozen:
            loss = loss + tc.value("scale_reg") * torch.exp(self.splats["scales"]).mean()
        if tc.erank_lambda and not self.frozen and fade > 0:
            erank = erank_penalty(self.splats["scales"])
            loss = loss + fade * tc.erank_lambda * erank
            terms["erank"] = erank.item()
        if self.isp is not None:
            loss = loss + self.isp.get_regularization_loss()
        elif tc.appearance and step >= 1000 and not self.warm:
            loss = loss + 1e-2 * ((self.app_A[index] - torch.eye(3, device=self.device)).square().mean() + self.app_b[index].square().mean())

        if not torch.isfinite(loss):
            return self._skip(f"non-finite loss {terms}")
        loss.backward()
        bad = [k for k, p in self.splats.items() if p.grad is not None and not torch.isfinite(p.grad).all()]
        if bad:
            return self._skip(f"non-finite gradients in {bad}")
        if not self.frozen:
            if tc.visible_adam:
                radii = info["radii"] if info["radii"].dim() == 2 else info["radii"].amax(-1)  # [C, N] (newer gsplat: per axis)
                seen = (radii[:, : len(self.splats["means"])] > 0).any(0)  # this pass's Gaussians come first (draw)
            for opt in self.optimizers.values():
                opt.step(seen) if tc.visible_adam else opt.step()
                opt.zero_grad(set_to_none=True)
            if self.pose_opt is not None:
                self.pose_opt.step()
                if tc.gauge_fix:
                    gauge_center(self.pose, self.train_ids)
        if self.pose_opt is not None:
            self.pose_opt.zero_grad(set_to_none=True)
        if self.isp is not None:
            for opt in self.isp_opts:
                opt.step()
                opt.zero_grad(set_to_none=True)
            for sched in self.isp_scheds:
                sched.step()
        elif tc.appearance and step >= 1000 and not self.warm:
            self.app_opt.step()
            if tc.appearance_mode == "exposure":
                exposure_only(self.app_A, self.app_b)
            if tc.gauge_fix:
                gauge_center(self.app_A, self.train_ids, torch.eye(3, device=self.device))
                gauge_center(self.app_b, self.train_ids)
        self.app_opt.zero_grad(set_to_none=True)
        self.scheduler.step()
        if self.frozen:
            pass  # no densification, relocation or noise on frozen Gaussians
        elif tc.strategy == "mcmc":
            self.strategy.step_post_backward(self.splats, self.optimizers, self.strategy_state, step, info,
                                             lr=self.scheduler.get_last_lr()[0])
        else:
            self.strategy.step_post_backward(self.splats, self.optimizers, self.strategy_state, step, info, packed=False)
            if len(self.splats["means"]) > tc.max_gaussians and self.strategy.refine_stop_iter > step:
                self.strategy.refine_stop_iter = step
                self.ws.log(f"step {step}: {len(self.splats['means']):,} Gaussians, densification stopped (max_gaussians)")
        self.bad_steps = 0
        self.step += 1
        if self.carve_units and not self.frozen and self.step % tc.carve_every == 0 and self.step < self.strategy.refine_stop_iter:
            self.carved += self.carve()
            if self.step % 5000 == 0:
                self.ws.log(f"step {self.step}: {self.carved:,} floaters near the camera path made transparent so far")
        terms["loss"] = loss.item()
        terms["psnr"] = (-10 * torch.log10(F.mse_loss(rgb_c.detach(), gt).clamp_min(1e-10))).item()
        return terms

    def _skip(self, reason):
        for opt in list(self.optimizers.values()) + [self.app_opt] + list(self.isp_opts) + ([self.pose_opt] if self.pose_opt else []):
            opt.zero_grad(set_to_none=True)
        self.bad_steps += 1
        self.ws.log(f"step {self.step}: skipped, {reason}")
        if self.bad_steps >= self.tc.max_bad_steps:
            raise RuntimeError(f"{self.bad_steps} consecutive non-finite steps at step {self.step}: {reason}")
        self.step += 1
        return None

    # ---- evaluation / previews ------------------------------------------------------------------
    @torch.no_grad()
    def evaluate(self, lpips=False):
        """Scores on held-out frames. psnr/ssim compare the plain render, which is what the web viewer shows;
        cc_psnr/cc_ssim compare it after the best colour map onto the photo, so exposure differences between
        frames do not count; isp_psnr (PPISP runs) applies the colour corrections PPISP predicts for a new view;
        lpips (final scores only, AlexNet, lower is better) is the perceptual distance papers report.
        depth_err / depth_bad (frames with a depth prior): median |log(rendered depth / prior depth)| and the share of
        pixels more than 25% off. Held-out frames sit on the filmed path, so colour scores miss the haze and floaters
        seen when walking elsewhere (11 Dec: the plain recipe raised the classroom's PSNR and looked worse off the
        path); misplaced splats show up in depth even where the colours match."""
        ids = self.test_ids or self.train_ids[:: max(1, len(self.train_ids) // 20)]
        scores = {key: [] for key in ("psnr", "ssim", "cc_psnr", "cc_ssim", "isp_psnr", "lpips", "depth_err", "depth_bad")}
        perceptual = _lpips_model(self.device) if lpips else None
        for i in ids:
            frame = self.frames[i]
            renders, alphas, _ = self.draw(frame, self.tc.sh_degree, mode="RGB+ED", c2w=self.camera(i))
            raw = renders[..., :3]
            prior = frame.depth if frame.has_depth else None
            if prior is not None:
                h, w = prior.shape
                rendered = torch.nn.functional.interpolate(renders[..., 3][None].float(), size=(h, w), mode="area")[0, 0]
                solid = torch.nn.functional.interpolate(alphas[..., 0][None].float(), size=(h, w), mode="area")[0, 0] > 0.5
                ref = prior.to(self.device).float()
                valid = solid & (ref > 0) & (rendered > 0)
                if valid.sum() > 100:
                    err = torch.abs(torch.log(rendered[valid] / ref[valid]))
                    scores["depth_err"].append(float(err.median()))
                    scores["depth_bad"].append(float((err > np.log(1.25)).float().mean()))
            rgb = raw.clamp(0, 1)
            gt = frame.image.to(self.device).float()[None] / 255.0
            scores["psnr"].append(psnr_value(rgb, gt))
            scores["ssim"].append(ssim_value(rgb, gt))
            matched = color_matched(rgb, gt)
            scores["cc_psnr"].append(psnr_value(matched, gt))
            scores["cc_ssim"].append(ssim_value(matched, gt))
            if self.isp is not None:
                scores["isp_psnr"].append(psnr_value(self.apply_isp(raw, frame).clamp(0, 1), gt))
            if perceptual is not None:
                scores["lpips"].append(float(perceptual(rgb.permute(0, 3, 1, 2) * 2 - 1, gt.permute(0, 3, 1, 2) * 2 - 1)))
        result = {"views": len(ids), "held_out": bool(self.test_ids)}
        result.update({key: float(np.mean(values)) for key, values in scores.items() if values})
        return result

    @torch.no_grad()
    def preview(self):
        index = (self.test_ids or self.train_ids)[0]
        frame = self.frames[index]
        renders, alphas, _ = self.draw(frame, self.tc.sh_degree, c2w=self.camera(index))
        rgb = (renders[0, ..., :3].clamp(0, 1) * 255).byte().cpu().numpy()
        depth = renders[0, ..., 3].cpu().numpy()
        valid = alphas[0, ..., 0].cpu().numpy() > 0.5
        lo, hi = np.percentile(depth[valid], [2, 98]) if valid.any() else (0, 1)
        depth_img = cv2.applyColorMap((np.clip((depth - lo) / max(hi - lo, 1e-6), 0, 1) * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
        canvas = np.concatenate([frame.image.numpy()[..., ::-1], rgb[..., ::-1], depth_img], axis=1)
        scale = min(1.0, 2400 / canvas.shape[1])
        canvas = cv2.resize(canvas, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        path = self.ws.train / "previews" / f"step_{self.offset + self.step:06d}.jpg"  # across passes, in order
        path.parent.mkdir(exist_ok=True)
        cv2.imwrite(str(path), canvas, [cv2.IMWRITE_JPEG_QUALITY, 88])
        return path

    def pose_state(self):
        return None if self.pose is None else self.pose.detach().cpu().clone()

    def snapshot(self):
        return {k: v.detach().cpu().clone() for k, v in self.splats.items()}

    def restore(self, splats):
        with torch.no_grad():
            for k, v in splats.items():
                self.splats[k].data = v.to(self.device)

    def state_snapshot(self):
        """What a rollback brings back: the Gaussians, the pose corrections and the colour maps, on the CPU."""
        return {"splats": self.snapshot(), "pose": self.pose_state(),
                "app": (self.app_A.detach().cpu().clone(), self.app_b.detach().cpu().clone())}

    def restore_state(self, state):
        self.restore(state["splats"])
        self.set_pose(state["pose"])
        with torch.no_grad():
            self.app_A.copy_(state["app"][0].to(self.device))
            self.app_b.copy_(state["app"][1].to(self.device))

    def rollback(self, state, factor=0.5):
        """Back to an earlier, better point of this pass (state_snapshot), with positions learning at `factor` x the
        rate they had reached and fresh optimiser moments. MCMC's position noise follows that rate, so it calms down
        too. Returns the new position rate."""
        rate = self.scheduler.get_last_lr()[0] * factor
        self._set_params(state["splats"])
        for group in self.optimizers["means"].param_groups:
            group["lr"] = group["initial_lr"] = rate
        self.scheduler = torch.optim.lr_scheduler.ExponentialLR(self.optimizers["means"], gamma=0.01 ** (1.0 / self.steps))
        self.strategy_state = (self.strategy.initialize_state() if self.tc.strategy == "mcmc"
                               else self.strategy.initialize_state(scene_scale=self.scale))
        self.strategy.check_sanity(self.splats, self.optimizers)
        self.set_pose(state["pose"])
        with torch.no_grad():
            self.app_A.copy_(state["app"][0].to(self.device))
            self.app_b.copy_(state["app"][1].to(self.device))
        return rate

    @torch.no_grad()
    def carve(self):
        """Make this pass's Gaussians within carve_radius of any camera position transparent: the camera walked through
        that space, so they are floaters, and MCMC relocates them to where the photos need them. Returns how many."""
        near = near_cameras(self.splats["means"].detach(), self.cam_centers, self.carve_units)
        near &= self.splats["opacities"].detach() > CARVED_LOGIT  # count each only once
        n = int(near.sum())
        if n:
            self.splats["opacities"].data[near] = CARVED_LOGIT
        return n

    def export_final(self):
        """final.pt is in the dataset's (metric) world, whatever the training normalisation. Gaussians that are all but
        transparent, or sit where the camera walked (carve_radius), are left out."""
        splats = self.snapshot()
        keep = torch.sigmoid(splats["opacities"]) >= 0.005
        if self.carve_units:
            keep &= ~near_cameras(splats["means"].to(self.device), self.cam_centers, self.carve_units).cpu()
        self.exported_gaussians = int(keep.sum())
        if self.exported_gaussians < len(keep):
            self.ws.log(f"export: {len(keep) - self.exported_gaussians:,} of {len(keep):,} Gaussians left out (transparent, "
                        f"or within {self.tc.carve_radius:g} m of the camera path)")
            splats = {k: v[keep] for k, v in splats.items()}
        splats["means"] = splats["means"] * self.norm + self.center
        splats["scales"] = splats["scales"] + math.log(self.norm)
        path = self.ws.train / "final.pt"
        torch.save({"splats": splats, "sh_degree": self.tc.sh_degree}, path)
        return path


_LPIPS = {}


def _lpips_model(device):
    """LPIPS (BSD-2, AlexNet) if it can be loaded here; scores without it otherwise."""
    if device not in _LPIPS:
        try:
            import lpips
            _LPIPS[device] = lpips.LPIPS(net="alex", verbose=False).to(device).eval()
        except Exception as error:
            print(f"LPIPS unavailable ({type(error).__name__}: {error})", flush=True)
            _LPIPS[device] = None
    return _LPIPS[device]


def optimise(trainer, ws, label, done, passes, later_steps, on_checkpoint=None):
    """One pass of trainer.steps: progress (`done` of `passes` passes finished, `later_steps` still to come after this
    one), previews, checkpoints with held-out scores, and the best step kept when the last one is clearly worse.
    Returns (eval history, the step restored or None)."""
    tc, steps = trainer.tc, trainer.steps
    log_path = ws.train / "metrics.jsonl"
    last_report = time.time()
    window, history, best = [], [], None  # best = (held-out PSNR, step, state_snapshot on CPU)
    falls, rollbacks, held_out = 0, 0, ""
    while trainer.step < steps:
        terms = trainer.train_step()
        if terms:
            window.append(terms)
        step = trainer.step
        if step % 100 == 0 or step == steps:
            if window:
                mean = {k: float(np.mean([t[k] for t in window if k in t])) for k in window[-1]}
                elapsed = time.time() - last_report
                record = {"pass": label, "step": step, "gaussians": len(trainer.splats["means"]), **mean,
                          "steps_per_s": round(len(window) / max(elapsed, 1e-6), 2)}
                with open(log_path, "a") as f:
                    f.write(json.dumps(record) + "\n")
                remaining = (steps - step + later_steps) / max(record["steps_per_s"], 1e-6)
                ws.status(stage="train", progress=(done + step / steps) / passes,
                          message=f"{label}: step {step}/{steps}, {record['gaussians']:,} Gaussians, PSNR {mean.get('psnr', 0):.2f}"
                                  f"{held_out}, ~{remaining / 60:.0f} min left")
                window, last_report = [], time.time()
        if step % tc.preview_every == 0 and step < steps:
            trainer.preview()
        if step % tc.checkpoint_every == 0 and step < steps:
            path = trainer.save()
            if on_checkpoint:
                on_checkpoint(path, step)
            score = trainer.evaluate()
            history.append({"pass": label, "step": step, "psnr": round(score["psnr"], 2), "ssim": round(score["ssim"], 4),
                            "cc_psnr": round(score["cc_psnr"], 2)})
            with open(log_path, "a") as f:
                f.write(json.dumps({"eval": history[-1]}) + "\n")
            if best is None or score["psnr"] > best[0]:
                best, falls = (score["psnr"], step, trainer.state_snapshot()), 0
            elif score["psnr"] < best[0] - tc.collapse_drop:
                falls += 1
                ws.log(f"WARNING {label}: held-out PSNR fell from {best[0]:.1f} dB (step {best[1]}) to {score['psnr']:.1f} dB at step {step}")
                if collapsing(falls, best[0] - score["psnr"], tc.collapse_drop):
                    if rollbacks >= tc.max_rollbacks:
                        ws.log(f"WARNING {label}: still falling after {rollbacks} rollbacks; stopping this pass at step {step} "
                               f"and keeping the step {best[1]} model")
                        history.append({"pass": label, "step": step, "stopped": True})
                        break
                    rate = trainer.rollback(best[2])
                    rollbacks, falls = rollbacks + 1, 0
                    ws.log(f"WARNING {label}: collapsing; back to the step {best[1]} model with positions at half the rate "
                           f"({rate:.3g}); rollback {rollbacks} of {tc.max_rollbacks}")
                    history.append({"pass": label, "step": step, "rollback_to": best[1], "means_lr": rate})
            else:
                falls = 0
            held_out = f", held-out {score['psnr']:.1f} dB (best {best[0]:.1f})"
    trainer.preview()
    last = trainer.evaluate()["psnr"]
    if best is not None and best[0] > last + 0.5:
        ws.log(f"{label}: keeping the step {best[1]} model (held-out PSNR {best[0]:.1f} dB) instead of the last one ({last:.1f} dB)")
        trainer.restore_state(best[2])
        return history, best[1]
    return history, None


def collapsing(falls, drop, threshold):
    """A pass is collapsing when the held-out score stays more than `threshold` dB under its best at two checks in a
    row, or falls twice that far at once (a multi-room walk, 6 Dec: 17.9 dB at step 2,500, then 10-13 dB to the end; the
    church as one model, 7 Dec: 15.9 dB best, 11.3 dB at the end)."""
    return falls >= 2 or drop > 2 * threshold


def _saved(path, trainer):
    """A whole-space model or part finished earlier for these frames and settings, else None."""
    if not path.exists():
        return None
    state = torch.load(path, map_location="cpu", weights_only=False)
    return state if state.get("settings") == trainer.settings and state.get("frames") == [f.name for f in trainer.frames] else None


def _joint_pass(trainer, ws, history, passes):
    """The pass with all parts together. False when it ran out of GPU memory: the space then keeps the parts as they
    were trained (a multi-room walk, 8 Dec: four parts trained, then the joint pass asked for 17.8 GiB more with 90 GiB in use
    and the whole build failed after 2.5 hours)."""
    try:
        history += optimise(trainer, ws, "all parts together", passes - 1, passes, 0)[0]
        return True
    except torch.cuda.OutOfMemoryError as error:
        reason = str(error).split(". ")[0]
    trainer.splats = trainer.optimizers = trainer.strategy_state = None  # free the failed pass before the merge
    torch.cuda.empty_cache()
    ws.log(f"WARNING all parts together: out of GPU memory ({reason}); the space keeps the parts as trained, "
           f"without the joint pass")
    history.append({"pass": "all parts together", "out_of_memory": True})
    return False


def run(ws, cfg, on_checkpoint=None, on_saved=None):
    """Train the space, in parts when it is large (module docstring). on_checkpoint(path, step) receives the whole
    pass's checkpoints and on_saved(path) each finished whole-space model and part, for the Drive backup."""
    torch.manual_seed(0)
    tc, started = cfg.train, time.time()
    (ws.train / "metrics.jsonl").touch()
    (ws.train / "low-score.json").unlink(missing_ok=True)  # written below when the score check stops the build
    trainer = Trainer(ws, cfg)
    centers, parts = plan_parts(trainer, tc)
    names = [f.name for f in trainer.frames]
    steps = trainer.total_steps
    joint = (steps // 2 if tc.joint_steps is None else tc.joint_steps) if parts else 0
    if parts:
        if trainer.isp is not None:
            ws.log("Training in parts uses the per-frame colour correction; PPISP is left out")
            trainer.isp, trainer.isp_opts, trainer.isp_scheds = None, [], []
        trainer._begin(trainer.snapshot(), trainer.cap, ws.train / "ckpt", steps // 2)
        ws.log(f"{len(names)} frames: the whole space ({steps // 2} steps), then {len(parts)} parts of up to "
               f"{parts[0].cap:,} Gaussians ({[len(p.frames) for p in parts]} frames), then all together ({joint} steps)")
    passes = [trainer.steps] + [steps] * len(parts) + ([joint] if joint else [])
    whole_path = ws.train / "whole.pt"
    whole = _saved(whole_path, trainer) if parts else None
    if whole:
        ws.log("whole space: already trained")
        trainer._set_params(whole["splats"])
        trainer.set_pose(whole.get("pose"))
        with torch.no_grad():
            trainer.app_A.copy_(whole["app"]["A"])
            trainer.app_b.copy_(whole["app"]["b"])
        history, exported = whole["history"], None
    else:
        trainer.resume()
        history, exported = optimise(trainer, ws, "whole space" if parts else "training", 0, len(passes), sum(passes[1:]), on_checkpoint)
        if parts:
            torch.save({"splats": trainer.snapshot(), "app": {"A": trainer.app_A.detach().cpu(), "b": trainer.app_b.detach().cpu()},
                        "pose": trainer.pose_state(), "settings": trainer.settings, "frames": names, "history": history}, whole_path)
            if on_saved:
                on_saved(whole_path)
    part_metrics = []
    if parts:
        base, pieces = trainer.snapshot(), []
        for n, part in enumerate(parts, 1):
            label, path = f"part {n} of {len(parts)}", ws.train / "parts" / f"part_{part.index:02d}.pt"
            if not trainer.focus(part, centers, base, path.parent / f"p{part.index:02d}", steps, sum(passes[:n])):
                ws.log(f"WARNING {label}: nothing to train there; its cell keeps the whole-space model")
                pieces.append(in_cell(base, part.index, centers))
                part_metrics.append({"frames": len(part.frames), "gaussians": len(pieces[-1]["means"]), "trained": False})
                continue
            done = _saved(path, trainer)
            if done:
                ws.log(f"{label}: already trained")
                trainer.set_pose(done.get("pose"))  # the corrections as this part left them
            else:
                trainer.resume()
                history += optimise(trainer, ws, label, n, len(passes), sum(passes[n + 1:]))[0]
                done = {"splats": in_cell(trainer.splats, part.index, centers), "pose": trainer.pose_state(),
                        "settings": trainer.settings, "frames": names}
                torch.save(done, path)
                if on_saved:
                    on_saved(path)
            pieces.append(done["splats"])
            part_metrics.append({"frames": len(part.frames), "gaussians": len(done["splats"]["means"]), "trained": True})
        trainer.merge(pieces)
        if joint:
            path = ws.train / "joint.pt"
            trainer.unite(path.parent / "joint", joint, sum(passes[:-1]))
            done = _saved(path, trainer)
            if done:
                ws.log("all parts together: already trained")
                trainer._set_params(done["splats"])
                trainer.set_pose(done.get("pose"))
            else:
                ws.log(f"all parts together: {joint} steps, {len(trainer.splats['means']):,} Gaussians, "
                       f"{len(trainer.train_ids)} training frames")
                trainer.resume()
                if _joint_pass(trainer, ws, history, len(passes)):
                    torch.save({"splats": trainer.snapshot(), "pose": trainer.pose_state(), "settings": trainer.settings,
                                "frames": names}, path)
                    if on_saved:
                        on_saved(path)
                else:
                    trainer.merge(pieces)
        trainer.preview()
        exported = None  # a best step of the whole pass says nothing about the merged parts
    metrics = trainer.evaluate(lpips=True)
    if exported is not None:
        metrics["exported_step"] = exported
    final = trainer.export_final()
    if metrics["psnr"] < tc.min_psnr:
        # A person who has looked at the previews can keep a soft result (a long walk trains fewer steps per frame
        # than a room): the studio's "Keep this result" creates train/keep-low-score and carries on. The training is
        # reused, so only the later stages run. low-score.json tells the studio to offer that button.
        if (ws.train / "keep-low-score").exists():
            ws.log(f"WARNING held-out PSNR {metrics['psnr']:.1f} dB is under {tc.min_psnr:g} dB; kept because "
                   "train/keep-low-score exists")
        else:
            write_json(ws.train / "low-score.json", {"psnr": round(float(metrics["psnr"]), 2), "min_psnr": tc.min_psnr,
                                                     "ssim": metrics.get("ssim"), "scene_scale": trainer.scale})
            raise RuntimeError(f"Training did not converge (held-out PSNR {metrics['psnr']:.1f} dB, scene scale "
                               f"{trainer.scale:.3g}). Check the camera reconstruction (outlier cameras, pose error). "
                               "To keep this result anyway, press Keep this result in the studio (or create "
                               "train/keep-low-score in the job folder and build again): the finished training is reused.")
    if trainer.pose is not None:  # how far training moved the cameras, in metres and degrees
        moved = trainer.pose.detach()[trainer.all_train_ids]
        rot = rotation_6d_to_matrix(moved[:, 3:] + torch.tensor(IDENTITY_6D, device=moved.device))
        angle = torch.rad2deg(torch.arccos(((rot.diagonal(dim1=-2, dim2=-1).sum(-1) - 1) / 2).clamp(-1, 1)))
        metrics["pose_correction"] = {"median_m": round(float(moved[:, :3].norm(dim=1).median()) * trainer.norm, 4),
                                      "max_m": round(float(moved[:, :3].norm(dim=1).max()) * trainer.norm, 4),
                                      "median_deg": round(float(angle.median()), 3), "max_deg": round(float(angle.max()), 3)}
    metrics.update(gaussians=len(trainer.splats["means"]), exported_gaussians=trainer.exported_gaussians, cap=trainer.cap,
                   carved=trainer.carved, steps=steps, joint_steps=joint,
                   minutes=round((time.time() - started) / 60, 1),
                   start_points=trainer.start_points,
                   priors=trainer.has_priors, scene_scale=trainer.scale, lr_scale=trainer.lr_scale, world_scale=trainer.norm,
                   eval_history=history,
                   colour_model="ppisp" if trainer.isp is not None else "affine" if tc.appearance else "none", parts=part_metrics)
    write_json(ws.train / "eval.json", metrics)
    return metrics, [final, ws.train / "eval.json", ws.train / "metrics.jsonl"]
