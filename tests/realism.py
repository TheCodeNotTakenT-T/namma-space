"""Local, fixed-pose reconstruction experiment. Run from the repo root with PYTHONPATH=."""
import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np
import torch

from namma import trainer as t
from namma.config import Config
from namma.workspace import Workspace, write_json


def groups(frames):
    # A contiguous cap of the camera hull, including revisits. Choose the direction
    # before seeing any pixels. Fix PCA's arbitrary sign by the largest component.
    xyz = np.stack([f.c2w[:3, 3].numpy() for f in frames])
    axis = np.linalg.svd(xyz - xyz.mean(0), full_matrices=False)[2][0]
    axis *= np.sign(axis[np.abs(axis).argmax()])
    far = np.argsort(xyz @ axis, kind="stable")[-((len(xyz) + 7) // 8):].tolist()
    rest = [i for i in range(len(xyz)) if i not in set(far)]
    near = rest[::8]
    train = [i for i in rest if i not in set(near)]
    dist = np.linalg.norm(xyz[:, None] - xyz[train], axis=-1).min(1)
    return train, near, far, dist


def training_points(ws, frames, train):
    # Fixed COLMAP poses/geometry as in a novel-view benchmark, but no test
    # photo colours, and no points supported solely by the held-out section.
    rec = t.pycolmap.Reconstruction(ws.dataset / "sparse")
    ids = {img.name: img.image_id for img in rec.images.values()}
    index = {ids[frames[i].name]: i for i in train}
    tracks = {i: [] for i in train}
    centers = np.stack([f.c2w[:3, 3].numpy() for f in frames])
    center = np.median(centers, axis=0)
    d = np.linalg.norm(centers - center, axis=1)
    reach = 4 * d.max() + 20 * np.median(d)
    xyz = []
    for point in rec.points3D.values():
        views = [index[e.image_id] for e in point.track.elements if e.image_id in index]
        if len(views) >= 2 and np.linalg.norm(point.xyz - center) <= reach:
            for i in views:
                tracks[i].append(len(xyz))
            xyz.append(point.xyz)
    xyz = np.asarray(xyz, np.float32)
    sums = np.zeros_like(xyz)
    counts = np.zeros((len(xyz), 1), np.float32)
    for i, indices in tracks.items():
        if not indices:
            continue
        f = frames[i]
        p = (xyz[indices] - f.c2w[:3, 3].numpy()) @ f.c2w[:3, :3].numpy() @ f.K.numpy().T
        x, y = (p[:, :2] / p[:, 2:]).astype(int).T
        sums[indices] += f.image.numpy()[y.clip(0, f.height - 1), x.clip(0, f.width - 1)]
        counts[indices] += 1
    return xyz, sums / (255 * counts)


@torch.no_grad()
def evaluate(trainer, out, near, far, dist):
    rows = []
    for group, views in [('interleaved', near), ('outside', far)]:
        ordered = sorted(views, key=dist.__getitem__)
        samples = {ordered[0], ordered[len(ordered) // 2], ordered[-1]}
        for i in ordered:
            f = trainer.frames[i]
            pixels, alpha, _ = trainer.draw(f, trainer.tc.sh_degree, mode="RGB")
            gt = f.image.to(trainer.device).float()[None] / 255
            rgb = pixels.clamp(0, 1)
            rows.append(dict(group=group, index=i, frame=f.name, distance=float(dist[i]),
                             psnr=t.psnr_value(rgb, gt), ssim=t.ssim_value(rgb, gt),
                             holes=float((alpha < 0.5).float().mean())))
            if i in samples:
                img = (rgb[0] * 255).round().byte().cpu().numpy()
                if not cv2.imwrite(str(out / f"{i}.png"), img[..., ::-1]):
                    raise OSError("Failed to save test frame")
        part = rows[-len(views):]
        print(group, len(part), {k: round(float(np.mean([r[k] for r in part])), 5)
                                 for k in ('psnr', 'ssim', 'distance', 'holes')}, flush=True)
    return rows


def trial(ws, cfg):
    frames = t.load_dataset(ws)[0]
    if len(frames) < 24:
        raise ValueError("Too few solved cameras for a spatial comparison")
    train, near, far, distance = groups(frames)
    xyz, rgb = training_points(ws, frames, train)
    print('starting', len(xyz), 'from', len(train), 'views', cfg.train.value("init_scale"), flush=True)
    tr = t.Trainer(ws, cfg, dataset=(frames, xyz, rgb), partitions=(train, near + far))
    return tr, near, far, distance / tr.norm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dataset', type=Path)
    ap.add_argument('output', type=Path)
    ap.add_argument('--steps', type=int, default=1200)
    ap.add_argument('--settings', type=json.loads, default={})
    ap.add_argument('--scale', type=float)
    ap.add_argument('--seed', type=int, default=42)
    args = ap.parse_args()
    if args.scale is not None:
        args.settings["init_scale"] = args.scale
    out = args.output
    out.mkdir(parents=True)
    torch.manual_seed(args.seed)
    cfg = Config.from_dict({'train': dict(args.settings, steps=args.steps, steps_per_frame=0)})
    ws = Workspace(out)
    ws.dataset = args.dataset.resolve()
    tr, near, far, distance = trial(ws, cfg)
    print('world scale', tr.norm, 'lr scale', tr.lr_scale, flush=True)
    start = time.perf_counter()
    for step in range(args.steps):
        terms = tr.train_step()
        if step in (0, 49) or (step + 1) % 300 == 0:
            print(step + 1, round(time.perf_counter() - start, 1), terms, flush=True)
    tr._pool.shutdown()
    seconds = time.perf_counter() - start
    tr.export_final()
    rows = evaluate(tr, out, near, far, distance)
    write_json(out / "scores.json", dict(steps=args.steps, settings=args.settings, seed=args.seed, train=tr.train_ids,
                                       seconds=seconds, splats=tr.exported_gaussians, rows=rows))


if __name__ == '__main__':
    main()
