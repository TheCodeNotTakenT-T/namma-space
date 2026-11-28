"""Gaussian Splatting training on gsplat (Apache-2.0), resumable.

Follows gsplat's examples/simple_trainer.py recipe (MCMC densification with a fixed Gaussian budget,
L1 + SSIM, opacity/scale regularisation, SH degree warm-up) and adds:
  * per-frame affine colour correction for video exposure / white-balance drift (training only; the
    exported model keeps the uncorrected colours), or optionally NVIDIA PPISP (Apache-2.0): exposure,
    vignetting, colour and camera response per frame, with a controller that predicts them for new views,
  * log-depth and normal-consistency losses against the aligned MoGe priors (namma.priors),
  * non-finite loss/gradient guards and full-state checkpoints for resuming after a Molab shutdown,
  * training in parts for large spaces (one model stays healthy up to its cap_max of 1M Gaussians; above that
    it collapsed): first the whole space (half the steps), then each part, a cluster of camera positions on
    the floor plane, refined at its own budget from the whole-space Gaussians in and around its cell, with the
    rest of the space drawn as a fixed background and the whole pass's colour correction held fixed. Each part
    keeps the Gaussians in its own cell (Voronoi on the floor plane), and the parts are merged.
"""
import hashlib
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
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
BACKEND = None  # tests may install a stand-in renderer here


def backend():
    global BACKEND
    if BACKEND is None:
        from gsplat.losses import ssim_loss
        from gsplat.rendering import rasterization
        from gsplat.strategy import DefaultStrategy, MCMCStrategy
        from gsplat.utils import depth_to_normal
        BACKEND = SimpleNamespace(rasterization=rasterization, DefaultStrategy=DefaultStrategy, MCMCStrategy=MCMCStrategy,
                                  ssim_loss=ssim_loss, depth_to_normal=depth_to_normal)
    return BACKEND


@dataclass
class Frame:
    name: str
    K: torch.Tensor          # [3, 3]
    c2w: torch.Tensor        # [4, 4] OpenCV convention
    width: int
    height: int
    image: torch.Tensor      # [H, W, 3] uint8 (CPU)
    depth: Optional[torch.Tensor] = None    # [H, W] float16 metres (0 = invalid)
    normal: Optional[torch.Tensor] = None   # [H, W, 3] float16, camera frame, facing the camera
    camera: int = 0                         # which video's camera model (0, 1, ...), for PPISP's per-camera terms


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
        rgb = cv2.cvtColor(cv2.imread(str(ws.dataset / "images" / img.name)), cv2.COLOR_BGR2RGB)
        frame = Frame(img.name, torch.tensor([[fx, 0, cx], [0, fy, cy], [0, 0, 1]], dtype=torch.float32),
                      torch.from_numpy(np.linalg.inv(w2c)).float(), rgb.shape[1], rgb.shape[0], torch.from_numpy(rgb),
                      camera=camera_index[img.camera_id])
        prior = ws.priors / f"{img.name}.npz"
        if with_priors and prior.exists():
            data = np.load(prior)
            frame.depth = torch.from_numpy(data["depth"])
            if "normal" in data:
                frame.normal = torch.from_numpy(data["normal"])
        return frame

    # A few cameras (and points) placed absurdly far away by SfM would set the scene scale, learning rates
    # and initial Gaussians for the whole room: leave them out.
    centers = np.array([np.asarray(cam_from_world(img).rotation.matrix()).T @ -np.asarray(cam_from_world(img).translation)
                        for img in images])
    middle = np.median(centers, axis=0)
    dist = np.linalg.norm(centers - middle, axis=1)
    keep = dist <= OUTLIER_FACTOR * max(float(np.median(dist)), 1e-9)
    images = [img for img, k in zip(images, keep) if k]
    with ThreadPoolExecutor(8) as pool:
        frames = list(pool.map(load, images))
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
    A part trains on the frames in its cell and on any frame with a quarter of its observed sparse points in the
    cell. Returns (centres, parts), or (None, []) when one model suffices."""
    frames = trainer.frames
    if tc.strategy != "mcmc" or tc.part_frames <= 0 or len(frames) <= tc.part_frames:
        return None, []
    k = min(tc.max_parts, math.ceil(len(frames) / tc.part_frames))
    cams = floor_xz(torch.stack([f.c2w[:3, 3] for f in frames]))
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
    cap = min(tc.cap_max, tc.max_splats // k)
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
        if f.depth is not None:
            f.depth = f.depth / norm
    xyz -= center.numpy()
    xyz /= norm
    return center, norm


def init_splats(xyz, rgb, tc, scale, device):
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
        "opacities": (torch.logit(torch.full((n,), tc.value("init_opacity"))), 5e-2),
        "sh0": (shs[:, :1], 2.5e-3),
        "shN": (shs[:, 1:], 2.5e-3 / 20),
    }
    return {k: v for k, (v, _) in params.items()}, {k: lr for k, (_, lr) in params.items()}


def make_optimizers(splats, lrs):
    return {k: torch.optim.Adam([{"params": splats[k], "lr": lrs[k], "name": k}], eps=1e-15) for k in splats}


def render(splats, frame, sh_degree, device, mode="RGB+ED"):
    viewmat = torch.linalg.inv(frame.c2w).to(device)[None]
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


class Trainer:
    def __init__(self, ws, cfg, device="cuda"):
        """Loads the data and prepares training the whole space for train.steps."""
        self.ws, self.cfg, self.tc, self.device = ws, cfg, cfg.train, device
        sparse = ws.dataset / "sparse"
        fingerprint = "".join(sha256_file(p) for p in sorted(sparse.glob("*.bin")))
        self.base_settings = cfg.stage_hash("frames", "sfm", "priors", "train") + ":" + fingerprint[:32]
        self.frames, xyz, rgb = load_dataset(ws)
        if len(xyz) < 100:
            raise RuntimeError(f"Only {len(xyz)} sparse points to initialise from")
        self.center, self.norm = normalise(self.frames, xyz) if self.tc.normalize_world else (torch.zeros(3), 1.0)
        self.all_train_ids, self.all_test_ids = split(self.frames, self.tc.test_every)
        self.scale = scene_scale(self.frames)
        self.has_priors = any(f.depth is not None for f in self.frames)
        params, self.lrs = init_splats(xyz, rgb, self.tc, self.scale, device)
        n = len(self.frames)
        self.app_A = torch.nn.Parameter(torch.eye(3, device=device).repeat(n, 1, 1))
        self.app_b = torch.nn.Parameter(torch.zeros(n, 3, device=device))
        self.app_opt = torch.optim.Adam([self.app_A, self.app_b], lr=1e-3)
        self.isp, self.isp_opts, self.isp_scheds, self.frozen, self._pixel_cache = None, [], [], False, {}
        if self.tc.ppisp:
            from ppisp import PPISP, PPISPConfig
            self.isp = PPISP(num_cameras=1 + max(f.camera for f in self.frames), num_frames=n,
                             config=PPISPConfig(controller_activation_ratio=PPISP_CONTROLLER_START)).to(device)
            self.isp_opts = self.isp.create_optimizers()
            self.isp_scheds = self.isp.create_schedulers(self.isp_opts, max_optimization_iters=self.tc.steps)
        # A part trains in front of a fixed background and starts from trained Gaussians and colours ("warm").
        self.background, self.warm, self.offset = None, False, 0
        self.train_ids, self.test_ids, self.settings = self.all_train_ids, self.all_test_ids, self.base_settings
        self._begin(params, self.tc.cap_max, ws.train / "ckpt", self.tc.steps)

    def _begin(self, params, cap, ckpt_dir, steps):
        """Fresh optimisation state for one pass of `steps` over self.train_ids."""
        self.ckpt_dir, self.steps = ckpt_dir, steps
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        self._set_params(params)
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

    def _set_params(self, tensors):
        self.splats = torch.nn.ParameterDict({k: torch.nn.Parameter(v.to(self.device).contiguous()) for k, v in tensors.items()})
        self.optimizers = make_optimizers(self.splats, self.lrs)
        self.scheduler = torch.optim.lr_scheduler.ExponentialLR(self.optimizers["means"], gamma=0.01 ** (1.0 / self.steps))

    def draw(self, frame, sh_degree, mode="RGB+ED"):
        """Render this pass's Gaussians, with a part's fixed background among them."""
        if self.background is None:
            return render(self.splats, frame, sh_degree, self.device, mode)
        return render({k: torch.cat([v, self.background[k]]) for k, v in self.splats.items()}, frame, sh_degree, self.device, mode)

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
        signature = hashlib.sha256(json.dumps([centers.tolist(), part.frames]).encode()).hexdigest()[:16]
        self.settings = f"{self.base_settings}:part{part.index}:{signature}"
        self._begin({k: v[near] for k, v in whole.items()}, part.cap, folder / "ckpt", steps)
        return True

    def merge(self, pieces):
        """Back to the whole space, holding the parts' Gaussians together (for evaluation and export)."""
        self.background, self.warm = None, False
        self.train_ids, self.test_ids, self.settings = self.all_train_ids, self.all_test_ids, self.base_settings
        self._set_params({k: torch.cat([p[k] for p in pieces]) for k in pieces[0]})

    # ---- checkpoints ----------------------------------------------------------------------
    def save(self):
        path = self.ckpt_dir / f"step_{self.step:06d}.pt"
        state = {"step": self.step, "splats": {k: v.detach().cpu() for k, v in self.splats.items()},
                 "optimizers": {k: o.state_dict() for k, o in self.optimizers.items()},
                 "scheduler": self.scheduler.state_dict(), "strategy_state": self.strategy_state,
                 "app": {"A": self.app_A.detach().cpu(), "b": self.app_b.detach().cpu(), "opt": self.app_opt.state_dict()},
                 "isp": None if self.isp is None else {"model": self.isp.state_dict(), "opts": [o.state_dict() for o in self.isp_opts],
                                                       "scheds": [s.state_dict() for s in self.isp_scheds]},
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

    # ---- one optimisation step ---------------------------------------------------------------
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
        index = self._next_frame()
        frame = self.frames[index]
        gt = frame.image.to(self.device, non_blocking=True).float()[None] / 255.0
        sh_degree = tc.sh_degree if self.warm else min(step // tc.sh_degree_interval, tc.sh_degree)
        renders, alphas, info = self.draw(frame, sh_degree)
        if self.tc.strategy != "mcmc" and not self.frozen:  # frozen Gaussians have no gradients to record
            self.strategy.step_pre_backward(self.splats, self.optimizers, self.strategy_state, step, info)
        rgb, depth = renders[..., :3], renders[..., 3:4]
        if self.isp is not None:
            rgb = self.apply_isp(rgb, frame, index)
        elif tc.appearance and (self.warm or step >= 1000):  # a part uses the whole pass's colours, fixed
            rgb = torch.einsum("bhwc,dc->bhwd", rgb, self.app_A[index]) + self.app_b[index]
        rgb_c = rgb.clamp(0, 1)
        l1 = (rgb - gt).abs().mean()
        loss = (1 - tc.ssim_lambda) * l1 + tc.ssim_lambda * backend().ssim_loss(rgb_c.permute(0, 3, 1, 2), gt.permute(0, 3, 1, 2))
        terms = {"l1": l1.item()}
        if frame.depth is not None and not self.frozen:
            prior = _fit(frame.depth.to(self.device).float()[..., None], frame)[None]
            valid = (prior > 0) & (depth > 1e-4) & (alphas > 0.5)
            if valid.sum() > 100:
                depth_loss = (torch.log(depth[valid]) - torch.log(prior[valid])).abs().mean()
                loss = loss + lambda_at(step, self.steps, tc.depth_lambda, tc.depth_lambda_end) * depth_loss
                terms["depth"] = depth_loss.item()
            if frame.normal is not None and step >= tc.normal_start:
                normal_world = backend().depth_to_normal(depth, frame.c2w.to(self.device)[None], frame.K.to(self.device)[None])
                prior_n = _fit(frame.normal.to(self.device).float(), frame) @ frame.c2w[:3, :3].to(self.device).T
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
                    loss = loss + tc.normal_lambda * normal_loss
                    terms["normal"] = normal_loss.item()
        if tc.value("opacity_reg") and not self.frozen:
            loss = loss + tc.value("opacity_reg") * torch.sigmoid(self.splats["opacities"]).mean()
        if tc.value("scale_reg") and not self.frozen:
            loss = loss + tc.value("scale_reg") * torch.exp(self.splats["scales"]).mean()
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
            for opt in self.optimizers.values():
                opt.step()
                opt.zero_grad(set_to_none=True)
        if self.isp is not None:
            for opt in self.isp_opts:
                opt.step()
                opt.zero_grad(set_to_none=True)
            for sched in self.isp_scheds:
                sched.step()
        elif tc.appearance and step >= 1000 and not self.warm:
            self.app_opt.step()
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
        terms["loss"] = loss.item()
        terms["psnr"] = (-10 * torch.log10(F.mse_loss(rgb_c.detach(), gt).clamp_min(1e-10))).item()
        return terms

    def _skip(self, reason):
        for opt in list(self.optimizers.values()) + [self.app_opt] + list(self.isp_opts):
            opt.zero_grad(set_to_none=True)
        self.bad_steps += 1
        self.ws.log(f"step {self.step}: skipped, {reason}")
        if self.bad_steps >= self.tc.max_bad_steps:
            raise RuntimeError(f"{self.bad_steps} consecutive non-finite steps at step {self.step}: {reason}")
        self.step += 1
        return None

    # ---- evaluation / previews ------------------------------------------------------------------
    @torch.no_grad()
    def evaluate(self):
        """Scores on held-out frames. psnr/ssim compare the plain render, which is what the web viewer shows;
        cc_psnr/cc_ssim compare it after the best colour map onto the photo, so exposure differences between
        frames do not count; isp_psnr (PPISP runs) applies the colour corrections PPISP predicts for a new view."""
        ids = self.test_ids or self.train_ids[:: max(1, len(self.train_ids) // 20)]
        scores = {key: [] for key in ("psnr", "ssim", "cc_psnr", "cc_ssim", "isp_psnr")}
        for i in ids:
            frame = self.frames[i]
            renders, _, _ = self.draw(frame, self.tc.sh_degree, mode="RGB")
            raw = renders[..., :3]
            rgb = raw.clamp(0, 1)
            gt = frame.image.to(self.device).float()[None] / 255.0
            scores["psnr"].append(psnr_value(rgb, gt))
            scores["ssim"].append(ssim_value(rgb, gt))
            matched = color_matched(rgb, gt)
            scores["cc_psnr"].append(psnr_value(matched, gt))
            scores["cc_ssim"].append(ssim_value(matched, gt))
            if self.isp is not None:
                scores["isp_psnr"].append(psnr_value(self.apply_isp(raw, frame).clamp(0, 1), gt))
        result = {"views": len(ids), "held_out": bool(self.test_ids)}
        result.update({key: float(np.mean(values)) for key, values in scores.items() if values})
        return result

    @torch.no_grad()
    def preview(self):
        frame = self.frames[(self.test_ids or self.train_ids)[0]]
        renders, alphas, _ = self.draw(frame, self.tc.sh_degree)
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

    def snapshot(self):
        return {k: v.detach().cpu().clone() for k, v in self.splats.items()}

    def restore(self, splats):
        with torch.no_grad():
            for k, v in splats.items():
                self.splats[k].data = v.to(self.device)

    def export_final(self):
        """final.pt is in the dataset's (metric) world, whatever the training normalisation."""
        splats = self.snapshot()
        splats["means"] = splats["means"] * self.norm + self.center
        splats["scales"] = splats["scales"] + math.log(self.norm)
        path = self.ws.train / "final.pt"
        torch.save({"splats": splats, "sh_degree": self.tc.sh_degree}, path)
        return path


def optimise(trainer, ws, label, done, passes, later_steps, on_checkpoint=None):
    """One pass of trainer.steps: progress (`done` of `passes` passes finished, `later_steps` still to come after this
    one), previews, checkpoints with held-out scores, and the best step kept when the last one is clearly worse.
    Returns (eval history, the step restored or None)."""
    tc, steps = trainer.tc, trainer.steps
    log_path = ws.train / "metrics.jsonl"
    last_report = time.time()
    window, history, best = [], [], None  # best = (held-out PSNR, step, splats on CPU)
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
                          message=f"{label}: step {step}/{steps}, {record['gaussians']:,} Gaussians, PSNR {mean.get('psnr', 0):.2f}, "
                                  f"~{remaining / 60:.0f} min left")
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
                best = (score["psnr"], step, trainer.snapshot())
            elif score["psnr"] < best[0] - 3:
                ws.log(f"WARNING {label}: held-out PSNR fell from {best[0]:.1f} dB (step {best[1]}) to {score['psnr']:.1f} dB at step {step}")
    trainer.preview()
    last = trainer.evaluate()["psnr"]
    if best is not None and best[0] > last + 0.5:
        ws.log(f"{label}: keeping the step {best[1]} model (held-out PSNR {best[0]:.1f} dB) instead of the last one ({last:.1f} dB)")
        trainer.restore(best[2])
        return history, best[1]
    return history, None


def _saved(path, trainer):
    """A whole-space model or part finished earlier for these frames and settings, else None."""
    if not path.exists():
        return None
    state = torch.load(path, map_location="cpu", weights_only=False)
    return state if state.get("settings") == trainer.settings and state.get("frames") == [f.name for f in trainer.frames] else None


def run(ws, cfg, on_checkpoint=None, on_saved=None):
    """Train the space, in parts when it is large (module docstring). on_checkpoint(path, step) receives the whole
    pass's checkpoints and on_saved(path) each finished whole-space model and part, for the Drive backup."""
    torch.manual_seed(0)
    tc, started = cfg.train, time.time()
    (ws.train / "metrics.jsonl").touch()
    trainer = Trainer(ws, cfg)
    centers, parts = plan_parts(trainer, tc)
    names = [f.name for f in trainer.frames]
    if parts:
        if trainer.isp is not None:
            ws.log("Training in parts uses the per-frame colour correction; PPISP is left out")
            trainer.isp, trainer.isp_opts, trainer.isp_scheds = None, [], []
        trainer._begin(trainer.snapshot(), tc.cap_max, ws.train / "ckpt", tc.steps // 2)
        ws.log(f"{len(names)} frames: the whole space ({tc.steps // 2} steps), then {len(parts)} parts of up to "
               f"{parts[0].cap:,} Gaussians ({[len(p.frames) for p in parts]} frames)")
    passes = [trainer.steps] + [tc.steps] * len(parts)
    whole_path = ws.train / "whole.pt"
    whole = _saved(whole_path, trainer) if parts else None
    if whole:
        ws.log("whole space: already trained")
        trainer._set_params(whole["splats"])
        with torch.no_grad():
            trainer.app_A.copy_(whole["app"]["A"])
            trainer.app_b.copy_(whole["app"]["b"])
        history, exported = whole["history"], None
    else:
        trainer.resume()
        history, exported = optimise(trainer, ws, "whole space" if parts else "training", 0, len(passes), sum(passes[1:]), on_checkpoint)
        if parts:
            torch.save({"splats": trainer.snapshot(), "app": {"A": trainer.app_A.detach().cpu(), "b": trainer.app_b.detach().cpu()},
                        "settings": trainer.settings, "frames": names, "history": history}, whole_path)
            if on_saved:
                on_saved(whole_path)
    part_metrics = []
    if parts:
        base, pieces = trainer.snapshot(), []
        for n, part in enumerate(parts, 1):
            label, path = f"part {n} of {len(parts)}", ws.train / "parts" / f"part_{part.index:02d}.pt"
            if not trainer.focus(part, centers, base, path.parent / f"p{part.index:02d}", tc.steps, sum(passes[:n])):
                ws.log(f"WARNING {label}: nothing to train there; its cell keeps the whole-space model")
                pieces.append(in_cell(base, part.index, centers))
                part_metrics.append({"frames": len(part.frames), "gaussians": len(pieces[-1]["means"]), "trained": False})
                continue
            done = _saved(path, trainer)
            if done:
                ws.log(f"{label}: already trained")
            else:
                trainer.resume()
                history += optimise(trainer, ws, label, n, len(passes), sum(passes[n + 1:]))[0]
                done = {"splats": in_cell(trainer.splats, part.index, centers), "settings": trainer.settings, "frames": names}
                torch.save(done, path)
                if on_saved:
                    on_saved(path)
            pieces.append(done["splats"])
            part_metrics.append({"frames": len(part.frames), "gaussians": len(done["splats"]["means"]), "trained": True})
        trainer.merge(pieces)
        trainer.preview()
        exported = None  # a best step of the whole pass says nothing about the merged parts
    metrics = trainer.evaluate()
    if exported is not None:
        metrics["exported_step"] = exported
    final = trainer.export_final()
    if metrics["psnr"] < tc.min_psnr:
        raise RuntimeError(f"Training did not converge (held-out PSNR {metrics['psnr']:.1f} dB, scene scale "
                           f"{trainer.scale:.3g}). Check the camera reconstruction (outlier cameras, pose error).")
    metrics.update(gaussians=len(trainer.splats["means"]), steps=tc.steps, minutes=round((time.time() - started) / 60, 1),
                   priors=trainer.has_priors, scene_scale=trainer.scale, world_scale=trainer.norm, eval_history=history,
                   colour_model="ppisp" if trainer.isp is not None else "affine" if tc.appearance else "none", parts=part_metrics)
    write_json(ws.train / "eval.json", metrics)
    return metrics, [final, ws.train / "eval.json", ws.train / "metrics.jsonl"]
