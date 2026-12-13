"""Local depth experiment with the ordinary training schedule at laptop resolution.

From the project root, with PYTHONPATH=. and the public Room dataset:
    python tests/depth_realism.py cache DATASET CACHE
    python tests/depth_realism.py check DATASET CACHE
    python tests/depth_realism.py control DATASET CACHE BASE
    python tests/depth_realism.py local DATASET CACHE NEW
    python tests/depth_views.py DATASET CACHE BASE NEW RESULTS

Use a fresh output directory per run. These are local test artifacts, never a site.
"""
import argparse
from pathlib import Path
import time

import cv2
import numpy as np
import torch

from namma import priors as p, trainer as t
from namma.config import Config
from namma.workspace import Workspace, write_json
from realism import evaluate, groups, training_points


def cache_maps(dataset, cache, model_name):
    cache.mkdir(parents=True)
    rec = p.pycolmap.Reconstruction(dataset / 'sparse')
    images = sorted((i for i in rec.images.values() if i.has_pose), key=lambda i: i.name)
    ids = set(rec.points3D.keys())
    model = p._DepthAnything(model_name)
    for k, image in enumerate(images):
        camera = rec.cameras[image.camera_id]
        rgb = cv2.cvtColor(cv2.imread(str(dataset / 'images' / image.name)), cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        s = min(1., Config().priors.prior_long_side / max(h, w))
        rgb = cv2.resize(rgb, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
        h, w = rgb.shape[:2]
        uv, z, weights = p._observed_depths(rec, image, ids)
        x, y = (uv * [w / camera.width, h / camera.height]).astype(int).T
        np.savez(cache / f'{k}.npz', d=model.infer(rgb), x=x.clip(0, w-1), y=y.clip(0, h-1),
                 z=z, wt=weights, name=image.name)
        if k % 25 == 0:
            print(k, image.name, flush=True)


def local_depth(depth, x, y, z, weights):
    """Correct slow spatial drift after global alignment. Keep corrections small
    around bad matches. With little nearby evidence the correction tends to zero.
    """
    h, w = depth.shape
    residual = np.log(z / np.maximum(depth[y, x], 1e-5))
    valid = np.abs(residual) < .22
    weight = valid * np.sqrt(np.minimum(4, weights / np.median(weights))) / (1 + (residual / .09) ** 2)
    rows, cols = [max(1, round(n * 32 / max(h, w))) for n in (h, w)]
    grid = np.zeros((rows, cols, 2), np.float32)
    np.add.at(grid, (y * rows // h, x * cols // w), np.stack([weight * residual, weight], 1))
    grid = cv2.GaussianBlur(grid, (7, 7), 1.2, borderType=cv2.BORDER_CONSTANT)
    shift = grid[:, :, 0] / (grid[:, :, 1] + .38)
    return depth * np.exp(cv2.resize(shift, (w, h)))


def samples(path, name=None):
    with np.load(path) as data:
        if name is not None:
            assert str(data['name']) == name, 'Different dataset or camera order'
        return [data[k] for k in ('d', 'x', 'y', 'z', 'wt')]


def check(cache, stride, blocks=False):
    """Hold back a fifth of the points or complete patches of the image."""
    rows = []
    rng = np.random.default_rng(42)
    paths = sorted(cache.glob('*.npz'))
    for path in paths:
        d, x, y, z, w = samples(path)
        if blocks:
            # A missing patch spans roughly 4 x 4 cells of the correction grid.
            h, width = d.shape
            held = (x * 8 // width + 2 * (y * 8 // h)) % 5 == rng.integers(5)
            train, test = np.flatnonzero(~held), np.flatnonzero(held)
        else:
            permutation = rng.permutation(len(z))
            train = permutation[len(z)//5::stride]
            test = permutation[:len(z)//5]
        if not len(test):
            continue
        args = x[train], y[train], z[train], w[train]
        dep, _, fit = p.fit_inverse_depth(d, *args, Config().priors.min_points)
        if not fit['reliable']:
            continue
        pair = []
        for hypothesis in (dep, local_depth(dep, *args)):
            estimate = hypothesis[y[test], x[test]]
            err = np.abs(np.log(np.maximum(1e-5, estimate) / z[test]))
            pair.append([np.median(err), np.mean(err > .05), np.mean(err > .15)])
        rows.append(pair)
    if not rows:
        raise ValueError("No reliable fits")
    print('blocks, stride, reliable, total', blocks, stride, len(rows), len(paths))
    print('median |log error|, fraction > .05, fraction > .15', np.mean(rows, 0))
    print('wins', np.sum(np.array(rows)[:, 1, :] < np.array(rows)[:, 0, :], axis=0))


class CachedFrame(t.Frame):
    """Keep the small images and maps in RAM, avoiding 30,000 disk reads."""
    @property
    def image(self):
        return self.photo

    @property
    def depth(self):
        return self.z / self.depth_scale

    @property
    def normal(self):
        return self.n

    @property
    def has_depth(self):
        return True


def train_model(dataset, cache, out, use_local):
    out.mkdir(parents=True)
    torch.manual_seed(907)
    cfg = Config()
    cfg.train.cap_max = 100000
    ws = Workspace(out)
    ws.dataset = dataset.resolve()
    orig = t.load_dataset(ws, with_priors=False)[0]
    train, near, far, dist = groups(orig)
    rec = p.pycolmap.Reconstruction(dataset / 'sparse')
    scale = p.phone_height_scale(rec, cfg.priors.phone_height_m)
    factor = scale['units_per_metre'] if scale else 1.
    write_json(out / 'stages/priors.json', dict(metrics=dict(metric_scale=bool(scale))))
    xyz, rgb = training_points(ws, orig, train)
    pick = np.random.default_rng(17).permutation(len(xyz))[:18000]
    xyz, rgb = xyz[pick] / factor, rgb[pick]
    frames = []
    for i, original in enumerate(orig):
        d, x, y, z, w = samples(cache / f'{i}.npz', original.name)
        dep, mask, fit = p.fit_inverse_depth(d, x, y, z, w, cfg.priors.min_points)
        if not fit['reliable']:
            raise ValueError(f"{original.name} failed calibration. This comparison requires reliable maps.")
        if use_local:
            dep = local_depth(dep, x, y, z, w)
        f = CachedFrame(**vars(t.scaled_view(original, 336 / original.width)))
        f.c2w = f.c2w.clone()
        f.c2w[:3, 3] /= factor
        size = f.width, f.height
        f.photo = torch.from_numpy(cv2.resize(original.image.numpy(), size, interpolation=cv2.INTER_AREA))
        depth = cv2.resize(np.where(mask, dep, 0) / factor, size, interpolation=cv2.INTER_NEAREST_EXACT)
        k = f.K.numpy()
        normals = p.normals_from_depth(depth, k[0, 0], k[1, 1], k[0, 2], k[1, 2])
        f.z = torch.from_numpy(depth.astype(np.float16))
        f.n = torch.from_numpy(normals.astype(np.float16))
        frames.append(f)
    tr = t.Trainer(ws, cfg, dataset=(frames, xyz, rgb), partitions=(train, near + far))
    print(tr.start_points, tr.norm, flush=True)
    start = time.perf_counter()
    for step in range(tr.steps):
        terms = tr.train_step()
        if step in (0, 99, 3001) or (step + 1) % 1000 == 0:
            print(step + 1, round(time.perf_counter() - start, 2), terms, flush=True)
    tr._pool.shutdown()
    seconds = time.perf_counter() - start
    tr.export_final()
    rows = evaluate(tr, out, near, far, dist / (factor * tr.norm))
    write_json(out / 'scores.json', dict(seed=907, steps=tr.steps, train=train, rows=rows, seconds=seconds,
                                         splats=tr.exported_gaussians, scale=factor))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['cache', 'check', 'control', 'local'])
    parser.add_argument('dataset', type=Path)
    parser.add_argument('cache', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    parser.add_argument('--model', default=p.DEPTH_ANYTHING)
    args = parser.parse_args()
    if args.action == 'cache':
        cache_maps(args.dataset, args.cache, args.model)
    elif args.action == 'check':
        for stride in [1, 8]:
            check(args.cache, stride)
        check(args.cache, 1, blocks=True)
    elif args.output is None:
        parser.error('Supply a new output folder for this run')
    else:
        train_model(args.dataset, args.cache, args.output, args.action == 'local')
