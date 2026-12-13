"""Measure export loss separately, and inspect side steps where no photograph exists."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import torch

from namma import trainer as t
from namma.export import write_ply
from namma.workspace import write_json
from opening_replay import read_ply


def load(folder):
    return torch.load(folder / 'train/final.pt', map_location='cpu', weights_only=True)


def prepare(folder):
    write_ply(load(folder)['splats'], folder / 'original.ply')


def cuda(model):
    return {k: v.cuda() for k, v in model['splats'].items()}


def render(model, frame):
    rgb, alpha, _ = t.render(model, frame, 3, 'cuda', 'RGB')
    return rgb.clamp(0, 1), float((alpha < .5).float().mean())


@torch.no_grad()
def inspect(dataset, left, right, out):
    frames = t.load_dataset(SimpleNamespace(dataset=dataset, priors=out), with_priors=False)[0]
    centers = torch.stack([f.c2w[:3, 3] for f in frames])
    unit = (centers - centers.median(0).values).norm(dim=1).median()
    a, b = [json.loads((p / "scores.json").read_text()) for p in [left, right]]
    assert a['train'] == b['train'] and a['steps'] == b['steps']
    first, second, decoded = cuda(load(left)), cuda(load(right)), cuda(read_ply(right / 'decoded.ply'))
    lpips = t._lpips_model('cuda')
    reports = {}
    out.mkdir(exist_ok=True)
    for group in ['interleaved', 'outside']:
        test = [r['index'] for r in a['rows'] if r['group'] == group]
        stats = []
        for i in test:
            f = frames[i]
            gt = f.image.cuda().float()[None] / 255
            before, _ = render(first, f)
            after, _ = render(second, f)
            web, _ = render(decoded, f)
            row = dict(before=t.psnr_value(before, gt), after=t.psnr_value(after, gt),
                       decoded=t.psnr_value(web, gt), fidelity=t.psnr_value(web, after))
            if lpips is not None:
                for key, img in [('before', before), ('after', after), ('web', web)]:
                    row['lpips_' + key] = float(lpips(img.permute(0, 3, 1, 2)*2-1, gt.permute(0, 3, 1, 2)*2-1))
            stats.append(row)
        summary = {k: float(np.mean([r[k] for r in stats])) for k in stats[0]}
        print(group, summary, flush=True)
        reports[group] = dict(average=summary, frames=test, scores=stats, offsets=[])
        # At the median-distance viewpoint take equal steps left and right.
        # Do not pick a prettier direction. There is no reference at these cameras.
        f = frames[test[len(test)//2]]
        panels = []
        for side in [-1, 1]:
            pose = f.c2w.clone()
            pose[:3, 3] += pose[:3, 0] * side * .35 * unit
            nearest = float((pose[:3, 3] - centers).norm(dim=1).min() / unit)
            off = replace(f, c2w=pose)
            images, coverage = [], []
            for model in [first, second]:
                pixels, holes = render(model, off)
                img = (pixels[0] * 255).round().byte().cpu().numpy()
                images.append(cv2.resize(img[:, :, ::-1], (720, round(720*f.height/f.width)), interpolation=cv2.INTER_AREA))
                coverage.append(1 - holes)
            reports[group]['offsets'].append(dict(source=f.name, side=side, nearest=nearest, coverage=coverage))
            panels.append(np.hstack(images))
        cv2.imwrite(str(out / f'{group}-sideways.png'), np.vstack(panels))
    write_json(out / 'export.json', reports)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", type=Path)
    ap.add_argument("--inspect", type=Path, nargs=4, metavar=('DATASET', 'LEFT', 'RIGHT', 'OUT'))
    args = ap.parse_args()
    if args.prepare:
        prepare(args.prepare)
    if args.inspect:
        inspect(*args.inspect)
