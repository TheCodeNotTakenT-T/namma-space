"""Challenge proposed names on several crops, independently of OWLv2.
A competing name only vetoes a pin. It never becomes a new public claim.
"""
import numpy as np

MODEL = "google/siglip-base-patch16-224"

# Include things that are useful to recognise as alternatives, even when they
# are not places to navigate to. A crop of a shelf is not a labelled cupboard.
OTHER = {
    "picture": ["a framed picture", "a painting", "a mirror", "a wall poster"],
    "shelf": ["an open shelf", "a bookcase"],
    "container": ["a plastic bucket", "a water bottle", "a storage container", "a large jar"],
    "appliance": ["a cabinet appliance", "a standing fan", "a washing machine", "a speaker"],
    "surface": ["a blank wall", "a curtain", "a wall decoration", "a wooden panel", "a tiled floor", "a doormat"],
    "furniture": ["a bed", "a side table", "a coffee table", "a stool", "a piano", "a pile of objects"],
    "other": ["a close up of an indistinct object", "a bag", "a lamp", "a plant"],
}


def views(group, frames):
    """First the best original box, then prefer other camera headings.
    Multiple detections in a single photo only ever have one vote.
    """
    pool = {}
    for det in sorted(group.observations, key=lambda d: -d.score):
        pool.setdefault(det.frame, det)

    def direction(det):
        v = np.asarray(frames[det.frame].c2w)[:3, 3] - group.position
        return v / max(np.linalg.norm(v), 1e-8)

    chosen, rays = [], []
    while pool and len(chosen) < 3:
        def rank(det):
            angle = min((np.linalg.norm(direction(det) - ray) for ray in rays), default=0.)
            return det.score * (1 + min(1., 3 * angle))
        best = max(pool.values(), key=rank)
        chosen.append(pool.pop(best.frame))
        rays.append(direction(best))
    return chosen


def crop(frame, det):
    # Slight padding gives the classifier context but keeps the target central.
    image = np.asarray(frame.image)
    x, y, r, b = det.box
    dx, dy = .10 * (r-x), .10 * (b-y)
    return image[max(0, int(y-dy)):int(b+dy+1), max(0, int(x-dx)):int(r+dx+1)].copy()


def duplicate(a, b, frames):
    """Split depth estimates of the same object project back into one another's
    boxes. Two objects visible together with separate boxes are direct counterevidence.
    """
    if a.cls != b.cls:
        return False
    if np.linalg.norm(a.position - b.position) > max(1.5, a.size, b.size):
        return False

    def contains(box, uv):
        x, y, r, bottom = box
        return x < uv[0] < r and y < uv[1] < bottom

    def agrees(source, target):
        votes = {}
        for det in target.observations:
            frame = frames[det.frame]
            pose = np.asarray(frame.c2w)
            point = np.asarray(frame.K) @ (pose[:3, :3].T @ (source.position - pose[:3, 3]))
            hit = point[2] > 0 and contains(det.box, point[:2] / point[2])
            if det.frame in source.frames and not hit:
                return False
            votes[det.frame] = votes.get(det.frame, False) or hit
        return len(votes) >= 3 and sum(votes.values()) >= .75 * len(votes)

    return agrees(a, b) and agrees(b, a)


def decision(cls, votes):
    """Require a majority of crops to prefer this name to any competing object."""
    margins = [s[cls] - max(v for k, v in s.items() if k != cls) for s in votes]
    # Two-to-one odds against even the nearest alternative. These are
    # relative logit differences, not calibrated probabilities of correctness.
    return len(votes) >= 2 and sum(v > np.log(2) for v in margins) > len(votes) / 2


class Verifier:
    def __init__(self, model=MODEL):
        import torch
        from tokenizers import Tokenizer
        from transformers import SiglipImageProcessor, SiglipModel
        from transformers.utils import cached_file
        from namma.places import VOCABULARY

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.processor = SiglipImageProcessor.from_pretrained(model)
        self.model = SiglipModel.from_pretrained(model, use_safetensors=True).to(self.device).eval()
        # The official tokenizer.json includes normalisation and EOS. SigLIP
        # pads to 64 with EOS, including for shorter phrases.
        tokenizer = Tokenizer.from_file(str(cached_file(model, "tokenizer.json")))
        tokenizer.enable_padding(length=64, pad_id=tokenizer.token_to_id("</s>"), pad_token="</s>")
        labels = {k: v[3] for k, v in VOCABULARY.items()}
        labels.update(OTHER)
        labels['cupboard'] = ["a cupboard", "a closed storage cabinet"]
        labels['desk'] = ["a desk", "a work desk"]
        labels['clock'] = ["a wall clock", "a clock face showing the time"]
        labels['water'] = ["a drinking water dispenser with taps", "a drinking water cooler"]
        phrases, self.columns = [], {}
        for key, names in labels.items():
            self.columns[key] = list(range(len(phrases), len(phrases) + len(names)))
            phrases.extend(f"This is a photo of {s}." for s in names)
        ids = torch.tensor([e.ids for e in tokenizer.encode_batch(phrases)], device=self.device)
        with torch.no_grad():
            self.text = torch.nn.functional.normalize(self.model.get_text_features(input_ids=ids), dim=-1)

    def __call__(self, images):
        import torch
        with torch.no_grad():
            inputs = self.processor(images=images, return_tensors="pt").to(self.device)
            visual = torch.nn.functional.normalize(self.model.get_image_features(**inputs), dim=-1)
            logits = (visual @ self.text.T * self.model.logit_scale.exp() + self.model.logit_bias).cpu().numpy()
        return [{k: float(row[ix].max()) for k, ix in self.columns.items()} for row in logits]


def review(candidates, frames, verify):
    """Return eligible groups, rejected reasons and an audit trail for the builder."""
    kept, rejected, evidence = [], {}, {}
    for g in sorted(candidates, key=lambda g: (-len(g.frames), -g.score)):
        shots = views(g, frames)
        votes = verify([crop(frames[d.frame], d) for d in shots])
        evidence[id(g)] = [dict(frame=frames[d.frame].name, best=max(row, key=row.get),
                                margin=round(row[g.cls] - max(v for k, v in row.items() if k != g.cls), 3))
                           for d, row in zip(shots, votes)]
        if not decision(g.cls, votes):
            rejected[id(g)] = "name not confirmed"
        elif any(duplicate(g, other, frames) for other in kept):
            rejected[id(g)] = "same object in other views"
        else:
            kept.append(g)
    return [g for g in candidates if id(g) not in rejected], rejected, evidence
