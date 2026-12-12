"""Prepare a local held-out AR replay. Run from the repo with PYTHONPATH=.
The output contains test pixels. Keep it in ignored output/, never in a site.
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import pycolmap

from namma.ar_map import build_map, camera


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rec = pycolmap.Reconstruction(args.dataset / "sparse")
    queries = sorted((im for im in rec.images.values() if im.has_pose), key=lambda im: im.name)[::8]
    truth = []
    for i, image in enumerate(queries):
        gray = cv2.imread(str(args.dataset / "images" / image.name), cv2.IMREAD_GRAYSCALE)
        r, p, k = camera(rec, image)
        scale = 448 / max(gray.shape)
        h,w = (round(a * scale) for a in gray.shape)
        cv2.resize(gray, (w,h), interpolation=cv2.INTER_AREA).tofile(args.output / f"{i}.gray")
        truth.append(dict(width=w, height=h, position=p.tolist(), rotation=r.tolist(), focal=k[0]*scale))
    (args.output / "truth.json").write_text(json.dumps(truth))
    print("held out", len(queries), "reference views", build_map(args.dataset, args.output / "ar.json",
                                                                exclude={im.name for im in queries}))


if __name__ == "__main__":
    main()
