"""Independent of model downloads. PYTHONPATH=. python tests/test_place_check.py"""
from types import SimpleNamespace

import numpy as np

from namma import places as p
from namma.place_check import decision, review


def scene(label, point, box, start=0, count=15):
    return [p.Detection(label, .9, i, np.array(point), box, .4) for i in range(start, start + count)]


def main():
    frames = [SimpleNamespace(c2w=np.eye(4), K=np.array([[80, 0, 60], [0, 80, 60], [0, 0, 1]]),
                              image=np.zeros((120, 120, 3), np.uint8), name=f'{i}.jpg') for i in range(50)]
    center = [42, 38, 78, 82]
    # A very often repeated error cannot win against clear evidence of a picture.
    for cls, other in [('clock', 'picture'), ('podium', 'shelf'), ('water', 'appliance')]:
        groups = p.group(scene(cls, [0, 0, 3], center, count=40), 3)
        assert p.choose(groups, 40)
        kept, why, _ = review(groups, frames, lambda crops: [{cls: 1., other: 3.}] * len(crops))
        assert not kept and len(why) == 1
        good = {cls: 3., other: 1.}
        tied = {cls: 1.1, other: 1.}
        assert decision(cls, [good, good, tied])
        assert not decision(cls, [good, tied, tied])

    def verified(dets):
        groups = p.group(dets, 3)
        assert len(groups) == 2
        return review(groups, frames, lambda crops: [{'water': 4., 'bottle': -1.}] * len(crops))[0]

    a = scene('water', [0, 0, 3], center)
    # One dispenser with inconsistent depth in two sequences.
    assert len(verified(a + scene('water', [0, 0, 4], center, start=18))) == 1
    # Two real dispensers in the same photo, then two separate ones on different walks.
    for first in [0, 16]:
        assert len(verified(a + scene('water', [1.2, 0, 3], [82, 40, 102, 80], first))) == 2
    print('Crop votes, repeated false alarms and duplicate checks passed')


if __name__ == '__main__':
    main()
