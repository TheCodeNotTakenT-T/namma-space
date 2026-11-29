"""Pick sharp, well-overlapping frames from each video (PyAV BSD-3, OpenCV Apache-2.0).

Frames are named after their video and position, v01_000123.jpg, so sorting the names keeps the
walking order across videos (the camera solve matches neighbours in that order, joins included).
Pass 1 decodes every frame at reduced size and measures
  sharpness = sqrt(var(Laplacian) * mean(Sobel^2)), relative to its +-1 s rolling median, and
  motion    = median forward/backward-checked Lucas-Kanade flow, as a fraction of the width.
A keyframe is triggered when the accumulated motion since the last one reaches `shift` or `max_gap`
seconds pass (never before `min_gap`); the sharpest frame within +-`window` s of the trigger wins.
Pass 2 decodes again and writes only the chosen frames at full resolution, turned upright when the phone
recorded a rotation flag (a video filmed with the phone held upright is stored sideways plus that flag).
HDR video (PQ or HLG, as phones record by default) is converted to ordinary colours the way a phone shows it on an
ordinary screen: linear light, reference white (203 nits) to white, a soft roll-off for highlights, BT.2020 to
BT.709 primaries, sRGB encoding. The receipt notes it; recording with HDR off still gives the most faithful colours.
"""
import csv
import math
from concurrent.futures import ThreadPoolExecutor

import av
import cv2
import numpy as np


def _colorspace(frame):
    cs = int(frame.colorspace)  # 1 = BT.709, 2 = unspecified
    if cs in (0, 2) or cs > 10:
        return "ITU709" if frame.height >= 720 else "ITU601"
    return cs


def _color_range(frame):
    r = int(frame.color_range)  # 1 = limited (MPEG), 2 = full (JPEG)
    return r if r in (1, 2) else 1


def _gray(frame, width):
    height = int(round(frame.height * width / frame.width / 2) * 2)
    return frame.reformat(width=width, height=height, format="gray", src_colorspace=_colorspace(frame),
                          src_color_range=_color_range(frame), dst_color_range="JPEG",
                          interpolation="AREA").to_ndarray()


def _rgb(frame, hdr=False):
    return frame.reformat(format="rgb48le" if hdr else "rgb24", src_colorspace=_colorspace(frame),
                          src_color_range=_color_range(frame), dst_color_range="JPEG", interpolation="BICUBIC").to_ndarray()


HDR_TRANSFERS = {16: "PQ (HDR10 / Dolby Vision)", 18: "HLG"}  # FFmpeg AVColorTransferCharacteristic
BT2020_LUMA = np.array([0.2627, 0.6780, 0.0593], np.float32)
BT2020_TO_BT709 = np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]], np.float32)


def _signal_to_light(transfer):
    """Per-channel table: 16-bit HDR code value -> light. HLG: scene light (0..1); PQ: nits."""
    e = np.arange(65536, dtype=np.float64) / 65535.0
    if transfer == 18:
        a, b, c = 0.17883277, 0.28466892, 0.55991073
        return np.where(e <= 0.5, e * e / 3.0, (np.exp((np.maximum(e, 0.5) - c) / a) + b) / 12.0).astype(np.float32)
    m1, m2, c1, c2, c3 = 0.1593017578125, 78.84375, 0.8359375, 18.8515625, 18.6875
    q = np.power(e, 1.0 / m2)
    return (10000.0 * np.power(np.maximum(q - c1, 0.0) / (c2 - c3 * q), 1.0 / m1)).astype(np.float32)


_LIGHT = {}
_SRGB = (np.clip(np.where((x := np.linspace(0.0, 1.0, 4096)) <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055),
                 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)  # linear (12-bit) -> sRGB byte


def hdr_to_sdr(rgb16, transfer):
    """16-bit BT.2100 HLG (transfer 18) or PQ (16) RGB, BT.2020 primaries -> 8-bit sRGB (per-channel arithmetic:
    NumPy's matmul on a 3-element inner axis is very slow)."""
    if transfer not in _LIGHT:
        _LIGHT[transfer] = _signal_to_light(transfer)
    light = _LIGHT[transfer][rgb16]
    r, g, b = light[..., 0], light[..., 1], light[..., 2]
    if transfer == 18:  # HLG scene light through the reference display's OOTF (1000 nits, system gamma 1.2)
        gain = (1000.0 / 203.0) * np.power(np.maximum(0.2627 * r + 0.6780 * g + 0.0593 * b, 1e-6), 0.2)
    else:  # PQ is absolute light already
        gain = np.float32(1.0 / 203.0)
    m = BT2020_TO_BT709
    out = np.empty_like(light)
    for k in range(3):  # BT.709 primaries, reference white -> 1.0
        np.maximum((m[k, 0] * r + m[k, 1] * g + m[k, 2] * b) * gain, 0.0, out=out[..., k])
    peak = out.max(-1)  # highlights above 0.8 roll off towards 1.0, hue kept
    high = peak > 0.8
    out[high] *= ((0.8 + 0.2 * np.tanh((peak[high] - 0.8) / 0.2)) / peak[high])[:, None]
    return _SRGB[np.minimum(out * 4095.0 + 0.5, 4095.0).astype(np.uint16)]


def _upright(image, rotation):
    """Undo the container's display rotation (counter-clockwise degrees, as PyAV reports it)."""
    k = int(round((rotation or 0) / 90)) % 4
    return np.ascontiguousarray(np.rot90(image, k)) if k else image


def _sharpness(gray):
    g = gray.astype(np.float32)
    lap = cv2.Laplacian(g, cv2.CV_32F, ksize=3).var()
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return math.sqrt(max(float(lap), 1e-6) * max(float(np.mean(gx * gx + gy * gy)), 1e-6))


def _motion(prev, cur):
    pts = cv2.goodFeaturesToTrack(prev, maxCorners=500, qualityLevel=0.01, minDistance=7)
    if pts is None or len(pts) < 20:
        return float("nan")
    nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, cur, pts, None, winSize=(21, 21), maxLevel=4)
    back, st2, _ = cv2.calcOpticalFlowPyrLK(cur, prev, nxt, None, winSize=(21, 21), maxLevel=4)
    ok = (st[:, 0] == 1) & (st2[:, 0] == 1) & (np.linalg.norm((back - pts)[:, 0], axis=1) < 1.0)
    if ok.sum() < 20:
        return float("nan")
    return float(np.median(np.linalg.norm((nxt - pts)[ok, 0], axis=1))) / prev.shape[1]


def _in_range(t, cfg):
    return t >= cfg.start_s and (cfg.end_s <= 0 or t <= cfg.end_s)


def analyse(video, cfg, progress=None):
    rows, prev, meta = [], None, {}
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        fps = float(stream.average_rate or stream.guessed_rate or 30)
        total = stream.frames or 0
        for i, frame in enumerate(container.decode(stream)):
            if not meta:
                meta = {"rotation": int(getattr(frame, "rotation", 0) or 0), "transfer": int(frame.color_trc),
                        "width": frame.width, "height": frame.height}
            t = float(frame.pts * stream.time_base) if frame.pts is not None else i / fps
            if cfg.end_s > 0 and t > cfg.end_s:
                break
            if not _in_range(t, cfg):
                continue
            gray = _gray(frame, min(cfg.sharp_width, frame.width))
            small = cv2.resize(gray, (cfg.flow_width, int(round(gray.shape[0] * cfg.flow_width / gray.shape[1]))),
                               interpolation=cv2.INTER_AREA)
            rows.append({"idx": i, "t": t, "sharp": _sharpness(gray),
                         "motion": 0.0 if prev is None else _motion(prev, small), "luma": float(small.mean())})
            prev = small
            if progress and i % 300 == 0:
                progress(i, total)
    return rows, fps, meta


def select(rows, fps, cfg, min_gap):
    n = len(rows)
    sharp = np.array([r["sharp"] for r in rows])
    half = max(1, int(fps))
    rolling = np.array([np.median(sharp[max(0, i - half): i + half + 1]) for i in range(n)])
    rel = sharp / np.maximum(rolling, 1e-9)
    motion = np.array([r["motion"] for r in rows])
    motion = np.where(np.isnan(motion), cfg.shift, motion)  # lost tracking forces a keyframe
    cum = np.cumsum(motion)
    t = np.array([r["t"] for r in rows])
    w = max(1, int(round(cfg.window * fps)))
    first = int(np.argmax(rel[: max(1, int(fps * 0.5))]))
    chosen, last = [first], first
    while True:
        k = last + 1
        while k < n and not (t[k] - t[last] >= min_gap and (cum[k] - cum[last] >= cfg.shift or t[k] - t[last] >= cfg.max_gap)):
            k += 1
        if k >= n:
            break
        candidates = [j for j in range(max(last + 1, k - w), min(n, k + w + 1)) if t[j] - t[last] >= min_gap] or [k]
        good = [j for j in candidates if rel[j] >= cfg.min_rel_sharp]
        last = max(good or candidates, key=lambda j: rel[j])
        chosen.append(last)
    for i, r in enumerate(rows):
        r["rel_sharp"] = float(rel[i])
    return chosen, cum


def export(video, wanted, out_dir, quality, prefix, rotation=0, transfer=None):
    out_dir.mkdir(parents=True, exist_ok=True)
    wanted = set(wanted)
    params = [cv2.IMWRITE_JPEG_QUALITY, quality]
    hdr = transfer in HDR_TRANSFERS

    def write(path, rgb):
        image = hdr_to_sdr(rgb, transfer) if hdr else rgb
        return cv2.imwrite(str(path), cv2.cvtColor(_upright(image, rotation), cv2.COLOR_RGB2BGR), params)

    with ThreadPoolExecutor(max_workers=8) as pool, av.open(str(video)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        futures = []
        for i, frame in enumerate(container.decode(stream)):
            if i in wanted:
                path = out_dir / f"{prefix}_{i:06d}.jpg"
                futures.append(pool.submit(write, path, _rgb(frame, hdr)))
            if i >= max(wanted):
                break
        ok = all(f.result() for f in futures)
    if not ok:
        raise RuntimeError("Writing selected frames failed")


def keyframes(ws, fc, video, prefix, progress):
    """Choose and write one video's keyframes; returns its frame table and summary."""
    rows, fps, meta = analyse(video["path"], fc, progress)
    if len(rows) < 10:
        raise RuntimeError(f"Only {len(rows)} frames decoded from {video['name']}")
    min_gap = fc.min_gap
    chosen, cum = select(rows, fps, fc, min_gap)
    while len(chosen) > fc.max_frames:
        min_gap *= 1.25
        chosen, cum = select(rows, fps, fc, min_gap)
    ws.status(message=f"{video['name']}: writing {len(chosen)} full-resolution frames", progress=None)
    export(video["path"], [rows[j]["idx"] for j in chosen], ws.frames / "images", fc.jpeg_quality, prefix,
           meta.get("rotation", 0), meta.get("transfer"))
    selected = set(chosen)
    for j, r in enumerate(rows):
        r.update(video=prefix, selected=int(j in selected))
    gaps = np.diff(cum[chosen]) if len(chosen) > 1 else np.array([0.0])
    duration = rows[-1]["t"] - rows[0]["t"]
    warnings = []
    if meta.get("transfer") in HDR_TRANSFERS:
        warnings.append(f"{video['name']} is HDR video ({HDR_TRANSFERS[meta['transfer']]}); its frames were converted to "
                        "ordinary colours. Recording with HDR video off gives the most faithful colours (docs/CAPTURE_SOP.md).")
    if min_gap > fc.min_gap:
        warnings.append(f"{video['name']}: more than {fc.max_frames} keyframes, so they were thinned to about "
                        f"{len(chosen) / max(duration, 1e-6):.1f} per second; split very long videos for denser frames.")
    return rows, {"video": prefix, "name": video["name"], "decoded_frames": len(rows), "video_fps": fps,
                  "rotation": meta.get("rotation", 0), "hdr": meta.get("transfer") in HDR_TRANSFERS, "warnings": warnings,
                  "seconds": round(duration, 1), "selected": len(chosen),
                  "selected_per_second": round(len(chosen) / duration, 3) if duration else None, "min_gap_used": min_gap,
                  "median_shift": float(np.median(gaps)), "gaps_over_2_5x_shift": int((gaps > 2.5 * fc.shift).sum()),
                  "median_rel_sharpness": float(np.median([rows[j]["rel_sharp"] for j in chosen]))}


def run(ws, cfg, videos):
    fc = cfg.frames
    for old in (ws.frames / "images").glob("*.jpg"):
        old.unlink()
    table, summaries = [], []
    for k, video in enumerate(videos):
        ws.status(stage="frames", message=f"{video['name']}: measuring sharpness and motion of every frame")
        rows, summary = keyframes(ws, fc, video, f"v{k + 1:02d}",
                                  lambda i, n, k=k: ws.status(progress=(k + (i / n if n else 0)) / len(videos)))
        table += rows
        summaries.append(summary)
    with open(ws.frames / "frame_metrics.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(table[0].keys()))
        writer.writeheader()
        writer.writerows(table)
    warnings = [w for s in summaries for w in s.pop("warnings")]
    for warning in warnings:
        ws.log("WARNING " + warning)
    return {"decoded_frames": sum(s["decoded_frames"] for s in summaries), "selected": sum(s["selected"] for s in summaries),
            "seconds": round(sum(s["seconds"] for s in summaries), 1), "videos": summaries, "warnings": warnings}
