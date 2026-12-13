"""Inspect post-training filters on the original entrance and two fixed off-axis views.
Run after opening_replay.py with the same local directories. No changes to any model.
"""
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import torch

from namma.opening import camera
from namma.trainer import render
from namma.workspace import write_json
from opening_replay import read_ply


def viewpoints(start):
    yield start
    turn = start.clone()
    turn[:3, 2], turn[:3, 0] = -start[:3, 0], start[:3, 2]
    yield turn
    step = turn.clone()
    step[:3, 3] += 2 * turn[:3, 2]  # model units, no claim that this is a walkable position
    yield step


def filters(model, pose):
    dist = (model["means"] - pose[:3, 3].cuda()).norm(dim=1)
    sizes = model["scales"].exp().sort(1).values
    logits = model["opacities"]
    opacity = logits.sigmoid()
    thick = sizes[:, 0] > .02

    def remove_unless(keep):
        return dict(opacities=torch.where(keep, logits, -80.))

    yield 'fog', [remove_unless(dist > .7), remove_unless((dist > 1.2) | (opacity > .6)),
                  remove_unless((sizes[:, 1] < dist * .06) | (opacity > .55))]
    yield 'prune', [remove_unless(opacity > .15), remove_unless(opacity > .45),
                    remove_unless((opacity > .15) | (sizes[:, 1] < .01))]
    yield 'large', [remove_unless(sizes[:, 1] < .10), remove_unless(sizes[:, 0] < .02),
                    remove_unless(sizes[:, 1] < dist * .02)]
    yield 'soft', [dict(scales=model["scales"] - thick[:, None] * .25),
                   dict(opacities=logits - thick * 1.7), dict(scales=model["scales"] - .16)]


@torch.no_grad()
def inspect(folder):
    pose = json.loads((folder / "views.json").read_text())[0]
    model = {k: v.cuda() for k, v in read_ply(folder / "decoded.ply")["splats"].items()}
    view = camera(pose, 640, 360)
    sheets, holes = {}, {}

    def draw(changes):
        pixels, alpha, _ = render(dict(model, **changes), view, 3, "cuda", "RGB")
        bgr = (pixels[0].clamp(0, 1) * 255).byte().cpu().numpy()[:, :, ::-1]
        return cv2.resize(bgr, (416, 234)), float((alpha < .5).float().mean())

    for matrix in viewpoints(view.c2w):
        view.c2w = matrix
        control = draw({})
        for name, variants in filters(model, view.c2w):
            images, gaps = zip(control, *(draw(changes) for changes in variants))
            sheets.setdefault(name, []).append(np.hstack(images))
            holes.setdefault(name, []).append(gaps)
    for name, rows in sheets.items():
        if not cv2.imwrite(str(folder / (name + ".png")), np.vstack(rows)):
            raise OSError(folder)
    write_json(folder / "haze.json", holes)
    print(folder, holes['large'][1], flush=True)


if __name__ == "__main__":
    for directory in sys.argv[1:]:
        inspect(Path(directory))
