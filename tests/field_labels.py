"""Replay automatic pins on public benchmark scenes. Retain all data under ignored output/.

PYTHONPATH=. python tests/field_labels.py cache output/field kitchen bonsai
Then use 'audit' to see original candidates without any decisions, 'score' for verification.
"""
import argparse
from pathlib import Path
import json
import shutil
import time
from unittest.mock import patch

import cv2
import numpy as np

from namma import benchmark, places, priors, trainer
from namma.config import Config
from namma.workspace import Workspace, write_json


def prepare(root, scene, source):
    ws = Workspace(root / scene)
    if source:
        ws.dataset = source
    elif not (ws.dataset / "sparse").exists():
        data = root / "data" / scene
        assert (data / "FETCHED").exists()
        imported = benchmark.import_scene(data, root, scene, 'ours')
        shutil.copytree(imported.sfm / 'sparse', ws.dataset / 'sparse')
        shutil.copytree(imported.frames / 'images', ws.dataset / 'images')
    return ws


def cache_views(ws, config, detector, depth, prior_cache):
    rec = priors.pycolmap.Reconstruction(ws.dataset / 'sparse')
    factor = priors.phone_height_scale(rec, config.priors.phone_height_m)
    scale = factor['units_per_metre'] if factor else 1.
    images = {im.name: im for im in rec.images.values()}
    point_ids = set(rec.points3D.keys())
    frames = trainer.load_dataset(ws, with_priors=False)[0]
    picks = np.unique(np.linspace(0, len(frames)-1, min(config.places.max_views, len(frames))).round().astype(int))
    boxes = {}
    for n, i in enumerate(picks):
        frame = frames[i]
        rgb = frame.image.numpy()
        boxes[frame.name] = detector(rgb, config.places.threshold)
        if prior_cache:
            with np.load(prior_cache / f'{i}.npz') as data:
                assert str(data['name']) == frame.name
                args = [data[k] for k in ('d', 'x', 'y', 'z', 'wt')]
        else:
            s = min(1., config.priors.prior_long_side / max(rgb.shape[:2]))
            h, w = [round(dim * s) for dim in rgb.shape[:2]]
            disparity = depth.infer(cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA))
            uv, z, weights = priors._observed_depths(rec, images[frame.name], point_ids)
            x, y = (uv * [w / frame.width, h / frame.height]).astype(int).T
            args = disparity, x.clip(0, w-1), y.clip(0, h-1), z, weights
        values, mask, _ = priors.fit_inverse_depth(*args, config.priors.min_points)
        np.savez(ws.priors / (frame.name + '.npz'), depth=(np.where(mask, values, 0)/scale).astype(np.float16))
        if n % 20 == 0:
            print(ws.root.name, n, len(picks), flush=True)
    write_json(ws.root / 'cache.json', dict(boxes=boxes, scale=scale))


def timed_review(original, model):
    """Isolate the cost added inside places.run, including a new model load per scene."""
    def measure(groups, frames, _):
        import torch
        from namma.place_check import Verifier
        from threading import Event, Thread

        def rss():
            return int(Path('/proc/self/status').read_text().split('VmRSS:')[1].split()[0]) / 1024

        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        before = torch.cuda.memory_allocated()
        initial = rss()
        samples = [initial]
        done = Event()

        def sample():
            while not done.wait(.02):
                samples.append(rss())

        monitor = Thread(target=sample)
        monitor.start()
        try:
            start = time.perf_counter()
            verify = Verifier(model) if model else Verifier()
            torch.cuda.synchronize()
            loaded = time.perf_counter()
            result = original(groups, frames, verify)
            torch.cuda.synchronize()
            end = time.perf_counter()
        finally:
            done.set()
            monitor.join()
        print(dict(candidates=len(groups), load_s=round(loaded-start, 2), total_s=round(end-start, 2),
                   peak_gpu_MiB=round((torch.cuda.max_memory_allocated()-before)/2**20),
                   sampled_rss_increase_MiB=round(max(samples+[rss()])-initial)), flush=True)
        return result
    return measure


def contact_sheet(ws, groups, frames, chosen):
    """Show the three original views for every group before running SigLIP."""
    from namma.place_check import views
    rows = []
    for i, group in enumerate(groups):
        cards = []
        for det in views(group, frames):
            image = cv2.imread(str(ws.dataset / 'images' / frames[det.frame].name))
            h, w = image.shape[:2]
            x, y, r, b = map(round, det.box)
            cv2.rectangle(image, (x, y), (r, b), (0, 255, 255), max(2, w//400))
            card = cv2.resize(image, (360, 240), interpolation=cv2.INTER_AREA)
            label = f"{i} {group.cls} {'public' if any(group is g for g in chosen) else 'review'}"
            cv2.putText(card, label, (4, 231), 0, .65, (0, 0, 0), 4)
            cv2.putText(card, label, (4, 231), 0, .65, (255, 255, 255), 1, cv2.LINE_AA)
            cards.append(card)
        rows.append(np.hstack(cards))
    if rows:
        cv2.imwrite(str(ws.root/'groups.jpg'), np.vstack(rows))


def replay(ws, config, check, additional=False):
    data = json.loads((ws.root / 'cache.json').read_text())
    frames = trainer.load_dataset(ws)[0]
    for frame in frames:
        frame.c2w[:3, 3] /= data['scale']
    names = iter(data['boxes'])
    choose = places.choose
    def select(groups, maximum):
        chosen = choose(groups, maximum)
        if not check:
            contact_sheet(ws, groups, frames, chosen)
        # Separate diagnostic on groups suppressed by the older rules. Never
        # mix these with the original public pin counts.
        return groups if additional else chosen
    def detect(rgb, threshold):
        return data['boxes'][next(names)]
    with patch.object(places, 'choose', select):
        metrics, _ = places.run(ws, config, detector=detect, frames=frames, verifier=check)
    if 'error' in metrics or metrics.get('warnings'):
        raise ValueError(metrics)
    details = json.loads((ws.root / 'places/detections.json').read_text())
    label = 'additional' if additional else 'score' if check else 'audit'
    write_json(ws.root / (label + '.json'), details)
    print(ws.root.name, label, [(p['name'], p['frames']) for p in details], flush=True)
    cards = []
    for i, item in enumerate(details):
        img = cv2.imread(str(ws.dataset / 'images' / item['best_frame']))
        h, w = img.shape[:2]
        x0, y0, x1, y1 = item['best_box']
        cv2.rectangle(img, (x0, y0), (x1, y1), (60, 255, 255), max(2, w//500))
        radius = max(x1-x0, y1-y0, 80)
        x, y = (x0+x1)//2, (y0+y1)//2
        img = img[max(0, y-radius):y+radius, max(0, x-radius):x+radius]
        s = 300/max(img.shape[:2])
        crop = cv2.resize(img, None, fx=s, fy=s)
        card = np.zeros((332, 300, 3), np.uint8)
        card[:crop.shape[0], :crop.shape[1]] = crop
        cv2.putText(card, f"{i} {item['name']}", (8, 321), 0, .55, (255, 255, 255), 1, cv2.LINE_AA)
        cards.append(card)
    if cards:
        while len(cards) % 4:
            cards.append(np.zeros_like(cards[0]))
        cv2.imwrite(str(ws.root / (label + '.jpg')), np.vstack([np.hstack(cards[i:i+4]) for i in range(0,len(cards),4)]))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['cache', 'audit', 'score', 'additional'])
    parser.add_argument('root', type=Path)
    parser.add_argument('scenes', nargs='+')
    parser.add_argument('--source', type=Path)
    parser.add_argument('--prior-cache', type=Path)
    parser.add_argument('--detector', default=places.MODEL)
    parser.add_argument('--depth', default=priors.DEPTH_ANYTHING)
    parser.add_argument('--check-model')
    parser.add_argument('--views', type=int, default=160)
    args = parser.parse_args()
    cfg = Config()
    cfg.places.max_views = args.views
    check = False
    if args.action == 'cache':
        detector = places.Detector(args.detector)
        depth = None if args.prior_cache else priors._DepthAnything(args.depth)
    elif args.action in ('score', 'additional'):
        from namma import place_check
        check = True
        patch.object(place_check, 'review', timed_review(place_check.review, args.check_model)).start()
    for scene in args.scenes:
        job = prepare(args.root, scene, args.source)
        if args.action == 'cache':
            cache_views(job, cfg, detector, depth, args.prior_cache)
        else:
            cfg.places.max_views = len(json.loads((job.root / 'cache.json').read_text())['boxes'])
            replay(job, cfg, check, args.action == 'additional')
