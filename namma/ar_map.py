"""Visual anchors for the browser. Store contrast comparisons and 3D points only.

The same comparisons are made on the visitor's phone. Filenames, pixels and
the source video stay out of the website. All coordinates are raw SfM units.
"""
import json
from pathlib import Path

import cv2
import numpy as np
import pycolmap

from namma.sfm import cam_from_world


def camera(rec, image):
    cam = rec.cameras[image.camera_id]
    fx, fy, cx, cy = cam.params[:4] if cam.model_name == "PINHOLE" else (cam.params[0],) * 2 + tuple(cam.params[1:3])
    pose = cam_from_world(image)
    rot = np.asarray(pose.rotation.matrix())
    return rot, -rot.T @ pose.translation, np.array([fx, fy, cx, cy])


def landmarks(rec, image, folder, pairs):
    gray = cv2.imread(str(folder / image.name), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        return None
    rotation, center, lens = camera(rec, image)
    scale = 448 / max(gray.shape)
    w, h = (round(a * scale) for a in gray.shape[::-1])
    if min(w, h) < 64:
        return None
    gray = cv2.resize(gray, (w, h), interpolation=cv2.INTER_AREA)
    fx, fy, cx, cy = lens * scale
    # Interpolate depth only within three pixels of a triangulated track.
    # Descriptors are centred on repeatable corners, not SIFT scale extrema.
    sparse = np.zeros((h,w), np.float32)
    for pt in image.points2D:
        if not pt.has_point3D():
            continue
        x,y = (pt.xy * scale).astype(int)
        if 0 <= x < w and 0 <= y < h:
            sparse[y,x] = rotation[2] @ (rec.points3D[pt.point3D_id].xyz - center)
    valid = sparse > 0
    if valid.sum() < 16:
        return None
    distance, labels = cv2.distanceTransformWithLabels((~valid).astype(np.uint8), cv2.DIST_L2, 5,
                                                       labelType=cv2.DIST_LABEL_PIXEL)
    depths = np.zeros(labels.max()+1)
    depths[labels[valid]] = sparse[valid]
    offsets = np.rint(pairs * (fx / 400)).astype(int)
    border = max(4, int(np.abs(offsets).max()) + 2)
    mask = (distance <= 3).astype(np.uint8)
    mask[:border] = mask[-border:] = 0
    mask[:, :border] = mask[:, -border:] = 0
    corners = cv2.goodFeaturesToTrack(gray, 240, .004, 6, mask=mask, blockSize=3)
    if corners is None or len(corners) < 16:
        return None
    x,y = corners[:,0].astype(int).T
    z = depths[labels[y,x]]
    points = np.column_stack(((x+.5-cx)*z/fx, (y+.5-cy)*z/fy, z)) @ rotation + center
    blur = cv2.blur(gray, (5,5))
    a,b,c,d = offsets.T
    bits = blur[y[:,None]+b, x[:,None]+a] < blur[y[:,None]+d, x[:,None]+c]
    codes = np.packbits(bits, axis=1, bitorder="little").view("<u4")
    return dict(position=center.tolist(), rotation=rotation.tolist(),
                points=points.round(6).ravel().tolist(), codes=codes.ravel().tolist())


def build_map(dataset, output, *, exclude=(), limit=128):
    dataset = Path(dataset)
    rec = pycolmap.Reconstruction(dataset / "sparse")
    images = sorted((im for im in rec.images.values() if im.has_pose and im.name not in exclude), key=lambda im: im.name)
    # The patch spans roughly six degrees, with more tests near its centre.
    pairs = np.random.default_rng(736).normal(0, 8, size=(192,4)).round().clip(-19,19).astype(int)
    views = []
    for index in np.linspace(0, len(images)-1, min(len(images), limit)).round().astype(int):
        view = landmarks(rec, images[index], dataset / "images", pairs)
        if view:
            views.append(view)
    if not views:
        raise ValueError("Too few triangulated corners")
    Path(output).write_text(json.dumps(dict(version=1, pairs=pairs.tolist(), views=views),
                                      separators=(",", ":"), allow_nan=False))
    return len(views)
