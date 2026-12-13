"""Render paired evidence sheets. Keep public test photos local and out of the product."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np


def sheet(path, images, labels):
    # Preserve source aspect. Show the entire frame and a native-resolution centre crop.
    h, w = images[0].shape[:2]
    width = min(w, 552)
    height = round(width * h / w)
    crop_h = min(h, 240)
    y, x = (h - crop_h) // 2, (w - width) // 2
    cards = []
    for image, label in zip(images, labels):
        assert image.shape == images[0].shape
        head = np.full((42, width, 3), 28, np.uint8)
        cv2.putText(head, label, (12, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (245, 245, 245), 1, cv2.LINE_AA)
        whole = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
        cards.append(np.vstack([head, whole, head[:5], image[y:y+crop_h, x:x+width]]))
    assert cv2.imwrite(str(path), np.hstack(cards))


def compare(dataset, left, right, out):
    a, b = [json.loads((p / 'scores.json').read_text()) for p in [left, right]]
    assert a["train"] == b["train"] and a["steps"] == b["steps"] and a["seed"] == b["seed"]
    out.mkdir(parents=True, exist_ok=True)
    for group in ["interleaved", "outside"]:
        pairs = [(r, s) for r, s in zip(a["rows"], b["rows"]) if r["group"] == group]
        assert all(r['frame'] == s['frame'] and r['distance'] == s['distance'] for r, s in pairs)
        print(group, len(pairs))
        for key in ['psnr', 'ssim', 'holes']:
            x, y = np.array([(r[key], s[key]) for r, s in pairs]).T
            print(key, x.mean(), y.mean(), "wins", np.sum(y < x if key == "holes" else y > x))
        for name, (r, s) in [('median', pairs[len(pairs)//2]), ('farthest', pairs[-1])]:
            file = str(r["index"]) + ".png"
            print(name, r['frame'], r['distance'], r['psnr'], s['psnr'])
            sheet(out / f"{group}-{name}.png",
                  [cv2.imread(str(left / file)), cv2.imread(str(right / file)),
                   cv2.imread(str(dataset / 'images' / r["frame"]))],
                  [f"Before    {r['psnr']:.2f} dB", f"After    {s['psnr']:.2f} dB",
                   "Held-out photo    " + r["frame"]])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for key in ['dataset', 'left', 'right', 'out']:
        ap.add_argument(key, type=Path)
    compare(**vars(ap.parse_args()))
