"""PYTHONPATH=. python tests/test_opening.py"""
import numpy as np

from namma.opening import camera, measure


def test_opening():
    view = camera({"up": [0., -1., 0.], "forward": [0., 0., 1.], "position": [2., 1., 0.]})
    np.testing.assert_allclose(view.c2w[:3, :3].numpy(), np.eye(3))
    np.testing.assert_allclose(view.c2w[:3, 3].numpy(), [2., 1., 0.])
    pixels = np.ones((270, 480, 4), np.float32)
    alpha = np.ones((270, 480), np.float32)
    pixels[:, :, 3] = 4
    blank = measure(pixels, alpha, 1)
    pixels[:, ::8, :3] = .1
    textured = measure(pixels, alpha, 1)
    assert textured["score"] > blank["score"]
    # A sharp obstacle very close to the eye or a void should not look like good detail.
    assert measure(pixels, alpha, .2)["score"] == 0
    alpha[:, :] = .1
    assert measure(pixels, alpha, 1)["score"] == 0


if __name__ == "__main__":
    test_opening()
    print("Opening checks passed")
