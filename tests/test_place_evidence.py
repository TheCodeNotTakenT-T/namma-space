"""Support-count replay, independent of OWLv2 and CUDA. PYTHONPATH=. python tests/test_place_evidence.py"""
import numpy as np

from namma.places import Group, choose, publication_issue


def candidate(cls, n, x=0):
    return Group(cls, [np.array([x, 0., 0.])], set(range(n)), [0.7], 0, None)


def test_publication():
    # Counts from the three published venues. Retest the final support decision,
    # not detector precision. The five candidate lecterns fit inside one 12 m span.
    church = [candidate("podium", n, i * 2) for i, n in enumerate([4, 7, 8, 3, 11])]
    church.extend([candidate("table-tennis", 3, 24), candidate("door", 5, 30),
                   candidate("door", 6, 34), candidate("notice-board", 9, 40)])
    assert sorted(g.cls for g in choose(church, 40)) == ["door", "door", "notice-board"]
    for cls, count in [("table-tennis", 123), ("door", 4), ("projector", 8), ("podium", 6)]:
        g = candidate(cls, count)
        assert choose([g], 40) == [g]
    spread = [candidate("podium", 8, i * 20) for i in range(6)]
    assert len(choose(spread, 40)) == 6
    assert not publication_issue(candidate("podium", 30), church)


if __name__ == "__main__":
    test_publication()
    print("Public pin checks passed")
