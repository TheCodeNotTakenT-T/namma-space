"""Learned features for the camera solve, on the GPU: ALIKED keypoints (BSD-3-Clause) matched by LightGlue (cvg/LightGlue,
Apache-2.0 code and weights); pairs chosen along the walk and by look-alike retrieval with DINOv2 (Apache-2.0, via timm).
The matches go into COLMAP's database; pycolmap verifies them geometrically and maps them exactly as SIFT's (namma.sfm).

Why: an indoor walk has long plain walls and floors where SIFT finds few features and frames drop out of the solve.
ALIKED + LightGlue keep more of them connected, and on the GPU a long walk is matched in minutes instead of hours.
Pairs: each frame with its next `match_overlap` frames in walking order (joins between videos included), with frames
32, 64, 128 ... further on, and with the `retrieval` most similar frames elsewhere in the walk (revisits and loops).
"""
import math
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
import pycolmap

RETRIEVAL_MODEL = "vit_small_patch14_dinov2.lvd142m"  # timm; DINOv2 weights are Apache-2.0
THUMB = 224


def available():
    """True when ALIKED + LightGlue can run here (the package is installed and a CUDA GPU is present)."""
    try:
        import torch
        import lightglue  # noqa: F401
        return torch.cuda.is_available()
    except Exception:
        return False


def _load(path, long_side):
    """The image at `long_side` (never enlarged), its scale and a thumbnail for retrieval."""
    bgr = cv2.imread(str(path))
    if bgr is None:
        raise RuntimeError(f"Cannot read {path}")
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    scale = min(1.0, long_side / max(rgb.shape[:2]))
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1.0 else rgb
    thumb = cv2.resize(rgb, (THUMB, THUMB), interpolation=cv2.INTER_AREA)
    return small, scale, (rgb.shape[1], rgb.shape[0]), thumb


def extract(images, names, sc, status):
    """ALIKED keypoints and descriptors per frame, in the frame's full-resolution pixels; and thumbnails."""
    import torch
    from lightglue import ALIKED
    device = torch.device("cuda")
    model = ALIKED(max_num_keypoints=sc.max_keypoints, detection_threshold=0.01).eval().to(device)
    feats, thumbs = {}, []
    with ThreadPoolExecutor(4) as pool, torch.inference_mode():
        loads = pool.map(lambda name: _load(images / name, sc.feature_long_side), names)
        for k, (name, (small, scale, size, thumb)) in enumerate(zip(names, loads)):
            image = torch.from_numpy(small).to(device).permute(2, 0, 1).float()[None] / 255.0
            out = model({"image": image})
            kps = (out["keypoints"][0].float() + 0.5) / scale - 0.5  # LightGlue's pixel-centre origin, full resolution
            feats[name] = {"keypoints": kps, "descriptors": out["descriptors"][0].half(),
                           "image_size": torch.tensor(size, device=device, dtype=torch.float32)}
            thumbs.append(thumb)
            if k % 50 == 0:
                status(f"Learned features (ALIKED, GPU): {k + 1}/{len(names)} frames", progress=0.3 * k / len(names))
    return feats, np.stack(thumbs)


def retrieval_descriptors(thumbs, log):
    """One DINOv2 vector per frame (unit length), or None when the model cannot be loaded here."""
    import torch
    try:
        import timm
        model = timm.create_model(RETRIEVAL_MODEL, pretrained=True, num_classes=0, img_size=THUMB).eval().cuda()
    except Exception as error:  # retrieval finds loops; the walk order alone still connects the frames
        log(f"WARNING look-alike retrieval unavailable ({type(error).__name__}: {error}); matching along the walk only")
        return None
    mean = torch.tensor([0.485, 0.456, 0.406], device="cuda")[:, None, None]
    std = torch.tensor([0.229, 0.224, 0.225], device="cuda")[:, None, None]
    out = []
    with torch.inference_mode():
        for chunk in np.array_split(thumbs, max(1, math.ceil(len(thumbs) / 64))):
            batch = (torch.from_numpy(chunk).cuda().permute(0, 3, 1, 2).float() / 255.0 - mean) / std
            out.append(torch.nn.functional.normalize(model(batch).float(), dim=-1))
    return torch.cat(out)


def frame_pairs(n, overlap, retrieval, desc):
    """Index pairs (i < j): neighbours along the walk, hops of 32, 64, ..., and look-alike frames further away."""
    import torch
    pairs = set()
    for i in range(n):
        pairs.update((i, j) for j in range(i + 1, min(n, i + overlap + 1)))
        hop = 32
        while i + hop < n:
            pairs.add((i, i + hop))
            hop *= 2
    if desc is not None and retrieval > 0 and n > 2 * overlap + 2:
        sim = desc @ desc.T
        idx = torch.arange(n, device=desc.device)
        sim[(idx[:, None] - idx[None, :]).abs() <= overlap] = -2.0  # neighbours are matched anyway
        top = sim.topk(min(retrieval, n - 1), dim=1).indices.cpu().numpy()
        pairs.update((min(i, int(j)), max(i, int(j))) for i in range(n) for j in top[i] if int(j) != i)
    return sorted(pairs)


def match(feats, names, pairs, ids, db, status, batch=8):
    """LightGlue on every pair, `batch` pairs at a time when their keypoint counts agree (ALIKED's top-k gives every
    textured frame the same count); batching needs LightGlue's point pruning off and still ran 1.8x (4096 keypoints)
    to 2.7x (2048) faster in a laptop-GPU test. Raw matches go into the database; pycolmap verifies them next."""
    import torch
    from lightglue import LightGlue
    model = LightGlue(features="aliked", mp=True, width_confidence=-1).eval().cuda()
    found, done = 0, 0

    def run(chunk):
        nonlocal found
        sides = [{key: torch.stack([feats[names[pair[k]]][key].float() for pair in chunk]) for key in feats[names[0]]}
                 for k in (0, 1)]
        out = model({"image0": sides[0], "image1": sides[1]})
        for (i, j), m in zip(chunk, out["matches"]):
            m = m.cpu().numpy().astype(np.uint32)
            if len(m):
                id_i, id_j = ids[names[i]], ids[names[j]]
                db.write_matches(id_i, id_j, m) if id_i < id_j else db.write_matches(id_j, id_i, m[:, ::-1].copy())
                found += 1

    with torch.inference_mode():
        chunk, shape = [], None
        for i, j in pairs:
            this = (len(feats[names[i]]["keypoints"]), len(feats[names[j]]["keypoints"]))
            if chunk and (this != shape or len(chunk) == batch):
                run(chunk)
                done += len(chunk)
                chunk = []
                if done % 400 < batch:
                    status(f"Matching frame pairs (LightGlue, GPU): {done}/{len(pairs)}", progress=0.3 + 0.6 * done / len(pairs))
            chunk.append((i, j))
            shape = this
        if chunk:
            run(chunk)
    return found


def run(ws, sc, db_path, images, videos):
    """Fill the database at db_path: images with one camera per video, ALIKED keypoints, LightGlue matches, verified
    two-view geometries. Returns statistics for the stage receipt."""
    started = time.time()

    def status(message, progress=None):
        ws.status(stage="sfm", message=message, progress=progress)

    pycolmap.Database.open(db_path).close()  # import_images needs the database file to exist
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = sc.camera_model
    for members in videos.values():  # one camera model per video, as with SIFT
        pycolmap.import_images(db_path, images, pycolmap.CameraMode.SINGLE, members, reader)
    db = pycolmap.Database.open(db_path)
    try:
        ids = {image.name: image.image_id for image in db.read_all_images()}
        names = sorted(ids)
        feats, thumbs = extract(images, names, sc, status)
        for name in names:  # COLMAP's pixel origin is the corner of the first pixel
            db.write_keypoints(ids[name], (feats[name]["keypoints"] + 0.5).cpu().numpy().astype(np.float32))
        extracted = time.time()
        desc = retrieval_descriptors(thumbs, ws.log) if sc.retrieval > 0 else None
        pairs = frame_pairs(len(names), sc.match_overlap, sc.retrieval, desc)
        found = match(feats, names, pairs, ids, db, status)
    finally:
        db.close()
    matched = time.time()
    pairs_file = ws.sfm / "pairs.txt"
    pairs_file.write_text("".join(f"{names[i]} {names[j]}\n" for i, j in pairs))
    status("Checking the matches geometrically (RANSAC)", progress=0.9)
    options = pycolmap.TwoViewGeometryOptions()
    options.ransac.max_num_trials = 20000
    options.ransac.min_inlier_ratio = 0.1
    pycolmap.verify_matches(db_path, pairs_file, options)
    db = pycolmap.Database.open(db_path)
    try:
        verified = db.num_verified_image_pairs()
    finally:
        db.close()
    return {"features": "aliked+lightglue", "keypoints_per_frame": round(float(np.mean([len(f["keypoints"]) for f in feats.values()]))),
            "pairs": len(pairs), "matched_pairs": found, "verified_pairs": verified, "retrieval": desc is not None,
            "seconds_extract": round(extracted - started, 1), "seconds_match": round(matched - extracted, 1),
            "seconds_verify": round(time.time() - matched, 1)}
