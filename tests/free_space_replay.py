"""Test whether multi-view free space identifies fog in a finished model.
Use the control from depth_realism.py. No changes to the original checkpoint.
"""
import argparse
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import numpy as np
import torch

from depth_realism import samples
from depth_views import compare
from realism_export import load
from namma import trainer as t, priors as p


@torch.no_grad()
def replay(dataset, cache, control, output):
    data = json.loads((control / 'scores.json').read_text())
    frames = t.load_dataset(SimpleNamespace(dataset=dataset, priors=cache), with_priors=False)[0]
    model = load(control)
    splats = model['splats']
    means = splats['means'].cuda() * data['scale']
    support = torch.zeros(len(means), device='cuda')
    against = torch.zeros_like(support)
    for i in data['train']:
        f = frames[i]
        args = samples(cache / f'{i}.npz', f.name)
        depth, mask, fit = p.fit_inverse_depth(*args, min_points=30)
        if not fit['reliable']:
            continue
        depth = torch.from_numpy(np.where(mask, depth, 0)).cuda()
        h, w = depth.shape
        pose = f.c2w.cuda()
        cam = (means - pose[:3, 3]) @ pose[:3, :3]
        px = cam @ f.K.cuda().T
        u, v = (px[:, :2] / px[:, 2:].clamp(min=1e-6)).T
        x, y = (u * w / f.width).long(), (v * h / f.height).long()
        visible = (cam[:, 2] > .01) & (x > 0) & (x < w-1) & (y > 0) & (y < h-1)
        ref = depth[y.clip(0, h-1), x.clip(0, w-1)]
        valid = visible & (ref > 0)
        ratio = cam[:, 2] / ref.clamp(min=1e-5)
        support += valid & (ratio > .90) & (ratio < 1.10)
        against += valid & (ratio < .8)

    for name, rule in [('strict', support == 0), ('votes', against > 4 * support), ('majority', against > support)]:
        discard = (against >= 4) & rule
        out = output / name
        (out / 'train').mkdir(parents=True)
        print(name, int(discard.sum()), len(discard), flush=True)
        params = dict(splats, opacities=splats['opacities'] - discard.cpu() * 2.)
        torch.save(dict(model, splats=params), out / 'train/final.pt')
        shutil.copyfile(control / 'scores.json', out / 'scores.json')
        compare(dataset, cache, control, out, out / 'test', title='Filtered')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ['dataset', 'cache', 'control', 'output']:
        parser.add_argument(name, type=Path)
    replay(**vars(parser.parse_args()))
