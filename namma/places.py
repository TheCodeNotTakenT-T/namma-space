"""Places found automatically: open-vocabulary object detection on the keyframes, lifted to 3D and agreed across views.

1. Up to `places.max_views` frames, evenly along the walk, go through OWLv2 (google/owlv2-base-patch16-ensemble,
   Apache-2.0, via transformers) with a fixed vocabulary of things people look for indoors: doors and exit signs,
   boards and screens, stairs and lifts, washrooms, water, fire extinguishers, sofas, desks... (VOCABULARY). Each
   phrase belongs to one class, and each class to one of the viewer's place kinds (viewer/src/venue.js CATEGORIES).
2. Each detection becomes a 3D point: the ray through the middle of its box, at the depth MoGe measured there
   (the frame's metric depth prior, aligned to the camera solve by the priors stage), or where the ray meets the
   collision mesh when the frame has no prior. Points are in the reconstruction's own coordinates, the ones the
   website's places use (venue.js COORDINATE_SPACE 'raw-ply-v1'): the exported splats and room.glb share them.
3. Detections of one class are grouped in 3D (within the class's merge radius). A group becomes a place only when at
   least `places.min_views` different frames saw it, so a one-frame false alarm never becomes a place. Classes that
   come in rows (chairs, benches, desks) are kept only when there are few of them; a classroom does not need 40
   "Bench" labels. Places of the same kind standing in the same spot (a whiteboard seen as a screen) are merged.
4. SigLIP checks the proposed name against competing objects on the original crops. Disagreements stay local.
5. The places are written as a venue document (places/venue.json), which the website stage packages. They appear
   in search, on the map, as labels and in directions straight away; in the editor they can be renamed, moved or
   deleted like hand-tagged ones (their description says they were found automatically).

Nothing here may fail the build: any error leaves an empty venue and a warning.
"""
import json
import re
import time
import unicodedata
from dataclasses import dataclass, field

import numpy as np

MODEL = "google/owlv2-base-patch16-ensemble"

# class -> (display name, venue category, merge radius in metres, phrases, comes-in-rows). A category of None marks a
# distractor: OWLv2 gives each box to its best-matching phrase, so without "a window" a bright window is called a
# whiteboard (seen on the classroom clip, 11 Dec); distractors take those boxes and never become places.
VOCABULARY = {
    "window": ("Window", None, 1.0, ["a window"], True),
    "light": ("Light", None, 1.0, ["a ceiling light", "a tube light"], True),
    # 11 Dec, first GPU run: without it every ceiling fan in an Indian room became a "Projector" (6 in the classroom,
    # 9 in the common room)
    "fan": ("Fan", None, 1.0, ["a ceiling fan"], True),
    "smoke-detector": ("Smoke detector", None, 0.5, ["a smoke detector"], True),
    "door": ("Door", "entrance", 0.8, ["a door", "a doorway"], False),
    "exit-sign": ("Exit sign", "entrance", 0.6, ["an exit sign"], False),
    "whiteboard": ("Whiteboard", "display", 1.2, ["a whiteboard"], False),
    "blackboard": ("Blackboard", "display", 1.2, ["a blackboard", "a chalkboard"], False),
    "screen": ("Projector screen", "display", 1.2, ["a projector screen"], False),
    "projector": ("Projector", "display", 0.6, ["a projector", "a video projector"], False),
    "tv": ("TV", "display", 0.8, ["a television", "a wall-mounted TV"], False),
    "notice-board": ("Notice board", "display", 0.8, ["a notice board", "a bulletin board"], False),
    "clock": ("Clock", "info", 0.5, ["a wall clock"], False),
    "stairs": ("Stairs", "stairs", 1.5, ["a staircase", "stairs"], False),
    "lift": ("Lift", "stairs", 1.0, ["an elevator door"], False),
    "toilet": ("Toilet", "washroom", 0.8, ["a toilet"], False),
    "sink": ("Sink", "washroom", 0.6, ["a sink", "a wash basin"], False),
    "water": ("Water cooler", "food", 0.6, ["a water cooler", "a water dispenser"], False),
    "fridge": ("Fridge", "food", 0.8, ["a refrigerator"], False),
    "extinguisher": ("Fire extinguisher", "safety", 0.5, ["a fire extinguisher"], False),
    "first-aid": ("First aid", "safety", 0.5, ["a first aid box"], False),
    "sofa": ("Sofa", "seating", 1.0, ["a sofa", "a couch"], True),
    "table-tennis": ("Table tennis table", "info", 1.5, ["a table tennis table", "a ping pong table"], False),
    "podium": ("Podium", "desk", 0.8, ["a lectern", "a podium"], False),
    "desk": ("Desk", "desk", 0.9, ["a desk", "a table"], True),
    "cupboard": ("Cupboard", "item", 0.8, ["a cupboard", "a bookshelf"], True),
    "printer": ("Printer", "utility", 0.6, ["a printer"], False),
    "ac": ("Air conditioner", "utility", 0.8, ["an air conditioner"], False),
    "bin": ("Dustbin", "utility", 0.5, ["a dustbin", "a trash can"], True),
    "socket": ("Power socket", "utility", 0.4, ["a wall power socket"], True),
    "bench": ("Bench", "seating", 0.9, ["a bench"], True),
    "chair": ("Chair", "seating", 0.6, ["a chair"], True),
}
ROWS_LIMIT = 3          # a comes-in-rows class with more groups than this is left out
# Flat bright rectangles: a dim window scored 0.33 as a whiteboard on the classroom clip (11 Dec), so boards and
# screens need a clearer score than the general threshold.
STRICT = {"whiteboard": 0.4, "blackboard": 0.4, "screen": 0.4, "tv": 0.4, "notice-board": 0.4,
          # 11 Dec, measured on the found boxes: a real projector scored 0.82 as "a projector"; three ceiling fans seen
          # from below 0.60-0.66 (and 0.65-0.70 as "a ceiling-mounted projector", now gone), while "a ceiling fan" did
          # not even make their top six phrases. A bag on a desk came out as a printer at 0.45.
          "projector": 0.72, "printer": 0.5}
# Within one class, a group seen in fewer than this share of the frames of the class's best-seen group is a ghost of
# it (11 Dec: one table tennis table seen in 121 frames also left groups of 4 frames 2 m away).
RELATIVE_SUPPORT = 0.25
# A box whose best distractor scores at least this share of its best real class is left to the distractor.
AMBIGUOUS = 0.8
SAME_SPOT = 0.6         # metres: places of the same kind closer than this are one place


@dataclass
class Detection:
    cls: str
    score: float
    frame: int           # index in the frame list (walk order)
    point: np.ndarray    # [3] reconstruction coordinates
    box: list = field(default_factory=list)
    size: float = 0.0    # metres: the box's width at the object's distance (a big table merges over its own length)


@dataclass
class Group:
    cls: str
    points: list
    frames: set
    scores: list
    first: int
    best: Detection
    sizes: list = field(default_factory=list)
    observations: list = field(default_factory=list)

    @property
    def position(self):
        return np.median(np.array(self.points), axis=0)

    @property
    def score(self):
        return float(np.mean(self.scores))

    @property
    def size(self):
        return float(np.median(self.sizes)) if self.sizes else 0.0


def lift(u, v, K, c2w, depth):
    """The 3D point at pixel (u, v) and z-depth `depth` (OpenCV camera, c2w 4x4)."""
    ray = np.linalg.solve(np.asarray(K, float), np.array([u, v, 1.0]))
    return (np.asarray(c2w, float) @ np.append(ray * depth, 1.0))[:3]


def ray(u, v, K, c2w):
    """Origin and unit direction of the ray through pixel (u, v)."""
    c2w = np.asarray(c2w, float)
    d = c2w[:3, :3] @ np.linalg.solve(np.asarray(K, float), np.array([u, v, 1.0]))
    return c2w[:3, 3], d / np.linalg.norm(d)


def box_depth(depth, box, width, height, shrink=0.4):
    """Median valid depth in the middle of a box (pixel box in a width x height image; depth map of any size)."""
    if depth is None:
        return None
    dh, dw = depth.shape[:2]
    x0, y0, x1, y1 = box
    cx, cy, hw, hh = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) * shrink / 2, (y1 - y0) * shrink / 2
    sx, sy = dw / width, dh / height
    i0, i1 = int(max(0, (cy - hh) * sy)), int(min(dh, (cy + hh) * sy + 1))
    j0, j1 = int(max(0, (cx - hw) * sx)), int(min(dw, (cx + hw) * sx + 1))
    patch = np.asarray(depth[i0:i1, j0:j1], np.float32)
    patch = patch[np.isfinite(patch) & (patch > 0)]
    return float(np.median(patch)) if patch.size >= 4 else None


def group(detections, min_views):
    """Detections of each class grouped in 3D (strongest first, within the class's merge radius); groups seen in at
    least `min_views` different frames."""
    groups = []
    for cls in sorted({d.cls for d in detections}):
        radius = VOCABULARY[cls][2]
        mine = []
        for det in sorted((d for d in detections if d.cls == cls), key=lambda d: -d.score):
            reach = lambda g: max(radius, min(3.0, 0.5 * max(g.size, det.size)))  # noqa: E731
            near = [g for g in mine if np.linalg.norm(g.position - det.point) <= reach(g)]
            if near:
                g = min(near, key=lambda g: np.linalg.norm(g.position - det.point))
                g.points.append(det.point); g.frames.add(det.frame); g.scores.append(det.score)
                g.sizes.append(det.size); g.first = min(g.first, det.frame)
                g.observations.append(det)
            else:
                mine.append(Group(cls, [det.point], {det.frame}, [det.score], det.frame, det, [det.size], [det]))
        merged = True
        while merged:  # groups that started apart can end up within reach of each other as their medians move
            merged = False
            for a in range(len(mine)):
                for b in range(a + 1, len(mine)):
                    ga, gb = mine[a], mine[b]
                    if np.linalg.norm(ga.position - gb.position) <= max(radius, min(3.0, 0.5 * max(ga.size, gb.size))):
                        ga.points += gb.points; ga.frames |= gb.frames; ga.scores += gb.scores; ga.sizes += gb.sizes
                        ga.observations += gb.observations
                        ga.first = min(ga.first, gb.first)
                        ga.best = ga.best if ga.best.score >= gb.best.score else gb.best
                        del mine[b]
                        merged = True
                        break
                if merged:
                    break
        if mine:
            best = max(len(g.frames) for g in mine)
            groups += [g for g in mine if len(g.frames) >= max(min_views, RELATIVE_SUPPORT * best)]
    return groups


def publication_issue(g, groups):
    """A detector cluster is a suggestion. Be more conservative with public pins.

    Keep short glimpses of route landmarks. A distinctive fixture like a lectern
    repeated all across a single room is often a bank of seats or desks. Look at
    the original groups *before* the support cut, and don't count other rooms
    at the opposite end of a building.
    """
    if VOCABULARY[g.cls][1] in {"desk", "info", "utility", "display"} and len(g.frames) < 12:
        local = sum(other.cls == g.cls and np.linalg.norm(other.position - g.position) <= 12
                    for other in groups)
        if local > ROWS_LIMIT:
            return "repeated nearby"
    category = VOCABULARY[g.cls][1]
    needed = 4 if category in {"entrance", "stairs", "safety", "washroom"} else 6
    if len(g.frames) < needed:
        return "few sightings"
    return None


def choose(groups, max_places):
    """Leave out crowded row classes, merge same-kind places in one spot, keep the best `max_places`."""
    counts = {}
    for g in groups:
        counts[g.cls] = counts.get(g.cls, 0) + 1
    kept = [g for g in groups if VOCABULARY[g.cls][1] is not None
            and not (VOCABULARY[g.cls][4] and counts[g.cls] > ROWS_LIMIT)
            and not publication_issue(g, groups)]
    kept.sort(key=lambda g: (-len(g.frames), -g.score))
    chosen = []
    for g in kept:
        category = VOCABULARY[g.cls][1]
        if any(VOCABULARY[c.cls][1] == category and np.linalg.norm(c.position - g.position) < SAME_SPOT for c in chosen):
            continue
        # a weak find sitting on a much better seen object of another kind is a part of it (11 Dec: the edge of a
        # table tennis table seen in 181 frames came out as a "Bench" seen in 4)
        if any(len(c.frames) >= 3 * len(g.frames) and np.linalg.norm(c.position - g.position) < max(SAME_SPOT, 0.5 * c.size)
               for c in chosen):
            continue
        chosen.append(g)
    chosen = chosen[:max_places]
    return sorted(chosen, key=lambda g: (np.mean(sorted(g.frames)), g.first))  # walk order: "Door 1" is passed first


def slugify(name, taken):
    base = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:48] or "place"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    taken.add(slug)
    return slug


def to_venue(groups, title):
    """A venue document (viewer/src/venue.js) holding the chosen groups as points of interest."""
    per_class = {}
    for g in groups:
        per_class[g.cls] = per_class.get(g.cls, 0) + 1
    seen, taken, pois = {}, set(), []
    for g in groups:
        label, category, _, phrases, _ = VOCABULARY[g.cls]
        seen[g.cls] = seen.get(g.cls, 0) + 1
        name = f"{label} {seen[g.cls]}" if per_class[g.cls] > 1 else label
        aliases = sorted({re.sub(r"^(a|an) ", "", p) for p in phrases} - {label.lower()})[:8]
        pois.append({"id": slugify(name, taken), "name": name, "category": category, "level": "L1",
                     "aliases": aliases, "position": [round(float(x), 4) for x in g.position],
                     "description": f"Found automatically: seen in {len(g.frames)} frames of the video."})
    return {"version": 1, "type": "namma-venue", "coordinateSpace": "raw-ply-v1", "name": title,
            "levels": [{"id": "L1", "name": "Ground floor"}], "zones": [], "pois": pois, "synonyms": {}}


class Detector:
    """OWLv2 on the GPU (or CPU): frames in, (class, score, box) out."""

    def __init__(self, model=MODEL, device=None):
        import torch
        from transformers import Owlv2ForObjectDetection, Owlv2Processor
        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.processor = Owlv2Processor.from_pretrained(model)
        self.model = Owlv2ForObjectDetection.from_pretrained(model).to(self.device).eval()
        self.phrases, self.classes = [], []
        for cls, (_, _, _, phrases, _) in VOCABULARY.items():
            self.phrases += phrases
            self.classes += [cls] * len(phrases)

    def __call__(self, rgb, threshold):
        """rgb: [H, W, 3] uint8. Returns [(class, score, [x0, y0, x1, y1])] in its pixels, one box per class and
        object (overlapping boxes of one class keep the strongest).

        Every box is scored against every phrase; a class's score is its best phrase. A box goes to its best class,
        but not when a distractor scores nearly as well on it (11 Dec: ceiling fans scored 0.6 as "a projector" and
        almost as much as "a ceiling fan"; a real projector stood well clear of the fan phrase)."""
        torch = self.torch
        h, w = rgb.shape[:2]
        inputs = self.processor(text=[self.phrases], images=rgb, return_tensors="pt").to(self.device)
        with torch.no_grad():
            outputs = self.model(**inputs)
        probs = torch.sigmoid(outputs.logits[0].float()).cpu().numpy()       # [boxes, phrases]
        cxcywh = outputs.pred_boxes[0].float().cpu().numpy()                # [boxes, 4], 0-1 of the padded square
        side = max(h, w)  # OWLv2 pads the image to a square at the bottom right
        names = list(VOCABULARY)
        column = {cls: [k for k, c in enumerate(self.classes) if c == cls] for cls in names}
        per_class = np.stack([probs[:, column[cls]].max(axis=1) for cls in names], axis=1)  # [boxes, classes]
        distractor = np.array([VOCABULARY[cls][1] is None for cls in names])
        found = []
        for b in np.nonzero(per_class.max(axis=1) >= threshold)[0]:
            best = int(per_class[b].argmax())
            score = float(per_class[b, best])
            if distractor[best] or per_class[b, distractor].max() >= AMBIGUOUS * score:
                continue
            cx, cy, bw, bh = cxcywh[b] * side
            x0, y0, x1, y1 = max(0.0, cx - bw / 2), max(0.0, cy - bh / 2), min(float(w), cx + bw / 2), min(float(h), cy + bh / 2)
            if x1 - x0 < 8 or y1 - y0 < 8:
                continue
            found.append((names[best], score, [float(x0), float(y0), float(x1), float(y1)]))
        return suppress(found)


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def suppress(found, overlap=0.5):
    """Per class, drop boxes overlapping a stronger one (several phrases of one class find the same object)."""
    kept = []
    for cls, score, box in sorted(found, key=lambda f: -f[1]):
        if not any(k[0] == cls and iou(k[2], box) > overlap for k in kept):
            kept.append((cls, score, box))
    return kept


def run(ws, cfg, detector=None, frames=None, mesh_ray=None, rendered=None, verifier=None):
    """The places stage. Returns (metrics, outputs); never raises for a detection problem."""
    pc = cfg.places
    out = ws.root / "places"
    out.mkdir(parents=True, exist_ok=True)
    venue_path, detail_path = out / "venue.json", out / "detections.json"
    (out / "review.json").write_text("[]")
    title = ws.job.get("title") or ws.job.get("job_id", "Namma Space")
    started = time.time()
    if not pc.enabled:
        venue_path.write_text(json.dumps(to_venue([], title), indent=1))
        return {"enabled": False, "places": 0}, [venue_path]
    try:
        if frames is None:
            from namma import trainer as T
            frames, _, _ = T.load_dataset(ws, with_priors=True)
        if mesh_ray is None:
            mesh_ray = _mesh_ray(ws)
        if rendered is None:
            rendered = _rendered_depth(ws)
        picks = np.unique(np.linspace(0, len(frames) - 1, min(pc.max_views, len(frames))).round().astype(int)) \
            if frames else np.zeros(0, int)
        ws.status(stage="places", message="Loading the object detector", progress=None)
        detector = detector or Detector(pc.model)
        detections, boxes = [], 0
        for k, i in enumerate(picks):
            frame = frames[i]
            ws.status(stage="places", message=f"Looking for places {k + 1}/{len(picks)}", progress=k / max(len(picks), 1))
            rgb = frame.image.numpy() if hasattr(frame.image, "numpy") else np.asarray(frame.image)
            found = detector(rgb, pc.threshold)
            boxes += len(found)
            depth = frame.depth if frame.has_depth else None
            depth = depth.float().numpy() if hasattr(depth, "float") else depth
            if depth is None and rendered is not None and found:
                # 11 Dec: a restored job had no depth priors (MoGe could not be downloaded), and rays on the collision
                # mesh pass through chairs and bins to the wall behind; the trained splats' own depth puts the place on
                # the surface the visitor sees
                try:
                    depth = rendered(frame)
                except Exception as error:
                    ws.log(f"WARNING places: rendering depth failed ({type(error).__name__}: {error}); using the mesh")
                    rendered = None
            K, c2w = np.asarray(frame.K, float), np.asarray(frame.c2w, float)
            margin = 0.01 * max(frame.width, frame.height)
            for cls, score, box in found:
                if score < STRICT.get(cls, 0.0):
                    continue
                # cut off at the left or right edge: its centre is not the object's centre (a door seen as a sliver).
                # Top and bottom cuts are kept: doors are tall, and their centre still lies on the door.
                if box[0] < margin or box[2] > frame.width - margin:
                    continue
                u, v = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                z = box_depth(depth, box, frame.width, frame.height)
                if z is not None:
                    point = lift(u, v, K, c2w, z)
                    distance = z
                else:
                    try:
                        hit = mesh_ray(*ray(u, v, K, c2w)) if mesh_ray else None
                    except Exception as error:  # one bad ray must not lose the others
                        ws.log(f"WARNING places: collision-mesh ray failed ({type(error).__name__}: {error})")
                        mesh_ray, hit = None, None
                    if hit is None:
                        continue
                    point = np.asarray(hit, float)
                    distance = float(np.linalg.norm(point - c2w[:3, 3]))
                if np.linalg.norm(point - c2w[:3, 3]) > pc.max_distance:
                    continue
                detections.append(Detection(cls, score, int(i), point, box, (box[2] - box[0]) * distance / K[0, 0]))
        groups = group(detections, pc.min_views)
        chosen = choose(groups, pc.max_places)
        reasons, evidence, warnings = {}, {}, []
        # Release OWLv2 before loading a separate image classifier. Only candidate
        # pins need verification. No second pass through the entire recording.
        del detector
        if chosen and verifier is not False:
            try:
                from namma.place_check import Verifier, review as verify_names
                ws.status(stage="places", message="Checking place names against close views", progress=None)
                chosen, reasons, evidence = verify_names(chosen, frames, verifier or Verifier())
            except Exception as error:
                ws.log(f"WARNING places: verification failed ({type(error).__name__})")
                reasons = {id(g): "verification unavailable" for g in chosen}
                chosen = []
                warnings.append("Place names could not be checked. Suggestions are in places/review.json.")
        # Local review only. Never copy uncertain labels to the website or its search index.
        review = [{"class": g.cls, "reason": issue, "frames": len(g.frames),
                   "position": g.position.tolist(), "best_frame": frames[g.best.frame].name,
                   "best_box": [round(x) for x in g.best.box], "checks": evidence.get(id(g), [])}
                  for g in groups if (issue := reasons.get(id(g)) or publication_issue(g, groups))]
        (out / "review.json").write_text(json.dumps(review, indent=1))
        venue = to_venue(chosen, title)
        venue_path.write_text(json.dumps(venue, indent=1))
        detail_path.write_text(json.dumps([{"name": p["name"], "class": g.cls, "frames": len(g.frames),
                                              "score": round(g.score, 3), "best_frame": frames[g.best.frame].name,
                                              "checks": evidence.get(id(g), []),
                                            "best_box": [round(x) for x in g.best.box]}
                                           for p, g in zip(venue["pois"], chosen)], indent=1))
        found_classes = {}
        for p in venue["pois"]:
            found_classes[p["category"]] = found_classes.get(p["category"], 0) + 1
        ws.log(f"places: {len(picks)} frames, {boxes} boxes, {len(detections)} placed in 3D, {len(groups)} seen in "
               f">= {pc.min_views} frames, {len(chosen)} places: " + ", ".join(p["name"] for p in venue["pois"]))
        return {"enabled": True, "frames": int(len(picks)), "boxes": boxes, "detections": len(detections),
                "groups": len(groups), "places": len(chosen), "by_kind": found_classes, "review": len(review),
                "seconds": round(time.time() - started, 1), **({"warnings": warnings} if warnings else {})}, [venue_path, detail_path]
    except Exception as error:  # a website without automatic places is still a website
        ws.log(f"WARNING places: automatic places failed ({type(error).__name__}: {error}); none added")
        venue_path.write_text(json.dumps(to_venue([], title), indent=1))
        return {"enabled": True, "places": 0, "error": f"{type(error).__name__}: {error}"[:500],
                "warnings": ["Places could not be found automatically; tag them in the editor."]}, [venue_path]


def ray_hit_numpy(vertices, faces, origin, direction):
    """Nearest hit of one ray on a triangle mesh (Moller-Trumbore over every triangle at once), or None."""
    v0, v1, v2 = vertices[faces[:, 0]], vertices[faces[:, 1]], vertices[faces[:, 2]]
    e1, e2 = v1 - v0, v2 - v0
    p = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, p)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    s = origin - v0
    u = np.einsum("ij,ij->i", s, p) * inv
    q = np.cross(s, e1)
    v = (q @ direction) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6)
    if not hit.any():
        return None
    return origin + direction * float(t[hit].min())


def _rendered_depth(ws, long_side=960, min_alpha=0.5):
    """frame -> z-depth map [h, w] rendered from the trained splats (0 where they are too faint), or None when the model
    or the GPU renderer is not there."""
    try:
        import torch
        from namma import trainer as T
        from namma.mesh import load_splats, scaled
        if not torch.cuda.is_available() or not (ws.train / "final.pt").exists():
            return None
        splats, sh_degree = load_splats(ws, "cuda")
    except Exception:
        return None

    def depth(frame):
        small = scaled(frame, long_side)
        with torch.no_grad():
            renders, alphas, _ = T.render(splats, small, sh_degree, "cuda")
        z = renders[0, ..., 3].float().cpu().numpy()
        return np.where(alphas[0, ..., 0].float().cpu().numpy() > min_alpha, z, 0.0)
    return depth


def _mesh_ray(ws):
    """First hit of a ray on the collision mesh (mesh/room.glb), or None; None when the mesh cannot be read.
    Open3D's raycaster when it is there (the GPU environment has it), plain numpy otherwise. (11 Dec: trimesh's own
    ray casting needs rtree, which the environment does not have.)"""
    try:
        import trimesh
        mesh = trimesh.load(ws.root / "mesh" / "room.glb", force="mesh")
        vertices, faces = np.asarray(mesh.vertices, np.float64), np.asarray(mesh.faces, np.int64)
    except Exception:
        return None
    if not len(faces):
        return None
    try:
        import open3d as o3d
        scene = o3d.t.geometry.RaycastingScene()
        scene.add_triangles(o3d.core.Tensor(vertices.astype(np.float32)), o3d.core.Tensor(faces.astype(np.uint32)))

        def cast(origin, direction):
            rays = o3d.core.Tensor(np.concatenate([origin, direction])[None].astype(np.float32))
            t = float(scene.cast_rays(rays)["t_hit"].numpy()[0])
            return origin + direction * t if np.isfinite(t) else None
        return cast
    except Exception:
        return lambda origin, direction: ray_hit_numpy(vertices, faces, np.asarray(origin, float), np.asarray(direction, float))
