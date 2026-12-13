"""Inspect real walking views once during the site build. Never change the scene."""
import json
import math
from pathlib import Path

import cv2
import numpy as np
import torch

from namma.trainer import Frame, render
from namma.workspace import write_json


def camera(pose, width=480, height=270):
    # The viewer uses a vertical 68 degree FOV. Convert level forward and up
    # to OpenCV's camera axes (right, down, forward) in the original PLY frame.
    f = height / (2 * math.tan(math.radians(34)))
    K = torch.tensor([[f, 0., width / 2], [0., f, height / 2], [0., 0., 1.]])
    down = -np.array(pose['up'])
    z = np.array(pose['forward'])
    pose_matrix = torch.eye(4)
    pose_matrix[:3] = torch.tensor(np.column_stack([np.cross(down, z), down, z, pose['position']]))
    return Frame("opening", K, pose_matrix, width, height)


def measure(pixels, opacity, metres_per_unit):
    """Reward detail spread across the screen. A few high-contrast streaks,
    the edge of a missing wall or a detailed surface at arm's length shouldn't win.
    """
    gray = cv2.cvtColor(np.clip(pixels[:, :, :3], 0, 1), cv2.COLOR_RGB2GRAY)
    depth = pixels[:, :, 3] * metres_per_unit
    valid = (opacity >= .85) & np.isfinite(depth)
    distant = valid & (depth >= 1.2)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, scale=.125)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, scale=.125)
    detail = np.minimum(cv2.magnitude(gx, gy), .12) * cv2.erode(distant.astype(np.uint8), np.ones((3, 3), np.uint8))
    tiles = cv2.resize(detail, (8, 6), interpolation=cv2.INTER_AREA)
    texture = float(np.sqrt(tiles).mean() ** 2 * 100)
    coverage = float(valid.mean())
    h, w = depth.shape
    clear = float((valid & (depth > 2.5))[h//4:3*h//4, w//4:3*w//4].mean())
    score = texture * coverage ** 3 * (.25 + .75 * clear)
    return dict(score=score, coverage=coverage, clear=clear, detail=texture)


@torch.no_grad()
def select(model, setup, poses):
    splats = {k: v.cuda() for k, v in model['splats'].items()}

    def draw(pose, width, height):
        rgbd, alpha, _ = render(splats, camera(pose, width, height), model['sh_degree'], 'cuda')
        return rgbd[0].cpu().numpy(), alpha[0, :, :, 0].cpu().numpy()

    def rating(pose):
        return measure(*draw(pose, 480, 270), setup["metresPerUnit"])

    stats = [rating(p) for p in poses]

    def rank(i):
        return stats[i]['score'] / (1 + .025 * poses[i]['distance'])

    best = max(range(len(poses)), key=rank)
    if not math.isfinite(rank(best)) or rank(best) <= 1.2 * rank(0):
        best = 0
    if best:
        p = poses[best]
        end = np.array(p['entrance']) + np.array(p['forward']) / setup["metresPerUnit"]
        setup = dict(setup, entrance=p['entrance'], forward=p['forward'],
                     measurement=dict(metres=1, endpoints=[p['entrance'], end.tolist()]))
    return setup, dict(selected=best, tested=len(poses), moved=poses[best]['distance'],
                       before=stats[0], after=stats[best]), draw


def write_preview(work, pose, pixels):
    """The first frame and the camera used to draw it. No source photographs."""
    view = camera(pose, 1280, 720)
    metadata = dict(position=pose["position"], up=pose["up"], rotation=view.c2w[:3, :3].tolist(),
                    height=view.height, fy=float(view.K[1, 1]))
    bgr = (pixels[:, :, :3].clip(0, 1) * 255).round().astype(np.uint8)[:, :, ::-1]
    if not cv2.imwrite(str(work / "opening.jpg"), bgr, [cv2.IMWRITE_JPEG_QUALITY, 90]):
        raise OSError("Could not write entry image")
    write_json(work / "opening.json", metadata)


def run(model_path, setup_path, candidates):
    model = torch.load(model_path, map_location="cpu", weights_only=True)
    poses = json.loads(Path(candidates).read_text())
    setup = json.loads(Path(setup_path).read_text())
    updated, summary, draw = select(model, setup, poses)
    pose = poses[summary["selected"]]
    write_preview(Path(setup_path).parent, pose, draw(pose, 1280, 720)[0])
    if summary["selected"]:
        write_json(setup_path, updated)
    return summary
