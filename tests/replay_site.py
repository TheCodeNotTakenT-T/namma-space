"""Test only: attach the opening render and replay the new pin filter on an old site's published automatic counts."""
import json
from pathlib import Path
import re
import sys

import cv2
import numpy as np

from namma.opening import write_preview
from namma.places import Group, VOCABULARY, publication_issue
from namma.site import add_opening
from namma.workspace import write_json


def replay(d, site):
    ratings = json.loads((d / 'ratings.json').read_text())
    pose = json.loads((d / 'views.json').read_text())[ratings['selected']]
    bgr = cv2.imread(str(d / "after.png"))
    write_preview(d, pose, bgr[:, :, ::-1].astype(np.float32) / 255)
    add_opening(site, d)
    venue_path = site / "scene/venue.json"
    venue = json.loads(venue_path.read_text())
    groups = {}
    labels = {v[0]: k for k, v in VOCABULARY.items()}
    for i, p in enumerate(venue["pois"]):
        cls = labels.get(re.sub(r' [0-9]+$', '', p["name"]))
        count = re.fullmatch(r'Found automatically: seen in ([0-9]+) frames of the video\.', p.get("description", ""))
        if cls and count:
            groups[p["id"]] = Group(cls, [np.array(p["position"])], set(range(int(count[1]))), [], i, None)
    venue["pois"] = [p for p in venue["pois"] if p["id"] not in groups
                     or not publication_issue(groups[p["id"]], groups.values())]
    write_json(venue_path, venue)
    print(d, [p['name'] for p in venue['pois']], (site / "scene/opening.jpg").stat().st_size)


if __name__ == "__main__":
    replay(Path(sys.argv[1]), Path(sys.argv[2]))
