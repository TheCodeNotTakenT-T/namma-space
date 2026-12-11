"""Per-frame metric depth and normals from MoGe-3, or MoGe-2 when MoGe-3 cannot load (Microsoft, MIT code and
weights), aligned to COLMAP.

For every training frame the MoGe depth is compared with the depth of the frame's triangulated SfM points;
a robust per-frame log-scale fit gives s_i (COLMAP units per metre). Their median makes the whole scene
metric: the reconstruction is scaled by 1/median, so later stages work in metres (estimated, not
tape-measured). Each frame's depth prior is corrected by s_i / median so priors agree with the model.
If MoGe is unavailable the stage still writes the dataset, without priors or metric scale.
"""
import math
import os
import shutil

import cv2
import numpy as np
import pycolmap

from namma.sfm import cam_from_world
from namma.workspace import read_json, write_json


def _observed_depths(rec, image, point_ids):
    pose = cam_from_world(image)
    R, t = np.asarray(pose.rotation.matrix()), np.asarray(pose.translation)
    uv, z, w = [], [], []
    for p2d in image.points2D:
        pid = p2d.point3D_id
        if pid not in point_ids:
            continue
        point = rec.points3D[pid]
        if point.track.length() < 3 or point.error > 1.5:
            continue
        depth = (R @ point.xyz + t)[2]
        if depth > 0:
            uv.append(p2d.xy)
            z.append(depth)
            w.append(point.track.length() / (1.0 + point.error))
    return np.array(uv).reshape(-1, 2), np.array(z), np.array(w)


def robust_log_scale(z_sfm, d_prior, weights, inlier=0.07):
    """Weighted mode of log(z_sfm / d_prior), refined on inliers (scale only: metric priors)."""
    r = np.log(z_sfm) - np.log(d_prior)
    best, best_score = None, -1.0
    for c in r[:: max(1, len(r) // 200)]:
        score = weights[np.abs(r - c) < inlier].sum()
        if score > best_score:
            best, best_score = c, score
    inliers = np.abs(r - best) < 2 * inlier
    estimate = float(np.average(r[inliers], weights=weights[inliers]))
    return estimate, int(inliers.sum()), float(inliers.mean())


def moge_version(name):
    return 3 if "moge-3" in name.lower() else 2


DEPTH_ANYTHING = "depth-anything/Depth-Anything-V2-Small-hf"   # Apache-2.0 (the Base/Large sizes are non-commercial)


def is_relative(name):
    return "depth-anything" in (name or "").lower()


class _DepthAnything:
    """Depth Anything V2 through transformers: relative (affine-invariant) inverse depth, larger = nearer."""

    def __init__(self, name):
        import torch
        from transformers import AutoImageProcessor, AutoModelForDepthEstimation
        self.torch = torch
        self.processor = AutoImageProcessor.from_pretrained(name)
        self.model = AutoModelForDepthEstimation.from_pretrained(name).to("cuda" if torch.cuda.is_available() else "cpu").eval()

    def infer(self, rgb):
        torch = self.torch
        inputs = self.processor(images=rgb, return_tensors="pt").to(self.model.device)
        with torch.no_grad():
            out = self.model(**inputs).predicted_depth          # [1, h, w]
        out = torch.nn.functional.interpolate(out[:, None].float(), size=rgb.shape[:2], mode="bicubic", align_corners=False)
        return out[0, 0].clamp_min(0).cpu().numpy()


def _load_depth_model(pc, log):
    """priors.model, then priors.fallback_model, then Depth Anything V2 Small. Returns (model, torch, name), or
    (None, None, None). 11 Dec 2026: the MoGe weights left their Ruicheng/ repositories (moved to microsoft/, now
    CC BY-NC-SA, non-commercial), so jobs made before that fall back to Depth Anything V2 Small (Apache-2.0)."""
    names = [n for n in dict.fromkeys((pc.model, pc.fallback_model, DEPTH_ANYTHING)) if n]
    for k, name in enumerate(names):
        try:
            import torch
            if is_relative(name):
                return _DepthAnything(name), torch, name
            if moge_version(name) == 3:
                from moge.model.v3 import MoGeModel
            else:
                from moge.model.v2 import MoGeModel
            return MoGeModel.from_pretrained(name).to("cuda").eval(), torch, name
        except Exception as error:
            later = f"; using {names[k + 1]} instead" if k + 1 < len(names) else "; training without depth/normal priors"
            log(f"WARNING depth model {name} unavailable ({type(error).__name__}: {error}){later}")
    return None, None, None


def fit_inverse_depth(disparity, ui, vi, z, w, min_points, inlier=0.07):
    """Depth in camera-solve units from a relative disparity map: 1/z = a * disparity + b, fitted to the frame's own
    triangulated points (robust: iteratively reweighted, residuals in log depth). Returns (depth, mask, fit info)."""
    info = {"points": int(len(z))}
    if len(z) < min_points:
        return np.zeros_like(disparity), np.zeros(disparity.shape, bool), {**info, "reliable": False}
    d = disparity[vi, ui].astype(np.float64)
    target = 1.0 / z
    weights = w.astype(np.float64).copy()
    a = b = 0.0
    for _ in range(6):
        A = np.stack([d, np.ones_like(d)], 1) * np.sqrt(weights)[:, None]
        a, b = np.linalg.lstsq(A, target * np.sqrt(weights), rcond=None)[0]
        pred = a * d + b
        good = pred > 0
        r = np.full_like(z, np.inf)
        r[good] = np.abs(np.log(1.0 / pred[good]) - np.log(z[good]))
        weights = w * (r < 4 * inlier) / (1.0 + (r / inlier) ** 2)   # Cauchy-like, hard cut at 4x
        if weights.sum() <= 0:
            break
    inliers = r < 2 * inlier
    frac = float(inliers.mean()) if len(r) else 0.0
    if a <= 0:  # disparity must grow as things get nearer
        return np.zeros_like(disparity), np.zeros(disparity.shape, bool), {**info, "reliable": False, "a": float(a)}
    inv = a * disparity.astype(np.float64) + b
    far = 8.0 * float(np.median(z))           # beyond what this frame's points support is extrapolation
    with np.errstate(divide="ignore"):
        depth = np.where(inv > 0, 1.0 / inv, 0.0)
    mask = (inv > 0) & np.isfinite(depth) & (depth > 0) & (depth < far)
    reliable = int(inliers.sum()) >= min_points and frac >= 0.5
    return depth.astype(np.float32), mask, {**info, "inliers": int(inliers.sum()), "inlier_fraction": frac,
                                            "a": float(a), "b": float(b), "reliable": reliable}


def normals_from_depth(depth, fx, fy, cx, cy):
    """[H, W, 3] unit normals (camera frame) from a z-depth map, via its back-projected points."""
    import torch
    H, W = depth.shape
    u, v = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    points = np.stack([(u - cx) / fx * depth, (v - cy) / fy * depth, depth], -1)
    return normals_from_points(torch.from_numpy(points.astype(np.float32))).numpy()


def phone_height_scale(rec, phone_height_m, min_floor_points=200):
    """Camera-solve units per metre from the height the phone was held above the floor. "Down" is the cameras' mean
    image-down axis (a phone held upright in landscape or portrait, rolled at most a little, points it at the ground);
    the floor is the densest level of triangulated points below the cameras. None when no floor is found."""
    centres, downs = [], []
    for img in rec.images.values():
        if not img.has_pose:
            continue
        pose = cam_from_world(img)
        R, t = np.asarray(pose.rotation.matrix()), np.asarray(pose.translation)
        centres.append(-R.T @ t)
        downs.append(R.T @ np.array([0.0, 1.0, 0.0]))
    if len(centres) < 10:
        return None
    centres, down = np.array(centres), np.mean(downs, axis=0)
    if np.linalg.norm(down) < 0.5:          # the cameras disagree about which way is down (rolled or portrait mixes)
        return None
    down /= np.linalg.norm(down)
    cam_level = np.median(centres @ down)
    spread = float(np.median(np.abs(centres @ down - cam_level))) or 1e-6
    middle = np.median(centres, axis=0)
    reach = 3.0 * float(np.percentile(np.linalg.norm(centres - middle, axis=1), 90)) + 1e-6
    pts = np.array([p.xyz for p in rec.points3D.values() if p.track.length() >= 3 and p.error < 2.0])
    if len(pts) < min_floor_points:
        return None
    pts = pts[np.linalg.norm(pts - middle, axis=1) < reach]
    below = pts @ down - cam_level
    below = below[below > 4 * spread]                      # clearly lower than the cameras
    if len(below) < min_floor_points:
        return None
    hist, edges = np.histogram(below, bins=200)
    smooth = np.convolve(hist, np.ones(3) / 3, mode="same")
    # Horizontal surfaces are sharp peaks of this histogram. The floor is the LOWEST distinct layer, not the densest:
    # a classroom's bench tops (or a bed, a table) can hold more points than the floor under them. A layer must still
    # hold a fair share (15% of the densest), so scattered points and sparse reflections in shiny floors are ignored.
    peaks = [i for i in range(len(smooth)) if smooth[i] >= 0.15 * smooth.max() and smooth[i] >= min_floor_points / 40
             and smooth[i] == smooth[max(0, i - 2):i + 3].max()]
    if not peaks:
        return None
    k = int(max(peaks))
    level = below[(below >= edges[max(0, k - 1)]) & (below <= edges[min(len(edges) - 1, k + 2)])]
    if len(level) < min_floor_points // 4:
        return None
    height = float(np.median(level))
    return {"units_per_metre": height / phone_height_m, "camera_height_units": height,
            "floor_points": int(len(level)), "camera_height_spread_units": spread}


def normals_from_points(points):
    """[H, W, 3] unit normals from a camera-space point map (central differences; the border rows and columns are 0)."""
    import torch
    p = points.float()
    dx, dy = torch.zeros_like(p), torch.zeros_like(p)
    dx[:, 1:-1] = p[:, 2:] - p[:, :-2]
    dy[1:-1] = p[2:] - p[:-2]
    return torch.nn.functional.normalize(torch.cross(dx, dy, dim=-1), dim=-1)


def run(ws, cfg, repair=False):
    """Normal mode builds dataset/ from the frames undistorted at priors.image_long_side. Repair mode (after a Drive restore brought back
    dataset/sparse and dataset/priors_scales.json) only recomputes the MoGe maps with the stored scales."""
    pc = cfg.priors
    src = _undistort(ws, pc.image_long_side)
    scales_path = ws.dataset / "priors_scales.json"
    stored = read_json(scales_path) if repair and (ws.dataset / "sparse").exists() else None
    rec = pycolmap.Reconstruction(src / "sparse")
    names = sorted(img.name for img in rec.images.values() if img.has_pose)
    out_images = ws.dataset / "images"
    if stored is None:
        shutil.rmtree(ws.dataset, ignore_errors=True)
    shutil.rmtree(out_images, ignore_errors=True)
    out_images.mkdir(parents=True)
    for name in names:  # the same files: a hard link costs no space (a copy where links are not possible)
        try:
            os.link(src / "images" / name, out_images / name)
        except OSError:
            shutil.copy2(src / "images" / name, out_images / name)
    shutil.rmtree(ws.priors, ignore_errors=True)
    ws.priors.mkdir()
    if stored is not None:
        ws.log("priors: repair mode, reusing the stored metric scale and per-frame corrections")
        if stored.get("log_k") is None:  # first session had no priors: nothing to recompute
            return {**stored.get("metrics", {}), "priors": False, "metric_scale": False, "repaired": True}

    model, torch, model_name = _load_depth_model(pc, ws.log) if cfg.priors.enabled else (None, None, None)
    if model is None:
        if stored is None:
            rec.write(_sparse_dir(ws))
            write_json(scales_path, {"log_k": None, "scales": {}})
        return {"priors": False, "metric_scale": False, "frames": len(names),
                "warnings": ["No depth/normal priors: geometry is learned from photos only and the scale is arbitrary."]}
    relative = is_relative(model_name)  # Depth Anything: shape only; each frame is fitted to its camera-solve points

    point_ids = set(rec.points3D.keys())
    by_name = {img.name: img for img in rec.images.values()}
    scales, rows = {}, []
    label = "Depth Anything V2" if relative else f"MoGe-{moge_version(model_name)}"
    for k, name in enumerate(names):
        ws.status(stage="priors", message=f"{label} depth/normals {k + 1}/{len(names)}", progress=k / len(names))
        image = by_name[name]
        camera = rec.cameras[image.camera_id]
        rgb = cv2.cvtColor(cv2.imread(str(out_images / name)), cv2.COLOR_BGR2RGB)
        s = min(1.0, pc.prior_long_side / max(rgb.shape[:2]))  # maps are stored smaller; training upsamples them
        if s < 1.0:
            rgb = cv2.resize(rgb, (round(rgb.shape[1] * s), round(rgb.shape[0] * s)), interpolation=cv2.INTER_AREA)
        H, W = rgb.shape[:2]
        fx, fy, cx, cy = camera.params[:4] if camera.model_name == "PINHOLE" else (camera.params[0],) * 2 + tuple(camera.params[1:3])
        fx, fy, cx, cy = fx * W / camera.width, fy * H / camera.height, cx * W / camera.width, cy * H / camera.height
        uv, z, w = _observed_depths(rec, image, point_ids)
        uv = uv * [W / camera.width, H / camera.height]
        ui = np.clip(uv[:, 0].astype(int), 0, W - 1) if len(uv) else np.zeros(0, int)
        vi = np.clip(uv[:, 1].astype(int), 0, H - 1) if len(uv) else np.zeros(0, int)
        row = {"name": name}

        if relative:
            disparity = model.infer(rgb)                                  # [H, W], larger = nearer, affine-invariant
            depth, mask, fit = fit_inverse_depth(disparity, ui, vi, z, w, pc.min_points)
            row.update(fit)
            if fit.get("reliable"):
                scales[name] = 0.0     # already in camera-solve units: the global scale alone converts it to metres
            normal = normals_from_depth(depth, fx, fy, cx, cy) if mask.any() else None
        else:
            extra = {"refine_steps": pc.refine_steps} if moge_version(model_name) == 3 else {}
            with torch.no_grad():
                out = model.infer(torch.from_numpy(rgb).cuda().permute(2, 0, 1).float() / 255,
                                  fov_x=math.degrees(2 * math.atan(W / (2 * fx))), resolution_level=cfg.priors.resolution_level,
                                  **extra)
            depth = out["depth"].float().cpu().numpy()
            mask = out["mask"].cpu().numpy().astype(bool) & np.isfinite(depth) & (depth > 0)
            if "normal" in out:
                normal = out["normal"].float().cpu().numpy()
            elif "points" in out:  # a model without a normal head: normals from its point map
                normal = normals_from_points(out["points"]).cpu().numpy()
            else:
                normal = None
            ok = mask[vi, ui] if len(uv) else np.zeros(0, bool)
            row["points"] = int(ok.sum())
            if ok.sum() >= cfg.priors.min_points:
                log_s, n_in, frac = robust_log_scale(z[ok], depth[vi[ok], ui[ok]], w[ok])
                if n_in >= cfg.priors.min_points and frac >= 0.5:
                    scales[name] = log_s
                row.update(log_scale=log_s, inliers=n_in, inlier_fraction=frac)
        if normal is not None:
            # Orient normals towards the camera (OpenCV camera frame: x right, y down, z forward).
            u, v = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
            rays = np.stack([(u - cx) / fx, (v - cy) / fy, np.ones_like(u)], -1)
            normal = np.where((np.sum(normal * rays, -1) > 0)[..., None], -normal, normal)
            length = np.linalg.norm(normal, axis=-1, keepdims=True)
            normal /= np.maximum(length, 1e-6)
            mask &= np.isfinite(normal).all(-1) & (length[..., 0] > 1e-6)
        rows.append(row)
        np.savez(ws.priors / f"{name}.npz", depth=np.where(mask, depth, 0).astype(np.float16), mask=mask,
                 **({"normal": np.where(mask[..., None], normal, 0).astype(np.float16)} if normal is not None else {}))

    if stored is not None and stored.get("log_k") is not None:
        # The model trained in the first session keeps its scale: the stored global scale is reused. A relative model
        # (or a MoGe model that is no longer downloadable, replaced by one) brings its own per-frame fits.
        log_k = stored["log_k"]
        if not relative:
            scales = stored["scales"]
        _apply_corrections(ws, names, scales, log_k)
        return {**stored.get("metrics", {}), "repaired": True, "repair_model": model_name}
    if len(scales) < max(5, 0.2 * len(names)):
        ws.log(f"WARNING only {len(scales)} frames had a reliable depth scale; priors disabled")
        shutil.rmtree(ws.priors, ignore_errors=True)
        ws.priors.mkdir()
        rec.write(_sparse_dir(ws))
        write_json(scales_path, {"log_k": None, "scales": {}})
        return {"priors": False, "metric_scale": False, "frames": len(names), "per_frame": rows,
                "warnings": ["Depth priors could not be aligned to the camera reconstruction; trained without them."]}

    extra_metrics, warnings = {}, []
    if relative:
        # Relative depth carries no metres: the scale comes from how high the phone was held above the floor
        found = phone_height_scale(rec, pc.phone_height_m)
        if found is None:
            log_k, metric = 0.0, False
            warnings.append("The floor could not be found under the walk: the scale is arbitrary (walking still works; "
                            "the website estimates its own scale from the phone height).")
        else:
            log_k, metric = math.log(found["units_per_metre"]), True
            extra_metrics = {"scale_source": f"phone held {pc.phone_height_m:.2f} m above the floor (assumed)", **found}
            ws.log(f"priors: floor found {found['camera_height_units']:.3f} units below the cameras "
                   f"({found['floor_points']} floor points); {pc.phone_height_m:.2f} m phone height -> "
                   f"{1 / found['units_per_metre']:.4f} m per unit")
    else:
        log_values = np.array(list(scales.values()))
        log_k, metric = float(np.median(log_values)), True
        extra_metrics = {"scale_source": "metric depth model", "scale_spread_mad_log": float(np.median(np.abs(log_values - log_k)))}
    _apply_corrections(ws, names, scales, log_k)
    rec.transform(pycolmap.Sim3d(math.exp(-log_k), pycolmap.Rotation3d(), np.zeros(3)))
    rec.write(_sparse_dir(ws))
    metrics = {"priors": True, "metric_scale": metric, "model": model_name, "metres_per_original_unit": math.exp(-log_k),
               "frames": len(names), "frames_with_reliable_scale": len(scales), "per_frame": rows, **extra_metrics,
               **({"warnings": warnings} if warnings else {})}
    write_json(scales_path, {"log_k": log_k, "scales": scales, "metrics": metrics})
    return metrics


def _apply_corrections(ws, names, scales, log_k):
    """Per-frame correction so each saved prior matches the (metric) reconstruction."""
    for name in names:
        path = ws.priors / f"{name}.npz"
        data = dict(np.load(path))
        correction = math.exp(scales.get(name, log_k) - log_k)
        data["depth"] = (data["depth"].astype(np.float32) * correction).astype(np.float16)
        data["scale_reliable"] = np.array(name in scales)
        np.savez(path, **data)


def _undistort(ws, long_side):
    """Training images straight from the original frames (sfm/undistorted is only 1920 px)."""
    out = ws.root / "undistorted"
    shutil.rmtree(out, ignore_errors=True)
    ws.status(stage="priors", message=f"Undistorting frames at {long_side} px")
    options = pycolmap.UndistortCameraOptions()
    options.max_image_size = long_side
    pycolmap.undistort_images(out, ws.sfm / "sparse", ws.frames / "images", output_type="COLMAP",
                              undistort_options=options, jpeg_quality=95)
    return out


def _sparse_dir(ws):
    path = ws.dataset / "sparse"
    path.mkdir(parents=True, exist_ok=True)
    return path
