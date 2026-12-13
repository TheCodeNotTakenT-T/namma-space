"""Compare two finished models against photos and triangulation at unseen cameras.
Only for tests/depth_realism.py. Store all images in local test output.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import torch

from namma import trainer as t
from namma.workspace import write_json
from realism import groups
from realism_export import cuda, load


def foreground(model, frame, samples, units):
    """How opaque is the air in front of a measured surface?

    In one render, each colour channel paints splats up to its distance
    threshold white and the rest black. The composited colour then equals
    opacity in front of that threshold. Interpolate 32 log-spaced thresholds.
    A feature near an occlusion edge can have foreground at this resolution.
    Only compare identical cameras, observations and image dimensions.
    """
    h, w = samples["d"].shape
    x = ((samples["x"] + .5) * frame.width / w).astype(int)
    y = ((samples["y"] + .5) * frame.height / h).astype(int)
    depth = samples["z"] / units
    ok = (depth > 0) & np.isfinite(depth)
    if not ok.any():
        raise ValueError(f"No reference points in {frame.name}")
    x, y, depth = x[ok], y[ok], depth[ok]
    cutoff = .8 * depth
    lo, hi = np.percentile(cutoff, [1, 99])
    inside = (cutoff >= lo) & (cutoff <= hi)
    x, y, cutoff = x[inside], y[inside], cutoff[inside]
    bins = np.geomspace(lo, max(lo * 1.001, hi), 32)
    view = torch.linalg.inv(frame.c2w.cuda())
    z = model['means'] @ view[2, :3] + view[2, 3]
    colors = (z[:, None] < torch.as_tensor(bins, device=z.device, dtype=z.dtype)).float()
    pixels, _, _ = t.backend().rasterization(
        means=model['means'], quats=model['quats'], scales=model['scales'].exp(),
        opacities=model['opacities'].sigmoid(), colors=colors, viewmats=view[None],
        Ks=frame.K.cuda()[None], width=frame.width, height=frame.height,
        render_mode='RGB', packed=False, rasterize_mode='classic')
    values = pixels[0].cpu().numpy()
    k = np.searchsorted(bins, cutoff).clip(1, len(bins) - 1)
    fraction = (cutoff - bins[k-1]) / (bins[k] - bins[k-1])
    opacity = values[y, x, k-1] * (1 - fraction) + values[y, x, k] * fraction
    return dict(front=float(opacity.mean()), obscured=float((opacity > .25).mean()))


def bgr(rgb):
    return (rgb[0].clamp(0, 1).cpu().numpy()[:, :, ::-1] * 255).round().astype(np.uint8)


def labeled(img, text):
    head = np.full((30, img.shape[1], 3), 26, np.uint8)
    cv2.putText(head, text, (9, 21), cv2.FONT_HERSHEY_SIMPLEX, .49, (245, 245, 245), 1, cv2.LINE_AA)
    return np.vstack([head, img])


def save(path, rows):
    if not cv2.imwrite(str(path), np.vstack(rows)):
        raise OSError(path)


@torch.no_grad()
def compare(dataset, cache, control, experiment, out, title='Local fit'):
    out.mkdir(parents=True, exist_ok=True)
    frames = t.load_dataset(SimpleNamespace(dataset=dataset, priors=out), with_priors=False)[0]
    train, near, far, dist = groups(frames)
    a, b = [json.loads((p / 'scores.json').read_text()) for p in [control, experiment]]
    assert a['train'] == b['train'] == train and a['seed'] == b['seed']
    assert a['steps'] == b['steps'] == 30000 and a['scale'] == b['scale']
    models = [cuda(load(folder)) for folder in [control, experiment]]
    lpips = t._lpips_model('cuda')
    centers = torch.stack([f.c2w[:3, 3] for f in frames]) / a['scale']
    unit = (centers - centers.median(0).values).norm(dim=1).median()
    report = {}
    for group, ids in [('interleaved', near), ('outside', far)]:
        scores, sheet, side, offsets = [], [], [], []
        order = sorted(ids, key=dist.__getitem__)
        for i in order:
            original = frames[i]
            f = t.scaled_view(original, 336 / original.width)
            f.c2w = f.c2w.clone()
            f.c2w[:3, 3] /= a['scale']
            photo = cv2.resize(original.image.numpy(), (f.width, f.height), interpolation=cv2.INTER_AREA)
            gt = torch.from_numpy(photo).cuda().float()[None] / 255
            row = dict(index=i, frame=f.name)
            cards = []
            with np.load(cache / f'{i}.npz') as samples:
                assert str(samples['name']) == f.name
                for label, model in zip(['Control', title], models):
                    image, alpha, _ = t.render(model, f, 3, 'cuda', 'RGB')
                    rgb = image.clamp(0, 1)
                    stats = foreground(model, f, samples, a['scale'])
                    stats.update(psnr=t.psnr_value(rgb, gt), ssim=t.ssim_value(rgb, gt),
                                 holes=float((alpha < .5).float().mean()))
                    if lpips is not None:
                        stats['lpips'] = float(lpips(rgb.permute(0, 3, 1, 2) * 2 - 1, gt.permute(0, 3, 1, 2) * 2 - 1))
                    row[label] = stats
                    cards.append(labeled(bgr(rgb), f"{label}   {stats['psnr']:.2f} dB"))
            scores.append(row)
            if i in [order[0], order[len(order)//2], order[-1]]:
                sheet.append(np.hstack([*cards, labeled(bgr(gt), 'Photo   ' + f.name)]))
            if i == order[len(order)//2]:
                for step in [-.35, .35]:
                    pose = f.c2w.clone()
                    pose[:3, 3] += step * unit * pose[:3, 0]
                    offsets.append(dict(step=step, nearest=float((pose[:3, 3] - centers).norm(dim=1).min() / unit)))
                    images = [t.render(m, f, 3, 'cuda', 'RGB', c2w=pose.cuda())[0] for m in models]
                    side.append(np.hstack([labeled(bgr(im), key) for im, key in zip(images, ['Control', title])]))
        save(out / (group + '.png'), sheet)
        save(out / (group + '-sideways.png'), side)
        summary = {}
        for key in scores[0]['Control']:
            x, y = np.array([(s['Control'][key], s[title][key]) for s in scores]).T
            wins = int(np.sum(y > x if key in ('psnr', 'ssim') else y < x))
            summary[key] = [float(x.mean()), float(y.mean()), wins]
        report[group] = dict(average=summary, scores=scores, offsets=offsets)
        print(group, len(ids), summary, flush=True)
    write_json(out / 'rendered.json', report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ['dataset', 'cache', 'control', 'experiment', 'out']:
        parser.add_argument(name, type=Path)
    compare(**vars(parser.parse_args()))
