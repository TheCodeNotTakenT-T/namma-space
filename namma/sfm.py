"""Camera poses with pycolmap (BSD-3).

Features: CPU SIFT first, as it gives the most precise poses; when it leaves more than 10% of the frames unplaced
(plain walls, long corridors), learned ALIKED keypoints matched by LightGlue on the GPU (namma.matching; commercially
usable licences) run as well, and they win if they place clearly more frames. COLMAP's GPU SIFT is SiftGPU, licensed
for non-profit research only, so it is never used: the PyPI pycolmap wheel has no CUDA.
Each video gets its own camera model (two phones, two lenses). Matching follows the walking order, so the end of one
video is matched with the start of the next, plus long-range pairs and loop detection (revisits, also across videos).
A long walk's SIFT features are matched on the GPU with COLMAP's own rule (namma.matching.match_sift): on molab's
4 CPU cores COLMAP's matcher would take many hours for ~8,000 frames.
The global mapper runs first; the incremental mapper is tried when too few frames register or the global solve is
inaccurate. The receipt reports how much of every video was placed, so a video that does not connect is named.
A run that stops part-way (a lost session) leaves its database; the next run continues it instead of starting over.
"""
import hashlib
import shutil
import sqlite3
import time
import urllib.request
from contextlib import closing

import cv2
import numpy as np
import pycolmap

from namma.workspace import read_json, write_json


def cam_from_world(image):
    pose = image.cam_from_world
    return pose() if callable(pose) else pose


def camera_center(image):
    pose = cam_from_world(image)
    R = np.asarray(pose.rotation.matrix())
    return -R.T @ np.asarray(pose.translation)


def _rotation_between(a, b):
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), float(np.dot(a, b))
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx / (1 + c)


def level_and_center(rec):
    """Rotate so the average camera 'up' becomes world -Y (OpenCV/COLMAP convention), centre on the cameras."""
    ups, centers = [], []
    for image in rec.images.values():
        if not image.has_pose:
            continue
        R = np.asarray(cam_from_world(image).rotation.matrix())
        ups.append(R.T @ np.array([0.0, -1.0, 0.0]))
        centers.append(camera_center(image))
    up = np.mean(ups, axis=0)
    R = _rotation_between(up, np.array([0.0, -1.0, 0.0]))
    t = -R @ np.median(centers, axis=0)  # median: one far-off camera must not move the origin
    rec.transform(pycolmap.Sim3d(1.0, pycolmap.Rotation3d(R), t))
    return {"up_tilt_deg": float(np.degrees(np.arccos(np.clip(-up[1] / np.linalg.norm(up), -1, 1)))),
            "up_consistency": float(np.linalg.norm(up))}


def _vocab_tree(ws, url, log):
    path = ws.root.parent / "_assets" / url.rsplit("/", 1)[-1]
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            log(f"Downloading vocabulary tree {url}")
            tmp = path.with_suffix(".part")
            urllib.request.urlretrieve(url, tmp)
            tmp.rename(path)
        except Exception as error:  # loop detection is an improvement, not a requirement
            log(f"Vocabulary tree unavailable ({error}); continuing without loop detection")
            return None
    return path


def outlier_cameras(rec, factor):
    """Registered images whose centre lies far outside the rest (global mapping can place a few absurdly)."""
    ids = [i for i, img in rec.images.items() if img.has_pose]
    if len(ids) < 5:
        return []
    centers = np.array([camera_center(rec.images[i]) for i in ids])
    dist = np.linalg.norm(centers - np.median(centers, axis=0), axis=1)
    limit = factor * max(float(np.median(dist)), 1e-9)
    return [i for i, d in zip(ids, dist) if d > limit]


def _summary(rec, total, factor=6.0):
    outliers = len(outlier_cameras(rec, factor))
    return {"registered": rec.num_reg_images() - outliers, "outlier_cameras": outliers, "total": total,
            "fraction": (rec.num_reg_images() - outliers) / max(total, 1),
            "points": rec.num_points3D(), "mean_reprojection_error": rec.compute_mean_reprojection_error(),
            "mean_track_length": rec.compute_mean_track_length()}


def _best(recs):
    return max(recs.values(), key=lambda r: (r.num_reg_images(), -r.compute_mean_reprojection_error())) if recs else None


EXTRACT_CHUNK = 250  # frames per SIFT extraction call: progress shows between calls


def _extracted(db):
    """{frame name: camera id} for the frames whose SIFT keypoints and descriptors are both in the database."""
    if not db.exists():
        return {}
    database = pycolmap.Database.open(db)
    try:
        return {image.name: image.camera_id for image in database.read_all_images()
                if database.exists_keypoints(image.image_id) and database.exists_descriptors(image.image_id)}
    finally:
        database.close()


def _sift(ws, sc, db, images, names, videos):
    """CPU SIFT features (COLMAP) into the database at db, then matches: COLMAP's CPU matcher, or its rule on the GPU
    for long walks (sfm.sift_matcher). Frames and pairs already in the database are skipped (COLMAP does this itself),
    so a run that was interrupted continues."""
    started = time.time()
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = sc.camera_model
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.use_gpu = False
    extraction.max_image_size = sc.max_image_size
    extraction.sift.max_num_features = sc.max_features
    have = _extracted(db)
    done = sum(name in have for name in names)
    if done:
        ws.log(f"SIFT features: {done:,} of {len(names):,} frames were extracted before")
    for k, members in enumerate(videos.values(), 1):  # one camera model per video
        camera = next((have[name] for name in members if name in have), -1)
        todo = [name for name in members if name not in have]
        for start in range(0, len(todo), EXTRACT_CHUNK):
            chunk = todo[start:start + EXTRACT_CHUNK]
            ws.status(stage="sfm", message=f"Extracting SIFT features (CPU): {done:,}/{len(names):,} frames "
                                           f"(video {k}/{len(videos)})", progress=None)
            reader.existing_camera_id = camera  # later chunks of a video share the camera its first chunk made
            pycolmap.extract_features(db, images, image_names=chunk, camera_mode=pycolmap.CameraMode.SINGLE,
                                      reader_options=reader, extraction_options=extraction, device=pycolmap.Device.cpu)
            done += len(chunk)
            if camera < 0:
                camera = _extracted(db).get(chunk[0], -1)
    seconds_features = round(time.time() - started, 1)

    from namma import matching as learned
    # "auto" = the GPU whenever there is one: COLMAP's CPU sequential matcher (guided, loop detection) climbed past
    # 50 GB on a 7-min hall video on molab (10 Dec) and the sandbox was reclaimed three times; the GPU path stayed ~5 GB.
    gpu = sc.sift_matcher == "gpu" or (sc.sift_matcher == "auto" and (
        len(names) > sc.incremental_max_frames or learned.cuda_available()))
    if gpu and not learned.cuda_available():
        ws.log("WARNING no CUDA GPU for SIFT matching: COLMAP's CPU matcher instead (hours for a long walk)")
        gpu = False
    if gpu:
        stats = learned.match_sift(ws, sc, db, images, names,
                                   lambda message, progress=None: ws.status(stage="sfm", message=message, progress=progress))
        return {"features": "sift", "seconds_features": seconds_features, **stats}

    matching = pycolmap.FeatureMatchingOptions()
    matching.use_gpu = False
    matching.guided_matching = True
    pairing = pycolmap.SequentialPairingOptions()
    pairing.overlap = sc.overlap
    pairing.quadratic_overlap = False
    vocab = _vocab_tree(ws, sc.vocab_tree_url, ws.log) if sc.loop_detection and len(names) > 60 else None
    if vocab:
        pairing.loop_detection = True
        pairing.vocab_tree_path = str(vocab)
        pairing.loop_detection_period = 5
        pairing.loop_detection_num_images = 30
        pairing.loop_detection_min_index_distance = 30
    ws.status(message=f"Matching neighbouring frames (overlap {sc.overlap}, loop detection {'on' if vocab else 'off'})")
    pycolmap.match_sequential(db, matching_options=matching, pairing_options=pairing, device=pycolmap.Device.cpu)
    if sc.quadratic_overlap > 0:
        far = pycolmap.SequentialPairingOptions()
        far.overlap = sc.quadratic_overlap
        far.quadratic_overlap = True
        ws.status(message="Matching long-range frame pairs")
        pycolmap.match_sequential(db, matching_options=matching, pairing_options=far, device=pycolmap.Device.cpu)
    return {"features": "sift", "matcher": "colmap", "loop_detection": bool(vocab), "seconds_features": seconds_features,
            "seconds_match": round(time.time() - started - seconds_features, 1)}


def _refine(ws, rec, db, images, factor):
    """Re-triangulate every verified match with the global solve's cameras fixed, then bundle-adjust: most of the
    incremental mapper's accuracy for a fraction of its time (classroom test, 219 frames: 1.63 -> 1.03 px and 21k ->
    37k points in 17 s; the incremental mapper reached 0.92 px in 210 s, and grows much faster with the frame count).
    It works on a copy: pycolmap's triangulate_points changes the reconstruction it is given, and on the 6,337-frame
    Gyan Mandir walk (30 Nov) an adjustment that diverged (mean error 1e149 px) replaced a good global solve (0.88 px)
    although it was rejected. Cameras the global solve placed absurdly far away are left out first, the adjustment
    uses a robust loss, and points that still reproject badly are dropped."""
    out = ws.sfm / "global-refined"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    try:
        work = pycolmap.Reconstruction(rec)
        manager = pycolmap.ObservationManager(work)
        for image_id in outlier_cameras(work, factor):
            manager.deregister_frame(work.images[image_id].frame_id)
        refined = pycolmap.triangulate_points(work, db, images, out, clear_points=True)
        pycolmap.ObservationManager(refined).filter_all_points3D(4.0, 1.5)  # px, degrees
        options = pycolmap.BundleAdjustmentOptions()
        options.refine_focal_length = True
        options.refine_extra_params = True
        options.ceres.loss_function_type = pycolmap.LossFunctionType.CAUCHY
        # Stop once an iteration improves the cost by less than 1e-6 (relative) instead of always running 100: on the
        # classroom (4 cores, 6 Dec) 19.2 -> 10.0 s at 0.6188 -> 0.619 px, cameras within 0.04% of the extent. The
        # church's refine (1,329 frames, 872k points) took 75 min with the default.
        options.ceres.solver_options.function_tolerance = 1e-6
        pycolmap.bundle_adjustment(refined, options)
        pycolmap.ObservationManager(refined).filter_all_points3D(4.0, 1.5)
        return refined
    except Exception as error:
        ws.log(f"refining the global solve failed ({type(error).__name__}: {error}); keeping it as it is")
        return None


def _map(ws, sc, db, images, names, max_error):
    """Global mapping refined by re-triangulation and bundle adjustment; the incremental mapper as well when the global
    solve is incomplete or inaccurate, for walks up to incremental_max_frames frames. A longer walk gets it only when
    the global mapper found nothing: it slows down sharply with the frame count (many hours for ~8,000 frames on
    4 CPU cores), and the learned features (namma.matching) are the faster rescue for unplaced frames.
    Returns the candidate reconstructions."""
    candidates = {}
    if sc.mapper in ("auto", "global"):
        ws.status(message="Global mapping (rotation averaging + global positioning)")
        out = ws.sfm / "global"
        out.mkdir()
        try:
            best = _best(pycolmap.global_mapping(db, images, out))
            if best is not None:
                candidates["global"] = best
                ws.log(f"global mapper: {_summary(best, len(names), sc.outlier_factor)}")
        except Exception as error:
            ws.log(f"global mapper failed: {error}")
    if "global" in candidates:
        ws.status(message="Refining the global solve (re-triangulation + bundle adjustment)")
        before = _summary(candidates["global"], len(names), sc.outlier_factor)
        refined = _refine(ws, candidates["global"], db, images, sc.outlier_factor)
        after = _summary(refined, len(names), sc.outlier_factor) if refined is not None and refined.num_reg_images() else None
        if after and after["mean_reprojection_error"] <= before["mean_reprojection_error"] \
                and after["registered"] >= 0.99 * before["registered"]:
            candidates["global"] = refined
            ws.log(f"refined global solve: {after}")
        else:
            ws.log(f"kept the global solve as it was; the refinement gave {after}")
    glob = _summary(candidates["global"], len(names), sc.outlier_factor) if candidates else None
    small = len(names) <= sc.incremental_max_frames
    if sc.mapper == "incremental" or (sc.mapper == "auto" and (glob is None or (small and (
            glob["fraction"] < sc.warn_registered or glob["outlier_cameras"] > 0
            or glob["mean_reprojection_error"] > max_error)))):
        ws.status(message="Incremental mapping")
        out = ws.sfm / "incremental"
        out.mkdir()
        best = _best(pycolmap.incremental_mapping(db, images, out))
        if best is not None:
            candidates["incremental"] = best
            ws.log(f"incremental mapper: {_summary(best, len(names), sc.outlier_factor)}")
    return candidates


def _choose(candidates, names, sc):
    """Among models that pose at least 95% as many (non-outlier) frames as the best one, the most accurate."""
    scored = {k: _summary(v, len(names), sc.outlier_factor) for k, v in candidates.items()}
    most = max(s["registered"] for s in scored.values())
    key = min((k for k, s in scored.items() if s["registered"] >= 0.95 * most), key=lambda k: scored[k]["mean_reprojection_error"])
    return key, candidates[key], scored[key]


def _database_key(sc, names, features):
    """What a database's features depend on: an interrupted run's database is continued only when this matches."""
    return {"features": features, "camera_model": sc.camera_model, "max_image_size": sc.max_image_size,
            "max_features": sc.max_features, "frames": hashlib.sha256("\n".join(names).encode()).hexdigest()[:16]}


def _continuable(ws, sc, db, key, names):
    """True when db holds SIFT work of an interrupted run on these frames with these settings, and reads back intact.
    A database from before the key file (29 Nov) was made with that day's defaults, which are checked instead."""
    if key["features"] != "sift" or not db.exists():
        return False
    marker = db.with_suffix(".json")
    if marker.exists():
        if read_json(marker) != key:
            return False
    elif (sc.camera_model, sc.max_image_size, sc.max_features) != ("OPENCV", 3200, 8192):
        return False
    ws.status(stage="sfm", message="Checking the camera database an interrupted run left", progress=None)
    try:
        with closing(sqlite3.connect(db)) as con:  # read-write, so SQLite replays the write-ahead log of a killed run
            if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                ws.log("the camera database an interrupted run left is damaged; starting it again")
                return False
            stored = {row[0] for row in con.execute("SELECT name FROM images")}
    except sqlite3.Error as error:
        ws.log(f"the camera database an interrupted run left cannot be read ({error}); starting it again")
        return False
    return stored <= set(names)


def _solve(ws, sc, images, names, videos, features):
    """Features, matches and mapping with one kind of features. The SIFT database of an interrupted run on the same
    frames and settings is continued; otherwise the database starts empty. Returns (stats, candidates)."""
    for old in ("global", "incremental", "pairs.txt"):
        target = ws.sfm / old
        shutil.rmtree(target, ignore_errors=True) if target.is_dir() else target.unlink(missing_ok=True)
    db = ws.sfm / "database.db"
    key = _database_key(sc, names, features)
    if _continuable(ws, sc, db, key, names):
        ws.log("continuing the camera database of an interrupted run")
    else:  # with its write-ahead log: a new database must not inherit an old one's
        for path in (db, ws.sfm / "database.db-wal", ws.sfm / "database.db-shm"):
            path.unlink(missing_ok=True)
    write_json(db.with_suffix(".json"), key)
    if features == "aliked":
        from namma import matching
        stats, resolution = matching.run(ws, sc, db, images, videos), sc.feature_long_side
    else:
        stats, resolution = _sift(ws, sc, db, images, names, videos), sc.max_image_size
    # Reprojection errors are measured in full-resolution pixels; features found on a smaller image are
    # proportionally less precise there, so the "inaccurate global solve" threshold scales with that.
    max_error = sc.max_global_error * max(1.0, max(cv2.imread(str(images / names[0])).shape[:2]) / resolution)
    started = time.time()
    candidates = _map(ws, sc, db, images, names, max_error)
    stats["seconds_mapping"] = round(time.time() - started, 1)
    return stats, candidates


def run(ws, cfg):
    sc = cfg.sfm
    images = ws.frames / "images"
    names = sorted(p.name for p in images.glob("*.jpg"))
    if len(names) < 10:
        raise RuntimeError(f"Only {len(names)} frames to reconstruct")
    for old in ("sparse", "undistorted"):
        shutil.rmtree(ws.sfm / old, ignore_errors=True)
    videos = {}  # v01 -> its frames; one camera model per video
    for name in names:
        videos.setdefault(name.split("_", 1)[0], []).append(name)
    from namma import matching
    # SIFT gives the most precise poses (classroom test, same frames and trainer: 23.4 dB colour-matched PSNR against
    # 22.7 dB with ALIKED + LightGlue, whose keypoints are found on a smaller image); the learned features are the
    # rescue when SIFT leaves frames unplaced, as on plain walls and long corridors.
    plan = {"sift": ["sift"], "aliked": ["aliked", "sift"], "auto": ["sift", "aliked"]}[sc.features]
    if sc.features == "auto" and sc.aliked_first_frames and len(names) >= sc.aliked_first_frames:
        plan = ["aliked", "sift"]  # a long walk: the learned features first, SIFT only if they leave frames unplaced
        ws.log(f"{len(names)} frames: trying learned (ALIKED) features first")
    attempts, current = {}, None  # current: whose database and models sit at sfm/database.db, sfm/global, ...
    for kind in plan:
        if attempts and max(a[3]["fraction"] for a in attempts.values()) >= sc.warn_registered:
            break
        if kind == "aliked" and not matching.available():
            ws.log("learned features need a CUDA GPU and the lightglue package; skipping them")
            continue
        if current:  # keep the earlier attempt's database and models beside the new one
            if attempts:
                ws.log(f"{'/'.join(attempts)} placed {max(a[3]['fraction'] for a in attempts.values()):.0%} of the "
                       f"frames; trying {kind} as well")
            for name in ("database.db", "global", "incremental"):
                if (ws.sfm / name).exists():
                    stem, dot, ext = name.partition(".")
                    shutil.move(ws.sfm / name, ws.sfm / f"{stem}-{current}{dot}{ext}")
        current = kind
        try:
            stats, candidates = _solve(ws, sc, images, names, videos, kind)
            if candidates:
                attempts[kind] = (stats, *_choose(candidates, names, sc))
        except Exception as error:  # e.g. the GPU runs out of memory: the other kind may still work
            ws.log(f"WARNING {kind} features failed ({type(error).__name__}: {error})")
    if not attempts:
        raise RuntimeError("COLMAP could not reconstruct any cameras")
    # The first kind in the plan wins unless another places clearly more frames (5% of all frames).
    most = max(a[3]["registered"] for a in attempts.values())
    features = next(k for k in plan if k in attempts and attempts[k][3]["registered"] >= most - 0.05 * len(names))
    feature_stats, mapper, rec, summary = attempts[features]
    if features != current:  # the database kept with the stage belongs to the chosen solve
        if (ws.sfm / "database.db").exists():
            shutil.move(ws.sfm / "database.db", ws.sfm / f"database-{current}.db")
        shutil.move(ws.sfm / f"database-{features}.db", ws.sfm / "database.db")
    ws.log(f"chose the {features} {mapper} reconstruction: {summary}")
    if summary["fraction"] < sc.min_registered:
        raise RuntimeError(f"Only {summary['registered']}/{len(names)} frames got a camera pose "
                           f"({summary['fraction']:.0%} < {sc.min_registered:.0%}). The video may move too fast, "
                           f"be blurry, or lack texture. Details: {summary}")
    placed = {image.name for image in rec.images.values() if image.has_pose}
    labels = [v["name"] for v in ws.job.get("videos", [])]
    per_video = []
    for k, (prefix, members) in enumerate(videos.items()):
        count = sum(name in placed for name in members)
        per_video.append({"video": prefix, "name": labels[k] if k < len(labels) else prefix, "frames": len(members),
                          "placed": count, "fraction": round(count / len(members), 3)})
    warnings = []
    if summary["fraction"] < sc.warn_registered:
        warnings.append(f"Only {summary['registered']}/{len(names)} frames ({summary['fraction']:.0%}) got a camera pose; "
                        "parts of the space seen only in the other frames will be missing.")
    if len(per_video) > 1:
        for v in per_video:
            if v["fraction"] < 0.5:
                warnings.append(f"{v['name']} did not join the others ({v['fraction']:.0%} of its frames placed). "
                                "Record it again starting where the previous video ended (docs/CAPTURE_SOP.md).")
    for warning in warnings:
        ws.log("WARNING " + warning)
    level = level_and_center(rec)
    sparse = ws.sfm / "sparse"
    sparse.mkdir()
    rec.write(sparse)

    ws.status(message="Undistorting frames to training resolution")
    undistort = pycolmap.UndistortCameraOptions()
    undistort.max_image_size = sc.train_long_side
    pycolmap.undistort_images(ws.sfm / "undistorted", sparse, images, output_type="COLMAP",
                              undistort_options=undistort, jpeg_quality=95)
    return {"mapper": mapper, **summary, **level, **feature_stats,
            "attempts": {k: {"mapper": a[1], **a[3]} for k, a in attempts.items()},
            "videos": per_video, "warnings": warnings}  # trainer.load_dataset drops outlier cameras
