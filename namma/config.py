"""Pipeline settings. Defaults target indoor walkthrough videos from a few minutes to a whole floor (~30 minutes),
on one large GPU. A job keeps the settings it was created with (job.json), so changing a default here affects new jobs."""
import dataclasses
import hashlib
import json
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class FramesConfig:
    shift: float = 0.07          # median image motion between keyframes, fraction of width
    min_gap: float = 0.15        # seconds; lets fast camera moves still get enough frames
    max_gap: float = 0.5         # seconds; guarantees >= 2 frames/s (a walk forward barely moves the image, so the
                                 # motion trigger alone leaves ~1 frame per metre walked: too few views for fine detail)
    window: float = 0.2          # seconds searched around a trigger for the sharpest frame
    min_rel_sharp: float = 0.8   # sharpness relative to the +-1 s rolling median
    sharp_width: int = 1920
    flow_width: int = 640
    jpeg_quality: int = 95
    max_frames: int = 6000       # per video (a 30-minute walk at 2-3 frames/s fits); above it frames are thinned evenly
    start_s: float = 0.0
    end_s: float = 0.0           # 0 = until the end


@dataclass
class SfmConfig:
    features: str = "auto"       # "auto": SIFT (most precise poses), then ALIKED + LightGlue on the GPU if SIFT leaves
                                 # over 10% of the frames unplaced; "aliked": learned first; "sift": SIFT only
    aliked_first_frames: int = 2500  # "auto" with at least this many frames tries ALIKED first: on long walks SIFT
                                 # tends to leave frames unplaced, and the second solve then doubles the time (a 33-min
                                 # walk, 9-10 Dec: SIFT 73% then ALIKED 100%, 6.5 h for both). 0 = always SIFT first
    max_keypoints: int = 4096    # ALIKED keypoints per frame
    feature_long_side: int = 1600  # ALIKED runs on the frame scaled to this long side
    match_overlap: int = 12      # GPU matching (ALIKED, or SIFT on the GPU): each frame with this many next frames
    retrieval: int = 10          # along the walk, and with this many look-alike frames elsewhere (DINOv2; 0 = off)
    max_image_size: int = 3200   # SIFT extraction resolution (long side)
    max_features: int = 8192
    camera_model: str = "OPENCV"
    overlap: int = 20            # sequential neighbours matched per frame
    quadratic_overlap: int = 10  # second pass: +1,+2,+4,... long-range hops
    loop_detection: bool = True  # COLMAP matcher only, if the vocabulary tree can be fetched
    sift_matcher: str = "auto"   # "colmap": COLMAP's CPU matcher with guided matching (pairs: overlap, quadratic_overlap,
                                 # loop_detection); "gpu": COLMAP's matching rule (nearest descriptor, ratio 0.8, angle
                                 # 0.7, both ways) on the GPU for match_overlap walk neighbours and `retrieval` DINOv2
                                 # look-alikes, then pycolmap's check with fewer RANSAC trials (namma.matching); "auto":
                                 # the GPU whenever CUDA is there (10 Dec: COLMAP's CPU matcher passed 50 GB on a 7-min
                                 # video and molab reclaimed the sandbox), COLMAP's CPU matcher only without a GPU.
                                 # COLMAP's way, 8,585 frames on molab's 4 CPU cores meant ~300k pairs at 0.6-1.7 s of
                                 # CPU each (29 Nov)
    vocab_tree_url: str = ("https://github.com/colmap/colmap/releases/download/3.11.1/"
                           "vocab_tree_faiss_flickr100K_words256K.bin")
    mapper: str = "auto"         # auto = global, then incremental if registration is low
    max_global_error: float = 1.5  # px at the feature resolution; above this after refining (or with outlier cameras)
                                   # the incremental mapper also runs, for walks up to incremental_max_frames frames
    incremental_max_frames: int = 1500  # longer walks: the incremental mapper only when the global mapper finds nothing
                                        # (hours on 4 CPU cores), and SIFT matching on the GPU (sift_matcher "auto")
    outlier_factor: float = 6.0    # cameras farther than this x the median distance from the median centre are outliers
    min_registered: float = 0.5  # below this the job stops; below warn_registered it continues with a warning
    warn_registered: float = 0.9
    train_long_side: int = 1920  # training image size after undistortion


@dataclass
class PriorsConfig:
    enabled: bool = True
    # 11 Dec 2026: MoGe's weights left Ruicheng/ for microsoft/ and became CC BY-NC-SA (non-commercial). The default is
    # now Depth Anything V2 Small (Apache-2.0): relative depth, fitted to each frame's camera-solve points, with the metric
    # scale from the phone's height above the floor. "microsoft/moge-3-vitl" still works here for non-commercial use.
    model: str = "depth-anything/Depth-Anything-V2-Small-hf"
    fallback_model: str = ""
    phone_height_m: float = 1.45  # how high the phone was held (eye level); sets the metric scale with a relative model
    refine_steps: int = 3        # MoGe-3's sparse 3D refinement steps (its default)
    resolution_level: int = 9
    min_points: int = 30         # sparse points needed to trust a frame's depth scale
    image_long_side: int = 2880  # training images are undistorted from the original frames at this size. 1920 until
                                 # 6 Dec: half of a 4K video's detail, and walking up to anything showed the blur
    prior_long_side: int = 960   # MoGe maps are stored at this size; training upsamples them. MoGe's own detail is
                                 # about this fine (it works on a ~2,500-token grid); 1920 took 4x the disk and RAM
                                 # (a 30-minute walk: ~67 GB of maps on disk instead of ~17 GB)


# Settings added after jobs already existed. A stage's hash leaves them out while they are at these defaults,
# so jobs finished before the option existed are not re-run just because the code gained it.
LATER_DEFAULTS = {("train", "ppisp"): False, ("train", "part_frames"): 700, ("train", "max_parts"): 8,
                  ("train", "max_splats"): 5_000_000, ("train", "pose_opt"): True, ("train", "pose_opt_lr"): 1e-5,
                  ("train", "pose_opt_reg"): 1e-6, ("train", "init"): "dense", ("train", "init_voxel"): 0.03,
                  ("train", "init_fraction"): 0.5, ("train", "coarse_to_fine"): False, ("train", "visible_adam"): False,
                  ("train", "means_lr_scale"): None, ("train", "steps_per_frame"): 45.0, ("train", "max_steps"): 80_000,
                  ("train", "erank_lambda"): 0.01, ("train", "carve_radius"): 0.25, ("train", "carve_every"): 500,
                  ("priors", "fallback_model"): "Ruicheng/moge-2-vitl-normal", ("priors", "refine_steps"): 3,
                  ("priors", "phone_height_m"): 1.45,
                  ("mesh", "edge_filter"): 0.04, ("mesh", "fill_from_priors"): True, ("mesh", "gpu"): True,
                  ("sfm", "features"): "auto", ("sfm", "aliked_first_frames"): 0, ("sfm", "max_keypoints"): 4096, ("sfm", "feature_long_side"): 1600,
                  ("sfm", "match_overlap"): 12, ("sfm", "retrieval"): 10, ("sfm", "incremental_max_frames"): 1500,
                  ("sfm", "sift_matcher"): "auto", ("mesh", "large_extent"): 10.0, ("mesh", "large_max_voxel"): 0.06,
                  ("mesh", "large_max_depth"): 6.0, ("mesh", "trunc_metres"): 0.08, ("train", "collapse_drop"): 1.5,
                  ("train", "max_rollbacks"): 2, ("train", "fade_start"): 0.6, ("train", "gauge_fix"): True,
                  ("train", "appearance_mode"): "affine"}


# Per-strategy values of the TrainConfig fields left at None (gsplat simple_trainer's defaults and its mcmc preset).
STRATEGY_DEFAULTS = {"default": {"init_opacity": 0.1, "init_scale": 1.0, "opacity_reg": 0.0, "scale_reg": 0.0},
                     "mcmc": {"init_opacity": 0.5, "init_scale": 0.1, "opacity_reg": 0.01, "scale_reg": 0.01}}


@dataclass
class TrainConfig:
    # 9 Dec (recipe freeze): new jobs train with the published gsplat MCMC recipe ("plain"): 1M splats, 30k steps, sparse
    # SfM start, no depth/normal priors, needle penalty, carving, colour maps or pose correction. Evidence, plain vs ours:
    # Room photos 30.92 / LPIPS 0.155 vs 30.76 / 0.150 (tie); DL3DV store video 27.88 / 0.114 vs 27.75 / 0.106 (tie);
    # phone footage of two rooms 21.2 / 0.596 vs 18.45 / 0.648, and ours without depth collapsed to 17.2. Ours is
    # never clearly better and is unstable on phone footage. Each addition stays available as a setting; existing jobs
    # keep their stored values (LATER_DEFAULTS lists the old ones). Large spaces may look softer at 1M (church, 6 Dec).
    # 12 Dec (geometry back on): with Depth Anything priors, the plain recipe's off-path haze was measured as depth_err
    # (median |log(rendered depth / prior)| on held-out frames). Round 1 classroom, same frames, solve and priors:
    # plain 23.20 dB / LPIPS 0.310 / depth_err 0.376 (61% of pixels >25% off), and plain collapsed to 18.0 dB on a
    # second run; depth 0.2->0.02 + normals 0.05 + dense start 24.30 / 0.268 / 0.158 (22%); the same plus the needle
    # penalty and carving 24.33 / 0.276 / 0.138 (18%). New jobs train with the last. All of it is skipped on a space
    # without priors (dense start, depth/normal losses) or without metric scale (carving).
    steps: int = 30_000          # at least this many steps per pass
    steps_per_frame: float = 20.0  # and this many per training frame (0 = steps only), at most max_steps. 30k steps over
    max_steps: int = 80_000        # 1,330 frames (church, 6 Dec) showed each frame ~22 times and left it soft; over 3,803
                                   # (33-min multi-room walk, 10 Dec) 8 times: 21.5 dB, smeared; 80k steps: 23.9 dB, sharp. Under 1,500
                                   # training frames (Room, DL3DV store, church) this changes nothing: 30k is more
    strategy: str = "mcmc"       # "mcmc" (Round 1 room); "default" = original 3DGS densification (33-min multi-room walk 10 Dec: 21.5 dB where MCMC collapsed; the train stage falls back to it)
    cap_max: int = 1_000_000     # mcmc only, per model, and at most what the GPU holds (namma.trainer.gpu_cap: ~60k
                                 # Gaussians per GiB). 1M until 6 Dec: the church's 1,060 m2 got 1.83M splats, 7x thinner
                                 # than the classroom's, and blurred up close. (One 3M model collapsed to fog in November,
                                 # cause not found; carve_radius and erank_lambda target the floaters behind it)
    part_frames: int = 3000      # mcmc only: a space with more frames than this trains in parts of about this many frames,
                                 # each with its own cap_max, then merged (namma.trainer); 0 = always one model. 700 until
                                 # 6 Dec: the church (1,330 frames) was split in two and stitched; one model fits the GPU
    part_min_extent: float = 25.0  # metres: a space whose cameras span less (one room or hall, however long the walk) is
                                   # one model. The Round 1 classroom (713 frames) split in two scored 19.7 dB with a
                                   # smeared foreground (Molab, 29 Nov); as one model in Round 1 it scored 20.7 dB.
                                   # Laptop test, same budget (219 frames, 18k steps, 485k): one model cc_psnr 24.69 /
                                   # cc_ssim 0.892 / LPIPS 0.227 vs 2 parts + joint 24.56 / 0.890 / 0.228, so splitting
                                   # a room adds no detail. Parts score ~1 dB higher in plain PSNR only because colour
                                   # maps frozen after the whole pass push exposure changes into the scene
    joint_steps: Optional[int] = None  # after the merge, all parts train together this many steps (None = steps / 2), so
                                       # that the seams, and what each part grew to hide its frozen neighbour's errors, go.
                                       # Laptop classroom test (219 frames, 2 parts, 29 Nov): 21.39 dB / SSIM 0.876 /
                                       # LPIPS 0.228 with it, 20.79 / 0.870 / 0.241 without
    # part_min_extent and joint_steps are deliberately not in LATER_DEFAULTS: training made with the old parts is redone.
    max_parts: int = 8
    max_splats: int = 1_000_000  # all parts together, the browser's budget (~120 MB web model): each part gets at most
                                 # max_splats / parts
    max_gaussians: int = 6_000_000  # default only: densification stops here (web viewer limit)
    sh_degree: int = 3
    sh_degree_interval: int = 1000
    ssim_lambda: float = 0.2
    opacity_reg: Optional[float] = None  # None = STRATEGY_DEFAULTS
    scale_reg: Optional[float] = None
    init_opacity: Optional[float] = None
    init_scale: Optional[float] = None
    depth_lambda: float = 0.2    # log-depth L1 against aligned priors, decays to depth_lambda_end
    depth_lambda_end: float = 0.02
    normal_lambda: float = 0.05  # 1 - cos against prior normals, from normal_start
    normal_start: int = 3000
    appearance: bool = False     # per-image colour correction (exposure / white balance). Off by default since 9 Dec:
                                 # Room (recipe v3, 39 held-out views) 30.57 dB / LPIPS 0.155 without it, 30.09 / 0.158
                                 # with the affine map, 30.16 / 0.156 with exposure-only (plain gsplat 30.92 / 0.155);
                                 # DL3DV store: the affine map cost 2.1 dB; a single phone-filmed room (26.1 dB) trained without it.
                                 # Film with exposure locked; turn it on only for footage whose brightness jumps.
    appearance_mode: str = "affine"  # "affine": a 3x3 colour map + offset per frame; "exposure": one brightness gain per
                                     # frame (namma.trainer.exposure_only)
    ppisp: bool = False          # NVIDIA PPISP instead: exposure, vignetting, colour and response curve per frame (needs the ppisp package)
    pose_opt: bool = False       # learn a small pose correction per training frame (gsplat's CameraOptModule recipe).
                                 # Off by default since 9 Dec: Room (recipe v3, colour maps off) 30.76 dB / SSIM 0.928 /
                                 # LPIPS 0.150 without it, 30.57 / 0.923 / 0.155 with it (plain gsplat 30.92 / 0.926 /
                                 # 0.155). Existing jobs keep their stored value (LATER_DEFAULTS still lists True).
    pose_opt_lr: float = 1e-5
    pose_opt_reg: float = 1e-6
    init: str = "dense"          # "dense": SfM points + depth-prior points that neighbouring frames agree on, starting
                                 # faint; "sparse": SfM points only. Classroom test (6,000 steps): LPIPS 0.267 vs 0.296,
                                 # SSIM 0.858 vs 0.854, PSNR 20.17 vs 20.23 dB
    init_voxel: float = 0.03     # metres: at most one depth point per voxel
    init_fraction: float = 0.5   # depth points: at most this fraction of cap_max
    coarse_to_fine: bool = False  # early steps at 1/4 and 1/2 resolution: ~16% faster, ~0.3 dB lower (classroom test)
    visible_adam: bool = False   # SelectiveAdam (update only the Gaussians a view saw): no faster in a room, ~0.35 dB
                                 # lower colour-matched PSNR in the classroom test
    means_lr_scale: Optional[float] = None  # position learning rate = 1.6e-4 x this (MCMC's position noise follows it).
                                 # None = the scene scale (1.1 x the farthest camera from the median camera, in units
                                 # where the median camera distance is 1), gsplat's rule for a camera ring around an
                                 # object. A walk through rooms gets 3-7x (a four-room walk 3.08, Gyan Mandir 6.6-6.8), and both
                                 # collapsed after step 2,500 (6 Dec); parts already use their own extent (30 Nov). The
                                 # church (5.49) trained in two parts on 6 Dec, each at about half the rate, and did not
                                 # collapse; as one model at the full 5.49 (7 Dec) it collapsed to 11.3 dB with 17,858 of
                                 # 5M splats left. The classroom (2.02) trains fine. Under test: 1.0 for the church
    erank_lambda: float = 0.01   # penalises needle-shaped Gaussians (effective rank below 2: one long axis), which look
                                 # right from the training views and streak from anywhere else (Hyung et al., NeurIPS 2024,
                                 # arXiv 2406.11672). 0 = off
    carve_radius: float = 0.25   # metres: the camera walked through this space, so nothing solid is within it of any
                                 # camera position. Gaussians there are floaters: every carve_every steps they are made
                                 # transparent (MCMC moves them to real surfaces) and the export leaves them out. Metric
                                 # scenes only; 0 = off. The church's first-frame preview was black with such haze
    carve_every: int = 500
    test_every: int = 24         # every Nth frame is held out for evaluation
    checkpoint_every: int = 2500
    preview_every: int = 2500
    max_bad_steps: int = 50      # consecutive non-finite steps before stopping
    min_psnr: float = 16.0       # held-out PSNR below this means training failed; stop before meshing
    fade_start: float = 0.6      # fraction of the steps after which the depth and normal priors and the needle penalty
                                 # fade linearly to zero, so the photos alone sharpen what they show. Room (7 Dec, plain
                                 # + one addition): priors cost 0.51 dB and LPIPS 0.155 -> 0.200 (filmed detail
                                 # blurred), while they and the penalty keep unseen parts solid. 1 = no fade
    gauge_fix: bool = True       # keep the mean of the per-image colour maps at identity and the mean pose correction at
                                 # zero, so the shared scene cannot drift together with them. Room (7 Dec): colour maps
                                 # cost 1.95 dB and pose corrections 0.41 dB on held-out photos, which are rendered with
                                 # neither
    collapse_drop: float = 1.5   # dB: the held-out score (checked every checkpoint_every steps) staying this far under
                                 # its best at two checks in a row, or twice this far at once, is a collapse: training
                                 # goes back to its best point with positions at half the rate (namma.trainer.optimise)
    max_rollbacks: int = 2       # after these, a pass that still collapses stops early and keeps its best point
    normalize_world: bool = True  # train at gsplat's scale (median camera distance 1); export stays metric

    def value(self, name):
        """A field left at None takes the strategy's default."""
        value = getattr(self, name)
        return STRATEGY_DEFAULTS[self.strategy][name] if value is None else value


@dataclass
class MeshConfig:
    voxel: float = 0.02          # metres (scene is metric after the priors stage)
    trunc_voxels: float = 0.0    # TSDF surface band in voxels; 0 = from trunc_metres (4 voxels on a scene without metric
                                 # scale). Was 4 until 6 Dec: on the CPU's 6 cm large-space grid, 24 cm thick surfaces
                                 # closed the gaps between the church's chair rows; then 3, too thin on the 2 cm grid
    trunc_metres: float = 0.08   # the band must be wider than the rendered depth's noise, and never under 3 voxels. On a
                                 # noisy test model (classroom, 2,000 steps, 7 Dec), 2 cm grid: a 6 cm band broke walls
                                 # and floor apart (74 m2 of surface, no walkable floor), 8 cm kept 129 m2 and 39 m2 to
                                 # walk. 6 cm grid: 2 voxels kept 68 m2 of surface, 3 voxels 167 m2 (38 m2 to walk)
    max_depth: float = 12.0
    render_long_side: int = 1280
    max_views: int = 600         # per part of a large space
    min_alpha: float = 0.5
    edge_filter: float = 0.04    # a rendered depth pixel whose neighbours differ by more than this fraction of its depth
                                 # sits on an edge, where the render blends front and back: left out (0 = keep all), so
                                 # no surface is fused across the gap between two objects
    fill_from_priors: bool = True  # where the render is too faint (alpha < min_alpha: plain walls the splats only half
                                   # cover), fuse the frame's aligned MoGe depth instead, so walls are closed
    gpu: bool = True             # fuse on the GPU (Open3D's VoxelBlockGrid) when Open3D has CUDA: a 2 cm grid of a large
                                 # space fits there; otherwise the CPU volume with the large-space rule below
    target_triangles: int = 200_000   # viewer limit is 250,000
    path_corridor: float = 0.35  # metres either side of the filmed path that are always walkable (namma.mesh.path_corridor;
                                 # 0 = off). Not in LATER_DEFAULTS on purpose: rebuilding an older job redoes its
                                 # collision mesh and website (minutes), not its training
    min_component_fraction: float = 0.002
    large_extent: float = 10.0   # metres: when the cameras span more (2-98% on the floor), the CPU volume's grid is
    large_max_voxel: float = 0.03  # coarser (span / 400, at most this), depth is fused only up to large_max_depth, and a
    large_max_depth: float = 8.0   # big raw mesh is clustered before cleaning. A 16 m hall at 2 cm and 12 m (Gyan Mandir,
                                   # 30 Nov, 2.4M splats of a soft model) was killed during this step, probably for memory.
                                   # 6 cm and 6 m until 6 Dec


@dataclass
class PlacesConfig:
    enabled: bool = True         # find places automatically (namma.places): doors, boards, stairs, water, washrooms...
    model: str = "google/owlv2-base-patch16-ensemble"   # OWLv2 open-vocabulary detector (Apache-2.0)
    threshold: float = 0.3       # detection score a box needs
    max_views: int = 300         # frames looked at, evenly along the walk
    min_views: int = 3           # minimum frames to form a candidate. Public pins also pass places.publication_issue.
    max_places: int = 40
    max_distance: float = 8.0    # metres from the camera; farther detections are too uncertain to place
    revision: int = 10           # raised when the places code changes, so finished spaces find their places again
                                 # (2: 11 Dec, collision-mesh rays without rtree; revision 1 found nothing. 3: ceiling
                                 # fans as a distractor, size-aware merging, weak same-class ghosts dropped.
                                 # 4: final merge pass, edge-cut boxes skipped, parts of bigger objects dropped.
                                 # 5: every phrase scored per box, ambiguous boxes left to distractors; only side cuts.
                                 # 6: projector phrases and 0.72, smoke detector distractor.
                                 # 7: depth rendered from the splats when a frame has no depth prior.
                                 # 8: depth priors back. 9: sighting counts. 10: independent crop and duplicate checks.


@dataclass
class Config:
    frames: FramesConfig = field(default_factory=FramesConfig)
    sfm: SfmConfig = field(default_factory=SfmConfig)
    priors: PriorsConfig = field(default_factory=PriorsConfig)
    train: TrainConfig = field(default_factory=TrainConfig)
    mesh: MeshConfig = field(default_factory=MeshConfig)
    places: PlacesConfig = field(default_factory=PlacesConfig)

    def to_dict(self):
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data, stored=False):
        """Settings over the defaults. stored=True for a job's own config (job.json): a setting added after that job was
        made takes its LATER_DEFAULTS value, the one the job's hashes were kept for, not today's default (9 Dec: the
        defaults moved to the plain recipe, and older jobs must not retrain because of it)."""
        cfg = cls()
        if stored:
            for (section, key), value in LATER_DEFAULTS.items():
                if key not in (data or {}).get(section, {}):
                    setattr(getattr(cfg, section), key, value)
        for section, values in (data or {}).items():
            target = getattr(cfg, section)
            for key, value in values.items():
                if not hasattr(target, key):
                    raise KeyError(f"Unknown setting {section}.{key}")
                setattr(target, key, value)
        return cfg

    def stage_hash(self, *sections):
        """Hash of the settings a stage depends on; a change re-runs that stage."""
        data = {}
        for section in sections:
            values = dataclasses.asdict(getattr(self, section))
            for (owner, key), default in LATER_DEFAULTS.items():
                if owner == section and values.get(key) == default:
                    del values[key]
            data[section] = values
        blob = json.dumps(data, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


def smoke_config():
    """Tiny settings for the end-to-end test that runs before a long job."""
    cfg = Config()
    cfg.frames.end_s = 20.0
    cfg.frames.max_gap = 0.5
    cfg.sfm.max_image_size = 1600
    cfg.sfm.loop_detection = False
    cfg.sfm.min_registered = 0.2  # the smoke test proves the toolchain, not the opening seconds
    cfg.sfm.train_long_side = 960
    cfg.priors.image_long_side = 960
    cfg.priors.prior_long_side = 960
    cfg.train.steps = 1500
    cfg.train.steps_per_frame = 0
    cfg.train.cap_max = 200_000
    cfg.train.max_gaussians = 200_000
    cfg.train.checkpoint_every = 500
    cfg.train.preview_every = 500
    cfg.train.normal_start = 500
    cfg.train.sh_degree_interval = 300
    cfg.train.min_psnr = 12.0  # 1500 steps prove the toolchain, not the final quality
    cfg.mesh.voxel = 0.04
    cfg.mesh.max_views = 60
    cfg.mesh.target_triangles = 50_000
    cfg.places.max_views = 20
    return cfg
