"""Collision mesh: TSDF fusion of depth rendered from the trained splats (Open3D 0.19, MIT).

Each view's rendered depth is fused where the render is opaque; where it is too faint (plain walls the splats only half
cover) the frame's aligned MoGe depth fills in, and pixels on depth edges (where a render blends front and back) are left
out, so no surface is fused across the gap between two objects. The grid is 2 cm on the GPU (Open3D's VoxelBlockGrid),
or on the CPU a coarser one for large spaces. The mesh is built in exactly the splat's coordinate frame (no transform),
cleaned of small floating pieces, decimated to the viewer's triangle budget and written as GLB (trimesh, MIT).
"""
import json
import os
import subprocess
import sys
import time

import cv2
import numpy as np
import open3d as o3d
import torch
import trimesh

from namma import trainer as T


def load_splats(ws, device="cuda"):
    state = torch.load(ws.train / "final.pt", map_location="cpu", weights_only=False)
    return {k: v.to(device) for k, v in state["splats"].items()}, state["sh_degree"]


def scaled(frame, long_side):
    s = min(1.0, long_side / max(frame.width, frame.height))
    K = frame.K.clone()
    K[:2] *= s
    return T.Frame(frame.name, K, frame.c2w, max(1, round(frame.width * s)), max(1, round(frame.height * s)))


def camera_extent(frames):
    """How far the cameras spread on the floor (2-98%, up is -Y), in the scene's units (metres when metric)."""
    xz = torch.stack([f.c2w[:3, 3] for f in frames])[:, [0, 2]].float()
    return float((torch.quantile(xz, 0.98, dim=0) - torch.quantile(xz, 0.02, dim=0)).max())


def edge_mask(depth, threshold):
    """[H, W] bool: pixels whose 4-neighbours differ from each other by more than threshold x their depth (a render
    blends front and back there). The image border counts as an edge."""
    edge = np.ones(depth.shape, bool)
    if threshold <= 0:
        edge[:] = False
        return edge
    jump = np.maximum(np.abs(depth[1:-1, 2:] - depth[1:-1, :-2]), np.abs(depth[2:, 1:-1] - depth[:-2, 1:-1]))
    edge[1:-1, 1:-1] = jump > threshold * np.maximum(depth[1:-1, 1:-1], 1e-6)
    return edge


def fusion_depth(depth, alpha, prior, mc, max_depth):
    """The depth map to fuse: the render where it is opaque enough, the aligned prior where the render is too faint
    (mc.fill_from_priors), edge pixels left out (mc.edge_filter). 0 = nothing to fuse. Returns (depth, filled pixels)."""
    depth = np.where(np.isfinite(depth), depth, 0).astype(np.float32)
    depth[alpha < mc.min_alpha] = 0
    filled = 0
    if prior is not None and mc.fill_from_priors:
        if prior.shape != depth.shape:
            prior = cv2.resize(prior, (depth.shape[1], depth.shape[0]), interpolation=cv2.INTER_NEAREST)
        hole = (depth <= 0) & (prior > 0)
        depth[hole] = prior[hole]
        filled = int(hole.sum())
    depth[depth > max_depth] = 0
    depth[(depth > 0) & edge_mask(depth, mc.edge_filter)] = 0
    return depth, filled


class _CpuVolume:
    def __init__(self, voxel, trunc):
        self.volume = o3d.pipelines.integration.ScalableTSDFVolume(
            voxel_length=voxel, sdf_trunc=voxel * trunc, color_type=o3d.pipelines.integration.TSDFVolumeColorType.RGB8)

    def integrate(self, rgb, depth, K, w2c, max_depth):
        rgbd = o3d.geometry.RGBDImage.create_from_color_and_depth(
            o3d.geometry.Image(rgb), o3d.geometry.Image(depth), depth_scale=1.0, depth_trunc=max_depth,
            convert_rgb_to_intensity=False)
        intrinsic = o3d.camera.PinholeCameraIntrinsic(depth.shape[1], depth.shape[0], K[0, 0], K[1, 1], K[0, 2], K[1, 2])
        self.volume.integrate(rgbd, intrinsic, w2c)

    def extract(self):
        return self.volume.extract_triangle_mesh()


class _GpuVolume:
    """Open3D's VoxelBlockGrid on CUDA: a 2 cm grid of a whole hall fits in GPU memory."""
    def __init__(self, voxel, trunc):
        import open3d.core as o3c
        self.o3c, self.trunc, self.device = o3c, trunc, o3c.Device("CUDA:0")
        # Initial capacity (Open3D's hash map grows as blocks are added): 16^3 voxels x (tsdf, weight, rgb) floats each,
        # ~80 kB a block, so 50k blocks is ~4 GB. A 6 GB laptop GPU ran out at 20k (7 Dec); the CPU took over.
        free = torch.cuda.mem_get_info()[0] if torch.cuda.is_available() else 4 * 2**30
        blocks = int(max(5_000, min(50_000, 0.2 * free / (16 ** 3 * 20))))
        self.grid = o3d.t.geometry.VoxelBlockGrid(
            attr_names=("tsdf", "weight", "color"), attr_dtypes=(o3c.float32, o3c.float32, o3c.float32),
            attr_channels=((1), (1), (3)), voxel_size=voxel, block_resolution=16, block_count=blocks, device=self.device)

    def integrate(self, rgb, depth, K, w2c, max_depth):
        o3c = self.o3c
        d = o3d.t.geometry.Image(o3c.Tensor(depth)).to(self.device)
        c = o3d.t.geometry.Image(o3c.Tensor(rgb.astype(np.float32) / 255.0)).to(self.device)
        intrinsic, extrinsic = o3c.Tensor(K, dtype=o3c.float64), o3c.Tensor(w2c, dtype=o3c.float64)
        blocks = self.grid.compute_unique_block_coordinates(d, intrinsic, extrinsic, 1.0, max_depth, self.trunc)
        self.grid.integrate(blocks, d, c, intrinsic, intrinsic, extrinsic, 1.0, max_depth, self.trunc)

    def extract(self):
        return self.grid.extract_triangle_mesh(weight_threshold=2.0).to_legacy()


_GPU_PROBE = """
import numpy as np, open3d as o3d, open3d.core as o3c
dev = o3c.Device("CUDA:0")
grid = o3d.t.geometry.VoxelBlockGrid(attr_names=("tsdf", "weight", "color"), attr_dtypes=(o3c.float32,) * 3,
                                     attr_channels=((1), (1), (3)), voxel_size=0.05, block_resolution=16, block_count=1000, device=dev)
d = o3d.t.geometry.Image(o3c.Tensor(np.full((48, 64), 1.0, np.float32))).to(dev)
c = o3d.t.geometry.Image(o3c.Tensor(np.full((48, 64, 3), 0.5, np.float32))).to(dev)
K = o3c.Tensor(np.array([[40.0, 0, 32], [0, 40.0, 24], [0, 0, 1]]))
E = o3c.Tensor(np.eye(4))
for _ in range(3):
    blocks = grid.compute_unique_block_coordinates(d, K, E, 1.0, 3.0, 3.0)
    grid.integrate(blocks, d, c, K, K, E, 1.0, 3.0, 3.0)
assert len(grid.extract_triangle_mesh(weight_threshold=2.0).to_legacy().triangles) > 0
print("ok")
"""
_GPU_OK = None


def _gpu_fusion_available(mc):
    """True when Open3D can fuse on this GPU. Tried once in a child process: Open3D built without kernels for a new GPU
    could fail in ways a try/except here would not catch."""
    global _GPU_OK
    if not mc.gpu:
        return False
    if _GPU_OK is None:
        try:
            done = subprocess.run([sys.executable, "-c", _GPU_PROBE], capture_output=True, text=True, timeout=300)
            _GPU_OK = done.returncode == 0 and done.stdout.strip().endswith("ok")
        except Exception:
            _GPU_OK = False
    return _GPU_OK


GPU_FAILED = "gpu_fusion_failed.json"  # in the job's mesh folder: GPU fusion broke this job once; fuse on the CPU


def _cuda_usable():
    """False once a CUDA error (e.g. Open3D's illegal memory access on a full block grid, church 9 Dec) has broken
    this process's CUDA context: every later CUDA call, the CPU fallback's own depth renders included, then fails."""
    try:
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        return True
    except Exception:
        return False


def _restart_pipeline(ws):
    """Run the pipeline again in a fresh process (a new CUDA context). Finished stages are skipped and the mesh stage
    finds GPU_FAILED, so it fuses on the CPU. Only from the `python -m namma` command line: a host process (a test,
    a notebook) is never replaced; there the error asks for a rerun, which resumes the same way."""
    main = sys.argv[0] if sys.argv else ""
    if os.path.basename(main) == "__main__.py" and os.path.basename(os.path.dirname(os.path.abspath(main))) == "namma":
        ws.log("mesh: the GPU is unusable in this process after that failure; restarting the pipeline (CPU fusion next)")
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(sys.executable, [sys.executable, "-m", "namma"] + sys.argv[1:])
    raise RuntimeError("GPU fusion broke this process's CUDA state; run the pipeline again (it resumes and fuses on the CPU)")


def band_voxels(mc, voxel, metric):
    """The TSDF surface band in voxels: mc.trunc_voxels when set, else mc.trunc_metres (never under 3 voxels) on a
    metric scene and 4 voxels on one without metric scale."""
    if mc.trunc_voxels:
        return float(mc.trunc_voxels)
    return max(3.0, mc.trunc_metres / voxel) if metric else 4.0


def run(ws, cfg, device="cuda"):
    mc = cfg.mesh
    splats, sh_degree = load_splats(ws, device)
    frames, _, _ = T.load_dataset(ws, with_priors=mc.fill_from_priors)
    metric = bool((ws.receipt("priors") or {}).get("metrics", {}).get("metric_scale"))
    extent = camera_extent(frames)
    gpu = metric and not (ws.mesh / GPU_FAILED).exists() and _gpu_fusion_available(mc)
    # A large space fuses only nearby depth (the collision mesh needs walls and floor near the walk; the noise a soft
    # model renders far away would otherwise fill the grid). On the CPU its grid is also coarser, for memory.
    large = metric and extent > mc.large_extent
    if not metric:  # the scene unit is arbitrary: size the voxel from the camera spread instead
        voxel, max_depth = T.scene_scale(frames) / 300, T.scene_scale(frames) * 4
    elif large:
        voxel = mc.voxel if gpu else min(mc.large_max_voxel, max(mc.voxel, extent / 400))
        max_depth = min(mc.max_depth, mc.large_max_depth)
    else:
        voxel, max_depth = mc.voxel, mc.max_depth
    parts = len((ws.receipt("train") or {}).get("metrics", {}).get("parts") or []) or 1  # a large space: views per part
    picks = np.unique(np.linspace(0, len(frames) - 1, min(mc.max_views * parts, len(frames))).round().astype(int))
    # Depth range from what the model actually renders, not from assumptions about the scene.
    sample = []
    with torch.no_grad():
        for i in picks[:: max(1, len(picks) // 12)]:
            renders, alphas, _ = T.render(splats, scaled(frames[i], mc.render_long_side), sh_degree, device)
            covered = alphas[0, ..., 0] > mc.min_alpha
            sample.append((float(covered.float().mean()), renders[0, ..., 3][covered].float().cpu().numpy()))
    coverage = float(np.mean([c for c, _ in sample]))
    depths = np.concatenate([d for _, d in sample]) if sample else np.zeros(0)
    if coverage < 0.05 or depths.size == 0:
        raise RuntimeError(f"Rendered views are almost empty (coverage {coverage:.1%}); the trained model is unusable")
    max_depth = min(max_depth, float(np.percentile(depths, 99)) * 1.5)
    cpu_voxel = min(mc.large_max_voxel, max(mc.voxel, extent / 400)) if large else voxel

    def fuse(volume):
        """Every picked view into `volume`; then its mesh. Returns (mesh, pixels from the priors, pixels fused)."""
        filled = fused = 0
        with torch.no_grad():
            for k, i in enumerate(picks):
                ws.status(stage="mesh", message=f"Fusing rendered depth {k + 1}/{len(picks)}", progress=k / len(picks))
                frame = scaled(frames[i], mc.render_long_side)
                renders, alphas, _ = T.render(splats, frame, sh_degree, device)
                rgb = np.ascontiguousarray((renders[0, ..., :3].clamp(0, 1) * 255).byte().cpu().numpy())
                prior = frames[i].depth if mc.fill_from_priors and frames[i].has_depth else None
                depth, n = fusion_depth(renders[0, ..., 3].float().cpu().numpy(), alphas[0, ..., 0].cpu().numpy(),
                                        None if prior is None else prior.float().numpy(), mc, max_depth)
                filled, fused = filled + n, fused + int((depth > 0).sum())
                volume.integrate(rgb, np.ascontiguousarray(depth, dtype=np.float32), frame.K.numpy().astype(np.float64),
                                 np.linalg.inv(frame.c2w.numpy().astype(np.float64)), max_depth)
        ws.status(message="Extracting and cleaning the mesh", progress=None)
        return volume.extract(), filled, fused

    mesh = None
    if gpu:
        try:
            torch.cuda.empty_cache()  # training's cached memory, for Open3D's own allocator
            band = band_voxels(mc, voxel, metric)
            ws.log(f"mesh: cameras span {extent:.1f} m; {voxel * 100:.1f} cm grid on the GPU, {voxel * band * 100:.0f} cm "
                   f"surface band, depth up to {max_depth:.1f} m, {len(picks)} views")
            mesh, filled, fused = fuse(_GpuVolume(voxel, band))
        except Exception as error:  # e.g. Open3D without kernels for this GPU
            ws.log(f"mesh: GPU fusion failed ({type(error).__name__}: {error}); fusing on the CPU instead")
            gpu, mesh = False, None
            ws.mesh.mkdir(parents=True, exist_ok=True)
            (ws.mesh / GPU_FAILED).write_text(json.dumps({"error": f"{type(error).__name__}: {error}"[:2000],
                                                          "time": time.time()}))
            if not _cuda_usable():
                _restart_pipeline(ws)
    if mesh is None:
        voxel = cpu_voxel
        band = band_voxels(mc, voxel, metric)
        ws.log(f"mesh: cameras span {extent:.1f} m; {voxel * 100:.1f} cm grid on the CPU, {voxel * band * 100:.0f} cm "
               f"surface band, depth up to {max_depth:.1f} m, {len(picks)} views")
        mesh, filled, fused = fuse(_CpuVolume(voxel, band))
    if filled:
        ws.log(f"mesh: {filled / max(fused, 1):.1%} of the fused depth came from the depth priors (faint walls)")
    raw_triangles = len(mesh.triangles)
    if raw_triangles == 0:
        raise RuntimeError("TSDF fusion produced an empty mesh (check rendered depth / Open3D version)")
    if large and raw_triangles > 20 * mc.target_triangles:  # cheap and light: merge vertices on a grid twice as coarse
        mesh = mesh.simplify_vertex_clustering(voxel_size=2 * voxel)
        ws.log(f"mesh: {raw_triangles:,} raw triangles clustered to {len(mesh.triangles):,} before cleaning")
    mesh.remove_degenerate_triangles()
    mesh.remove_duplicated_triangles()
    mesh.remove_duplicated_vertices()
    clusters, counts, _ = mesh.cluster_connected_triangles()
    clusters, counts = np.asarray(clusters), np.asarray(counts)
    keep = counts >= max(100, mc.min_component_fraction * counts.sum())
    mesh.remove_triangles_by_mask(~keep[clusters])
    mesh.remove_unreferenced_vertices()
    mesh = fit_budget(mesh, mc.target_triangles, voxel, ws.log)
    vertices = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.triangles, dtype=np.uint32)
    colors = (np.asarray(mesh.vertex_colors) * 255).astype(np.uint8) if mesh.has_vertex_colors() else None
    floor = estimate_floor(vertices, faces)
    with torch.no_grad():
        def covered(frame, c2w):
            _, alpha, _ = T.render(splats, scaled(frame, 320), sh_degree, device, mode="RGB", c2w=c2w.to(device))
            return float((alpha[0, ..., 0] > mc.min_alpha).float().mean())
        surround = surround_coverage(covered, frames)
    ws.log(f"mesh: the scene fills {surround['on_path']:.0%} of views along the filmed path and "
           f"{surround['surround']:.0%} of views turned away from it")
    corridor = {}
    if mc.path_corridor > 0:
        centers = np.stack([f.c2w[:3, 3].numpy() for f in frames]).astype(np.float64)
        clear = clear_walked_space(vertices, faces, centers, floor, metric, mc.path_corridor)
        if not clear.all():
            faces = faces[clear]
            ws.log(f"mesh: cleared {int((~clear).sum()):,} surfaces inside the space the filmer walked through")
        extra_v, extra_f, corridor = path_corridor(centers, floor, metric, mc.path_corridor)
        corridor["cleared"] = int((~clear).sum())
        if len(extra_f):
            faces = np.concatenate([faces, extra_f + len(vertices)]).astype(np.uint32)
            if colors is not None:
                grey = np.full((len(extra_v), colors.shape[1]), 128, np.uint8)
                grey[:, 3:] = 255  # opaque, if the colours carry alpha
                colors = np.concatenate([colors, grey])
            vertices = np.concatenate([vertices, extra_v.astype(np.float32)])
            ws.log(f"mesh: walkable corridor under the filmed path: {corridor['patches']} patches, "
                   f"{corridor['metres_wide']:.2f} m wide, phone {corridor['phone_height']:.2f} up")
        else:
            ws.log(f"mesh: no corridor under the filmed path ({corridor.get('skipped')})")
    glb = ws.mesh / "room.glb"
    trimesh.Trimesh(vertices, faces, vertex_colors=colors, process=False).export(glb, file_type="glb")
    return {"voxel": voxel, "band": round(voxel * band, 4), "metric": metric, "camera_extent": round(extent, 2), "large": large, "max_depth": max_depth,
            "gpu": gpu, "prior_filled": round(filled / max(fused, 1), 4), "views": len(picks), "raw_triangles": raw_triangles,
            "triangles": len(faces), "vertices": len(vertices), "components_kept": int(keep.sum()),
            "components_dropped": int((~keep).sum()), "floor": floor, "corridor": corridor, "coverage": surround,
            "bounds_min": vertices.min(0).tolist(), "bounds_max": vertices.max(0).tolist()}, [glb]


def fit_budget(mesh, target, voxel, log=print, decimate=None):
    """At most `target` triangles (the viewer refuses a collision mesh over 250,000). Quadric decimation first; it
    stalls on a fragmented mesh (7 Dec: a collapsed church model left 514,974 and the website stage failed), so then
    vertices are merged on a coarser and coarser grid until the mesh fits."""
    decimate = decimate or (lambda m, n: m.simplify_quadric_decimation(n))
    if len(mesh.triangles) > target:
        mesh = decimate(mesh, target)
        mesh.remove_degenerate_triangles()
        mesh.remove_unreferenced_vertices()
    size = voxel
    while len(mesh.triangles) > target:
        size *= 1.5
        if size > 100 * voxel:
            raise RuntimeError(f"The collision mesh cannot be brought under {target:,} triangles")
        mesh = mesh.simplify_vertex_clustering(voxel_size=size)
        mesh.remove_degenerate_triangles()
        mesh.remove_duplicated_triangles()
        mesh.remove_unreferenced_vertices()
        log(f"mesh: over the {target:,}-triangle budget after decimation; merged on a {size * 100:.1f} cm grid: "
            f"{len(mesh.triangles):,} triangles")
    return mesh


HAND_HEIGHT = 1.45  # metres: a phone held while walking (as viewer/scripts/walking-setup.mjs)
HAND_SWAY = 0.35    # metres: how far the phone moves up and down while filming on a flat floor


def turned(c2w, degrees):
    """The same camera turned on the spot about the world's vertical (world up is -Y)."""
    a = np.radians(degrees)
    rot = torch.tensor([[np.cos(a), 0.0, np.sin(a)], [0.0, 1.0, 0.0], [-np.sin(a), 0.0, np.cos(a)]], dtype=c2w.dtype)
    out = c2w.clone()
    out[:3, :3] = rot @ c2w[:3, :3]
    return out


def surround_coverage(covered, frames, views=24, turns=(90, 180, 270)):
    """How much of the space is there around the filmed path, not only along it. Held-out PSNR is measured on frames
    from the same walk, so it cannot see the directions the video never pointed (7 Dec: the DL3DV furniture store
    scored 27.4 dB and was black behind its start). covered(frame, c2w) is the fraction of a render with the scene in
    it. Returns {"on_path": as filmed, "surround": the same cameras turned on the spot}, as fractions."""
    picks = np.unique(np.linspace(0, len(frames) - 1, min(views, len(frames))).round().astype(int))
    on = [covered(frames[i], frames[i].c2w) for i in picks]
    around = [covered(frames[i], turned(frames[i].c2w, t)) for i in picks for t in turns]
    return {"on_path": round(float(np.mean(on)), 3), "surround": round(float(np.mean(around)), 3), "views": len(picks)}


def path_corridor(centers, floor, metric, half_width=0.35, window=9):
    """Floor patches under the filmed path: whoever filmed walked there, so there is floor even where the video never
    showed it (7 Dec: the DL3DV furniture store filmed shelves at eye height and the site had 1 m² to walk on). Each
    patch is a square of `half_width` metres around the foot of a camera, at that camera's own height minus the phone
    height (a running median along the walk), so on stairs and tiers the patches climb with the walker instead of
    laying a flat sheet; near the floor estimate they snap to it. World up is -Y; triangles face up.
    centers: [N, 3] camera centres in walking order. Returns (vertices [M, 3], faces [K, 3], info)."""
    empty = (np.zeros((0, 3)), np.zeros((0, 3), np.int64))
    feet = path_feet(centers, floor, metric, window)
    if "skipped" in feet:
        return (*empty, feet)
    centers = bridge_gaps(centers, half_width * feet["unit"] / 3, MAX_BRIDGE * feet["unit"])
    feet = path_feet(centers, floor, metric, window)
    foot, raised, unit = feet["foot"], feet["raised"], feet["unit"]
    r = half_width * unit
    kept, last = [], None
    for i, c in enumerate(centers):
        if last is None or np.hypot(*(c[[0, 2]] - centers[last][[0, 2]])) >= r / 2:
            kept.append(i)
            last = i
    vertices, faces = [], []
    for k, i in enumerate(kept):
        x, z, y = centers[i, 0], centers[i, 2], foot[i]
        vertices += [(x - r, y, z - r), (x + r, y, z - r), (x + r, y, z + r), (x - r, y, z + r)]
        faces += [(4 * k, 4 * k + 1, 4 * k + 2), (4 * k, 4 * k + 2, 4 * k + 3)]  # normal -Y: facing up
    return (np.array(vertices), np.array(faces, np.int64),
            {"patches": len(kept), "metres_wide": 2 * half_width, "phone_height": round(raised / unit, 2)})


MAX_BRIDGE = 2.0  # metres: a longer jump between neighbouring frames is not bridged with walkway


def bridge_gaps(centers, spacing, max_gap):
    """The camera path with points added along every jump between neighbouring frames longer than `spacing` (along
    the floor) and at most `max_gap`. Training frames are a sample of the video, and the camera solve drops frames
    where it loses track (plain walls, a narrow passage): 10 Dec, a 33-min walk had 16 jumps of 0.5-1.4 m, holes that cut the
    walkway into islands. A longer jump is left alone: the path between is unknown."""
    if len(centers) < 2:
        return centers
    out = [centers[:1]]
    for a, b in zip(centers[:-1], centers[1:]):
        gap = float(np.hypot(*(b[[0, 2]] - a[[0, 2]])))
        if spacing < gap <= max_gap:
            n = int(np.ceil(gap / spacing))
            out.append(a + (b - a) * (np.arange(1, n)[:, None] / n))
        out.append(b[None])
    return np.concatenate(out)


def path_feet(centers, floor, metric, window=9):
    """Where the filmer's feet were under each camera: the camera's height minus the phone height (a running median
    along the walk, so stairs and tiers climb), snapped to the floor estimate near it. World up is -Y.
    Returns {"foot": [N] y values, "raised": phone height in scene units, "unit": scene units per metre} or
    {"skipped": reason}."""
    if len(centers) < 2:
        return {"skipped": "too few cameras"}
    height = float(np.median(centers[:, 1]))
    raised = (floor["y"] - height) if floor else None  # y points down: the floor has the larger y
    if metric:
        if raised is None or not 0.9 <= raised <= 2.2:
            raised = HAND_HEIGHT
        unit = 1.0
    else:
        if raised is None or raised <= 0:
            return {"skipped": "no floor and no metric scale"}
        unit = raised / HAND_HEIGHT  # scene units per metre
    half = len(centers) // 2 if len(centers) < window else window // 2
    foot = np.array([np.median(centers[max(0, i - half):i + half + 1, 1]) for i in range(len(centers))]) + raised
    if floor:
        # Within HAND_SWAY of the floor the feet are on it: people raise and lower the phone to film things (a 33-min walk,
        # 10 Dec: camera height 5th-95th percentile spread 0.66 m on a flat floor; with a 15 cm snap only half the
        # walkway lay on the floor and the rest floated up to 0.33 m off it). Beyond, the walkway ramps up to the
        # camera-derived height by 2 x HAND_SWAY (steps of at most 2 x the slope: still climbable), so stairs and
        # tiers climb with the walker.
        dev = foot - floor["y"]
        sway = HAND_SWAY * unit
        lifted = np.where(np.abs(dev) < 2 * sway, np.sign(dev) * 2 * np.maximum(np.abs(dev) - sway, 0), dev)
        foot = floor["y"] + lifted
    return {"foot": foot, "raised": raised, "unit": unit}


def clear_walked_space(vertices, faces, centers, floor, metric, half_width=0.35, step=0.05, headroom=0.3):
    """Faces to keep: everything except surfaces inside the space the filmer walked through, from just above their
    feet (`step`) to just above the phone, within `half_width` of the path. Someone walked there, so nothing solid
    was there; the walkway laid under the path (path_corridor, which climbs stairs with the walker) is what they
    walk on. Thin noise a few cm above the walkway would still hide it from the navigation mesh (Recast needs the
    walker's clearance above a surface), so `step` is small.
    10 Dec, a 33-min walk: a glossy stone floor reconstructed as a band of noisy layers 0.2-0.35 m thick; the corridor laid at
    the lowest layer was buried under the others (96% of it had a surface within 1.2 m above), so the walk had 7 m²
    to walk on and the walker stood on the top layer, its eye 0.55 m above where the phone had been. Walls stay: a
    wall closer than `half_width` to the path is cut only where the filmer's body passed. Returns a bool mask."""
    keep = np.ones(len(faces), bool)
    feet = path_feet(centers, floor, metric)
    if "skipped" in feet or not len(faces):
        return keep
    centers = bridge_gaps(centers, half_width * feet["unit"] / 3, MAX_BRIDGE * feet["unit"])
    feet = path_feet(centers, floor, metric)
    unit = feet["unit"]
    # The smoothed feet (running median, snapped to the floor on the flat): a camera's own height bobs 10-25 cm with
    # the hand (a 33-min walk v3 first try, 10 Dec: clearing above the highest raw foot left the noisy layers 0.1-0.25 m
    # above the walkway and the walker stood on them). Below, a face is tested against the highest smoothed foot of
    # the cameras near it, so where stairs start (the median lags) the steps ahead still count as floor.
    foot = feet["foot"]
    from scipy.spatial import cKDTree
    middle = vertices[faces].mean(1)
    tree = cKDTree(centers[:, [0, 2]])
    near = tree.query_ball_point(middle[:, [0, 2]], half_width * unit)
    for t, cams in enumerate(near):
        if not cams:
            continue
        cams = np.asarray(cams)
        # Inside: above the highest nearby foot by a step, and below the highest nearby phone plus some headroom.
        y = middle[t, 1]
        if foot[cams].min() - step * unit > y > centers[cams, 1].min() - headroom * unit:
            keep[t] = False
    return keep


def estimate_floor(vertices, faces):
    """Lowest large horizontal surface (world up is -Y after namma.sfm.level_and_center)."""
    tri = vertices[faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = np.linalg.norm(normals, axis=1)
    up = np.abs(normals[:, 1]) > 0.9 * np.maximum(area, 1e-12)
    if area[up].sum() <= 0:
        return None
    heights = tri[up].mean(1)[:, 1]  # larger y = lower (y points down)
    hist, edges = np.histogram(heights, bins=100, weights=area[up])
    lowest_big = [i for i in range(len(hist)) if hist[i] > 0.05 * hist.sum()]
    if not lowest_big:
        return None
    i = max(lowest_big)
    return {"y": float((edges[i] + edges[i + 1]) / 2), "up": [0.0, -1.0, 0.0],
            "area_fraction": float(hist[i] / hist.sum())}
