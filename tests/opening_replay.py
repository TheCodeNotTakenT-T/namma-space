"""Replay a packaged scene. Decode preview.spz with the existing splat-transform CLI."""
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import torch

from namma.opening import select, write_preview
from namma.workspace import write_json


def read_ply(path):
    # The float PLY written by the viewer's CLI, in raw reconstruction coordinates.
    with path.open("rb") as f:
        columns = []
        for raw in f:
            line = raw.decode("ascii").split()
            if line[0] == "end_header":
                break
            if line[0] == "property":
                assert line[1] == "float"
                columns.append(line[2])
            if line[:2] == ["element", "vertex"]:
                size = int(line[2])
        data = np.memmap(path, mode="r", offset=f.tell(), dtype="<f4", shape=(size, len(columns)))

    def get(*names):
        return torch.from_numpy(data[:, [columns.index(n) for n in names]].copy())

    def numbered(key, n):
        return get(*(f"{key}_{i}" for i in range(n)))

    return dict(sh_degree=3, splats=dict(means=get("x", "y", "z"), scales=numbered("scale", 3),
                                        opacities=get("opacity")[:, 0], quats=numbered("rot", 4),
                                        sh0=numbered("f_dc", 3)[:, None],
                                        shN=numbered("f_rest", 45).reshape(size, 3, 15).transpose(1, 2)))


def replay(d):
    poses = json.loads((d / "views.json").read_text())
    setup = json.loads((d / "setup.json").read_text())
    result, scores, draw = select(read_ply(d / "decoded.ply"), setup, poses)
    print(d, scores, flush=True)
    write_json(d / "after.json", result)
    images = []
    for key, index in [('before', 0), ('after', scores['selected'])]:
        pixels, alpha = draw(poses[index], 1280, 720)
        if key == 'after':
            write_preview(d, poses[index], pixels)
        image = (pixels[:, :, :3].clip(0, 1) * 255).round().astype(np.uint8)[:, :, ::-1]
        cv2.imwrite(str(d / (key + ".png")), image)
        # Independent of the ranker: count full-size pixels below half opacity.
        scores[key]["holes720"] = float((alpha < .5).mean())
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        scores[key]["edges720"] = float((cv2.Canny(gray, 50, 100) > 0).mean())
        images.append(cv2.resize(image, (800, 450), interpolation=cv2.INTER_AREA))
    write_json(d / "ratings.json", scores)
    cv2.imwrite(str(d / "opening.png"), np.hstack(images))


if __name__ == "__main__":
    for directory in sys.argv[1:]:
        replay(Path(directory))
