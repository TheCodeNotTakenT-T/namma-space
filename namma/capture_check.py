"""Check footage before the long build: is every clip sharp, steady, evenly exposed, and do the clips join?

    python -m namma capture-check CLIPS [CLIPS ...] [--side-views] [--json report.json]

CLIPS are video files or folders of them; the clips are taken in walking order, sorted by name like the studio
does. Each clip is decoded once on the CPU at reduced size and measured the way the frames stage measures it:
  sharpness relative to the +-5 s rolling median: a blurred stretch is a dip;
  image motion (median Lucas-Kanade flow), turned into an approximate turning speed for a phone's main lens;
  too little detail: stretches with few corners to track or where tracking failed (a plain wall, a very fast move);
  brightness: exposure that jumps while the view barely moves (auto exposure re-adapting), dark or clipped footage.
Consecutive clips must overlap: SIFT features from the last seconds of one clip are matched with the first seconds
of the next and checked with a RANSAC fundamental matrix; few inliers means the camera solve may not join them.
The thresholds are rules of thumb from our own captures (the Round 1 classroom, the Gyan Mandir walk), not
guarantees: a clip that passes can still reconstruct poorly, and each flag says what it saw.
"""
import argparse
import json
import sys
from pathlib import Path

import av
import cv2
import numpy as np

from namma import frames
from namma.backup import VIDEO_TYPES

SHARP_WIDTH, FLOW_WIDTH = 480, 320
SAMPLES_PER_S = 15       # frames measured per second of video; the rest are only decoded
HFOV_DEG = 70.0          # a phone main lens (about 24-26 mm equivalent) filming 16:9
FAST_TURN = 20.0         # degrees per second when no shutter-specific phone limit was saved
BLUR_REL = 0.6           # sharpness below 60% of the +-5 s median (a plain wall is not blur: see LOW_DETAIL)
LOW_DETAIL = 25          # trackable corners in a 320-pixel-wide frame: a furnished view gives ~100, a plain wall ~20
MIN_STRETCH = 0.5        # seconds: shorter dips are harmless, the frames stage skips them
EXPOSURE_STOPS = 0.5     # brightness change within 0.5 s while turning slower than STEADY
STEADY = 12.0            # degrees per second
DARK_LUMA = 55           # median brightness out of 255
CLIPPED = 0.05           # share of pure-white pixels in a typical frame
CLIPPED_PART, CLIPPED_TAKE_SHARE = .03, .10
MIN_OVERLAP, CLOSE_PASS_S = .50, 40.
EYE_SECTORS_NEEDED, SLANT_SECTORS_NEEDED = 10, 6
JOIN_GOOD, JOIN_WEAK = 100, 40   # RANSAC inliers between the best pair of edge frames

# Keep in step with WalkGuide.kt. Motion is a proxy for changing viewpoint,
# not a measurement of position or proof that the subject was filmed.
EYE, FLOOR, HIGH = "Eye-level loop", "Floor at a slant", "Wall–ceiling line"
CLOSE, SIDE, BACK = "Closer pass", "Side views", "Back to the start"
LIGHT, GLARE = "Bright window, dark detail", "Washed-out highlights"
SETUP, EDGE = "Shade the window. Light the dark side.", "Keep the window at the edge."
ACROSS = "Keep the detail centred. Take two slow steps across."
PASS = "Pass doors and furniture slowly, about 1.5 m away."
SEEN, MISSED = "Side motion seen", "Side motion unclear"


def side_motion(t, motion, luma, white, corners, dx, sx, sy, share, window):
    """First 6 s window with 1.5 s of usable horizontal separation and 20 px total at 320 wide."""
    from collections import deque
    recent = deque()
    for i in range(1, len(t)):
        dt = t[i] - t[i-1]
        if window is not None and not window[0] <= t[i] <= window[1]:
            continue
        while recent and recent[0][0] < t[i] - 6.0:
            recent.popleft()
        if (not .02 <= dt <= .20 or corners[i] < LOW_DETAIL or share[i] < MIN_OVERLAP
                or white[i] > CLIPPED_PART or luma[i] < DARK_LUMA):
            continue
        if (not np.isfinite(motion[i]) or motion[i] * HFOV_DEG / dt > FAST_TURN
                or sx[i] < max(.45, 1.35 * sy[i], .4 * abs(dx[i]))):
            continue
        recent.append((t[i], dt, min(sx[i], 3.)))
        if sum(r[1] for r in recent) >= 1.5 and sum(r[2] for r in recent) >= 20:
            return float(t[i])
    return -1.


def capture_info(path):
    """Accept timing only from the matching single-file Namma Capture report.
    Never follow a path in a sidecar or trust its verdict in place of the video.
    """
    report = path.with_name(path.stem + "_capture_report.json")
    try:
        if report.stat().st_size > 1_000_000:
            return {}
        info = json.loads(report.read_text(encoding="utf8"))
        files = info["files"]
        if (info["app"] != "Namma Capture" or len(files) != 1 or files[0]["name"] != path.name
                or files[0]["bytes"] != path.stat().st_size):
            return {}
        n = info["numbers"]
        if n["pass"] not in (CLOSE, SIDE):
            return {}
        result = dict(side_views=n["pass"] == SIDE, dim_chosen=n.get("dim_chosen") is True,
                      manual_exposure=n.get("manual_exposure") is True)
        limit = float(n.get("turn_limit_deg_s", FAST_TURN))
        if 10 <= limit <= 35:
            result["turn_limit_deg_s"] = limit
        start, end = (float(n[k]) for k in ("pass_start_s", "pass_end_s"))
        if start == end == -1 or (0 <= start <= end <= start + CLOSE_PASS_S and np.isfinite(end)):
            result["pass_window"] = start, end
        counts = [n.get(k) for k in ("eye_sectors", "floor_sectors", "ceiling_sectors")]
        if all(type(v) is int and 0 <= v <= 12 for v in counts) and type(n.get("loop_closed")) is bool:
            result["coverage"] = counts + [n["loop_closed"]]
        marked, held = n.get("doorways_marked"), n.get("doorways_held")
        if type(marked) is int and type(held) is int and 0 <= held <= marked:
            result["missed_pauses"] = marked - held
        return result
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        return {}


def _clock(seconds):
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def _stretches(mask, t, min_len, merge=0.3):
    """Runs of True in `mask` (per frame, times `t`), joined across short gaps, at least `min_len` seconds long."""
    runs, start = [], None
    for i, flag in enumerate(mask):
        if flag and start is None:
            start = i
        if start is not None and (not flag or i == len(mask) - 1):
            runs.append([t[start], t[i if flag else i - 1]])
            start = None
    merged = []
    for a, b in runs:
        if merged and a - merged[-1][1] <= merge:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged if b - a >= min_len]


_PLANAR_8BIT = {"yuv420p", "yuvj420p", "nv12", "yuv422p", "yuvj422p", "yuv444p", "yuvj444p"}


def _luma(frame, width):
    """Brightness image `width` wide. 8-bit phone video stores it as its first plane: read it without converting."""
    if frame.format.name not in _PLANAR_8BIT:
        return frames._gray(frame, width)
    plane = frame.planes[0]
    y = np.frombuffer(plane, np.uint8).reshape(-1, plane.line_size)[: frame.height, : frame.width]
    small = cv2.resize(y, (width, int(round(frame.height * width / frame.width / 2) * 2)), interpolation=cv2.INTER_AREA)
    if int(frame.color_range) != 2 and frame.format.name[:4] != "yuvj":  # limited (TV) range 16-235 to 0-255
        small = cv2.convertScaleAbs(small, alpha=255 / 219, beta=-16 * 255 / 219)
    return small


def _motion_and_detail(prev, cur):
    """frames._motion, plus how many corners there were to track (few = a plain wall or floor)."""
    pts = cv2.goodFeaturesToTrack(prev, maxCorners=500, qualityLevel=0.01, minDistance=7)
    corners = 0 if pts is None else len(pts)
    if corners < 20:
        return float("nan"), corners, 0., 0., 0., 0.
    pts = pts[:150]
    nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, cur, pts, None, winSize=(15, 15), maxLevel=2)
    back, st2, _ = cv2.calcOpticalFlowPyrLK(cur, prev, nxt, None, winSize=(15, 15), maxLevel=2)
    ok = (st[:, 0] == 1) & (st2[:, 0] == 1) & (np.linalg.norm((back - pts)[:, 0], axis=1) < 1.0)
    if ok.sum() < 20:
        return float("nan"), corners, 0., 0., 0., 0.
    delta = (nxt - pts)[ok, 0]
    n = len(delta)
    sorted_xy = np.sort(delta, axis=0)
    sx, sy = sorted_xy[4*n//5] - sorted_xy[n//5]
    return (float(np.median(np.linalg.norm(delta, axis=1))) / prev.shape[1], corners,
            sorted_xy[n//2, 0], sx, sy, float(ok.mean()))


def measure(path, progress=None):
    """Per-sample table (time, sharpness, motion, brightness, clipped share, corners, shadows, flow and overlap), samples per second, clip facts."""
    rows, prev, meta = [], None, {}
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        fps = float(stream.average_rate or stream.guessed_rate or 30)
        tags = {k.lower(): v for k, v in (container.metadata or {}).items()}
        device = " ".join(v for v in (tags.get("com.android.manufacturer"), tags.get("com.android.model")) if v)
        meta.update(device=device or tags.get("com.apple.quicktime.model", ""), created=tags.get("creation_time", ""))
        total = stream.frames or 0
        step = max(1, int(round(fps / SAMPLES_PER_S)))
        meta["fps"] = fps
        for i, frame in enumerate(container.decode(stream)):
            if i == 0:
                meta.update(width=frame.width, height=frame.height, transfer=int(frame.color_trc),
                            rotation=int(getattr(frame, "rotation", 0) or 0))
            if i % step:
                continue
            t = float(frame.pts * stream.time_base) if frame.pts is not None else i / fps
            gray = _luma(frame, min(SHARP_WIDTH, frame.width))
            small = cv2.resize(gray, (FLOW_WIDTH, int(round(gray.shape[0] * FLOW_WIDTH / gray.shape[1]))),
                               interpolation=cv2.INTER_AREA)
            motion, corners, dx, sx, sy, tracked = (0., 500, 0., 0., 0., 0.) if prev is None else _motion_and_detail(prev, small)
            rows.append((t, frames._sharpness(gray), motion, float(small.mean()), float((small >= 250).mean()), corners,
                         float((small <= 45).mean()), dx, sx, sy, tracked))
            prev = small
            if progress and i % 300 == 0:
                progress(i, total)
    return np.array(rows, dtype=float).reshape(-1, 11), fps / step, meta


def judge(table, rate, meta):
    """Problems in one clip, each with what it saw and what to do; and a few numbers for the report.
    `rate` is samples per second (motion is measured between samples)."""
    if not len(table):
        raise ValueError("No frames decoded")
    fps = meta.get("fps", rate)
    t, sharp, motion, luma, clipped, corners = table.T[:6]
    shadows, dx, sx, sy, tracked = table.T[6:] if table.shape[1] == 11 else np.zeros((5, len(t)))
    duration = float(t[-1] - t[0]) if len(t) > 1 else 0.0
    side = meta.get("side_views", False)
    route = [EYE, FLOOR, HIGH, SIDE if side else CLOSE, BACK]
    problems, notes = [], [" → ".join(route), ACROSS if side else PASS]
    if meta.get("coverage"):
        eye, floor, high, closed = meta["coverage"]
        for title, count, needed, fix in (
                (EYE, eye, EYE_SECTORS_NEEDED, "Walk slowly along the walls at eye level"),
                (FLOOR, floor, SLANT_SECTORS_NEEDED, "Tilt down a little and turn slowly."),
                (HIGH, high, SLANT_SECTORS_NEEDED, "Tilt up a little and turn slowly.")):
            if count < needed:
                problems.append(("check", f"{title} ({count}/12)", fix))
        if not closed:
            problems.append(("check", BACK, "Face the way you started, then stop."))
    else:
        notes.append("No matching phone report. Directions and return to start are unverified.")
    if meta.get("missed_pauses"):
        problems.append(("check", "Doorway pauses", "Stop 2.5 s at each doorway and look slowly into the next room"))
    width, height = meta.get("width", 0), meta.get("height", 0)
    portrait = meta.get("rotation", 0) % 180 == 90 or height > width
    if portrait:
        problems.append(("re-film", "filmed upright (portrait)", "hold the phone sideways (landscape)"))
    if meta.get("transfer") in frames.HDR_TRANSFERS:
        problems.append(("re-film", f"HDR video ({frames.HDR_TRANSFERS[meta['transfer']]})",
                         "turn HDR video off in the camera settings"))
    if max(width, height) < 1920:
        problems.append(("re-film", f"low resolution ({width}x{height})", "film at 1080p at 30 fps"))
    if fps < 24:
        problems.append(("re-film", f"{fps:.0f} fps", "film at 30 fps"))
    if duration < 20:
        problems.append(("re-film" if duration < 10 else "check", f"only {duration:.0f} s long", "allow about 3–5 minutes for one room"))

    half = max(1, int(round(5 * rate)))
    rolling = np.array([np.median(sharp[max(0, i - half): i + half + 1]) for i in range(len(sharp))])
    blurry = sharp < BLUR_REL * rolling
    dt = np.diff(t, prepend=t[0] - 1 / rate)
    turn = np.nan_to_num(motion, nan=0.0) * HFOV_DEG / np.where(dt > 0, dt, 1 / rate)
    fast = turn > meta.get("turn_limit_deg_s", FAST_TURN)
    bare = (np.isnan(motion) & (t - t[0] > .3)) | (corners < LOW_DETAIL)
    weak = (tracked < MIN_OVERLAP) & ~bare & (t - t[0] > .3) & (table.shape[1] == 11)
    for label, mask, fix in (
            ("blurry", blurry, "move and turn slower; more light lets the phone use a faster shutter"),
            ("Weak overlap between views", weak, "Keep part of the last view in frame."),
            ("turning too fast", fast, "slow down and follow the phone's quarter-turn cue"),
            ("too little detail in view", bare, "keep furniture or edges in view; never film a plain wall up close")):
        runs = _stretches(mask, t, MIN_STRETCH)
        if runs:
            seconds = sum(b - a for a, b in runs)
            where = ", ".join(f"{_clock(a)}-{_clock(b)}" for a, b in runs[:6]) + (" ..." if len(runs) > 6 else "")
            share = seconds / max(duration, 1e-9)
            limit = .3 if label.startswith("too little") else .25 if label.startswith("Weak") else .15
            problems.append(("re-film" if share > limit else "check", f"{label} for {seconds:.0f} s ({where})", fix))

    stops = np.log2(np.maximum(luma, 1.0))
    lag = min(len(t), max(1, int(np.ceil(0.5 * rate))))
    steady = np.convolve(turn, np.ones(lag) / lag, mode="same") < STEADY
    jumps = np.zeros(len(t), bool)
    jumps[lag:] = (np.abs(stops[lag:] - stops[:-lag]) > EXPOSURE_STOPS) & steady[lag:]
    if meta.get("manual_exposure"):
        jumps[:] = False
    usable = float((~(blurry | fast | bare | weak | jumps)).mean())
    if duration >= 10 and usable < .60:
        problems.append(("re-film", f"Only {usable:.0%} of the footage is usable", "Film again slower, with more light and corners in view"))
    jump_runs = _stretches(jumps, t, 0.0, merge=1.0)
    if jump_runs:
        problems.append(("re-film" if len(jump_runs) > 3 else "check",
                         f"brightness jumped {len(jump_runs)}x while the view barely moved "
                         f"(at {', '.join(_clock(a) for a, _ in jump_runs[:5])})",
                         "lock exposure: press and hold on the screen until AE/AF lock shows"))
    if np.median(luma) < DARK_LUMA:
        problems.append(("re-film" if np.median(luma) < 30 and not meta.get("dim_chosen") else "check", f"dark (median brightness {np.median(luma):.0f}/255)",
                         "turn on every light, film in daytime: dark footage is noisy and blurry"))
    washed = float((clipped > CLIPPED_PART).mean())
    backlit = _stretches((clipped > CLIPPED_PART) & (shadows >= .20), t, MIN_STRETCH)
    if backlit:
        where = ", ".join(f"{_clock(a)}–{_clock(b)}" for a, b in backlit[:6])
        problems.append(("check", f"{LIGHT} ({where})", SETUP + " " + EDGE))
    elif washed > CLIPPED_TAKE_SHARE or np.median(clipped) > CLIPPED:
        problems.append(("check", f"{GLARE} in {washed:.0%} of the take", SETUP + " " + EDGE))
    window = meta.get("pass_window")
    seen = -1.
    if side:
        seen = side_motion(t - t[0], motion, luma, clipped, corners, dx, sx, sy, tracked, window)
        if window is None:
            notes.append("No matching pass times. Checked the whole clip for side motion.")
        if window is None and seen >= 0:
            notes.append(f"Motion at {_clock(seen)} could be from the first loop.")
            seen = -1.
        if seen < 0:
            problems.append(("check", MISSED, ACROSS))
        else:
            notes.append(f"{SEEN} at {_clock(seen)}")
    numbers = {"duration_s": round(duration, 1), "fps": round(fps, 2), "resolution": f"{width}x{height}",
               "median_turn_deg_s": round(float(np.median(turn)), 1),
               "p90_turn_deg_s": round(float(np.percentile(turn, 90)), 1),
               "flagged_share": round(1 - usable, 3),
               "median_brightness": round(float(np.median(luma)), 1),
               "median_corners": int(np.median(corners)),
               "brightness_range_stops": round(float(np.percentile(stops, 95) - np.percentile(stops, 5)), 2)}
    numbers.update(route=route, usable_share=round(usable, 3),
                   clear_share=round(float((~(blurry | fast | bare | weak | jumps) & (clipped <= CLIPPED_PART)).mean()), 3),
                   washed_out_share=round(washed, 3),
                   backlit_s=round(sum(b-a for a, b in backlit), 1), side_seen_s=round(seen, 2))
    return problems, notes, numbers


def _edge_frames(path, at_end, count=3, width=1280):
    """Grey frames from the first or last few seconds of a clip."""
    out = []
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        duration = float(container.duration or 0) / av.time_base
        times = [max(0.0, duration - 0.6 - k) for k in range(count)] if at_end else [0.3 + k for k in range(count)]
        for target in times:
            container.seek(int(target / stream.time_base), stream=stream, backward=True, any_frame=False)
            for frame in container.decode(stream):
                if frame.pts is None or float(frame.pts * stream.time_base) >= target - 0.05:
                    out.append(frames._gray(frame, min(width, frame.width)))
                    break
    return out


def join_strength(earlier, later):
    """RANSAC inliers between the best pair of frames from the end of `earlier` and the start of `later`."""
    sift = cv2.SIFT_create(nfeatures=3000)
    ends = [sift.detectAndCompute(g, None) for g in _edge_frames(earlier, True)]
    starts = [sift.detectAndCompute(g, None) for g in _edge_frames(later, False)]
    matcher, best = cv2.BFMatcher(cv2.NORM_L2), 0
    for k1, d1 in ends:
        for k2, d2 in starts:
            if d1 is None or d2 is None or len(k1) < 8 or len(k2) < 8:
                continue
            pairs = [p for p in matcher.knnMatch(d1, d2, k=2) if len(p) == 2]
            good = [a for a, b in pairs if a.distance < 0.75 * b.distance]
            if len(good) < 8:
                continue
            p1 = np.float32([k1[a.queryIdx].pt for a in good])
            p2 = np.float32([k2[a.trainIdx].pt for a in good])
            _, mask = cv2.findFundamentalMat(p1, p2, cv2.FM_RANSAC, 1.5, 0.999)
            best = max(best, int(mask.sum()) if mask is not None else 0)
    return best


def clips_in(paths):
    found = []
    for p in map(Path, paths):
        if p.is_dir():
            found += sorted((c for c in p.iterdir() if c.is_file() and c.name.lower().endswith(VIDEO_TYPES)),
                            key=lambda c: c.name.lower())
        elif p.is_file():
            found.append(p)
        else:
            raise SystemExit(f"Not found: {p}")
    if not found:
        raise SystemExit("No videos found (looked for " + ", ".join(VIDEO_TYPES) + ")")
    return found


def check(paths, say=print, side_views=False):
    clips = clips_in(paths)
    report = []
    for n, clip in enumerate(clips, 1):
        say(f"[{n}/{len(clips)}] measuring {clip.name} ...")
        table, rate, meta = measure(clip)
        meta.update(capture_info(clip))
        meta["side_views"] = side_views or meta.get("side_views", "_SideViews" in clip.stem)
        problems, notes, numbers = judge(table, rate, meta)
        entry = {"clip": clip.name, "path": str(clip), "device": meta.get("device", ""), "created": meta.get("created", ""),
                 **numbers, "problems": [{"severity": s, "saw": w, "fix": f} for s, w, f in problems], "notes": notes}
        if n > 1:
            inliers = join_strength(clips[n - 2], clip)
            entry["join_inliers"] = inliers
            if inliers < JOIN_WEAK:
                entry["problems"].append({"severity": "re-film", "saw": f"does not start where {clips[n - 2].name} ended "
                                          f"({inliers} matching points)",
                                          "fix": "start each clip in the doorway where the previous one stopped, "
                                                 "with about 5 s of overlap"})
            elif inliers < JOIN_GOOD:
                entry["problems"].append({"severity": "check", "saw": f"weak overlap with {clips[n - 2].name} "
                                          f"({inliers} matching points)", "fix": "overlap more at the doorway"})
        severities = {p["severity"] for p in entry["problems"]}
        entry["verdict"] = "re-film" if "re-film" in severities else "check" if severities else "good"
        report.append(entry)
    return report


def render(report):
    lines = []
    total = sum(e["duration_s"] for e in report)
    lines.append(f"Capture check: {len(report)} clip(s), {_clock(total)} of video")
    for e in report:
        verdict = {"good": "Usable", "check": "Usable with weak spots", "re-film": "Re-film needed"}[e["verdict"]]
        head = f"{verdict}  {e['clip']}  ({_clock(e['duration_s'])}, {e['resolution']} at {e['fps']:g} fps, " \
               f"turning {e['median_turn_deg_s']:g} deg/s typical, {e['p90_turn_deg_s']:g} at the fastest 10%)"
        if "join_inliers" in e:
            head += f", joins the previous clip with {e['join_inliers']} points"
        lines.append(head)
        for p in e["problems"]:
            lines.append(f"    - {p['saw']}: {p['fix']}")
        for note in e["notes"]:
            lines.append(f"    . {note}")
    bad = [e["clip"] for e in report if e["verdict"] == "re-film"]
    lines.append("Re-film needed · " + ", ".join(bad) if bad else
                 "Usable" if all(e["verdict"] == "good" for e in report) else "Usable with weak spots")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m namma capture-check", description=__doc__.split("\n\n")[0])
    ap.add_argument("clips", nargs="+", help="video files or folders, in walking order")
    ap.add_argument("--json", help="also write the full report here")
    ap.add_argument("--side-views", action="store_true", help="Check Side views on clips renamed after capture")
    args = ap.parse_args(argv)
    report = check(args.clips, say=lambda s: print(s, file=sys.stderr, flush=True), side_views=args.side_views)
    print(render(report))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1))
    return 1 if any(e["verdict"] == "re-film" for e in report) else 0


if __name__ == "__main__":
    sys.exit(main())
