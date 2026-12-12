"""Solve the project's classroom clip for camera replay tests, in a fresh output directory."""
import argparse
from pathlib import Path

import cv2
import pycolmap as c

from namma.sfm import level_and_center


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    out = parser.parse_args().output
    images = out / "images"
    images.mkdir(parents=True)
    video = cv2.VideoCapture("tests/sample/classroom_30s.mp4")
    fps = video.get(cv2.CAP_PROP_FPS)
    if not video.isOpened() or fps < 3:
        raise ValueError("Cannot open classroom clip at 3 fps")
    for i in range(90):
        video.set(cv2.CAP_PROP_POS_FRAMES, int(i * fps / 3))
        ok, im = video.read()
        if not ok:
            raise ValueError(f"Missing classroom frame {i}")
        cv2.imwrite(str(images / f"{i:03d}.jpg"), cv2.resize(im, (960, 540), interpolation=cv2.INTER_AREA))
    video.release()

    db = out / "db.db"
    opts = c.FeatureExtractionOptions()
    opts.num_threads = 3
    opts.sift.max_num_features = 3072
    matches = c.FeatureMatchingOptions()
    matches.num_threads = 3
    pairs = c.SequentialPairingOptions()
    pairs.overlap = 6
    pairs.quadratic_overlap = False
    c.extract_features(db, images, camera_mode=c.CameraMode.SINGLE,
                       reader_options=c.ImageReaderOptions(camera_model="PINHOLE"),
                       extraction_options=opts, device=c.Device.cpu)
    c.match_sequential(db, matching_options=matches, pairing_options=pairs, device=c.Device.cpu)
    (out / "global").mkdir()
    models = c.global_mapping(db, images, out / "global")
    rec = max(models.values(), key=lambda r: r.num_reg_images())
    level_and_center(rec)
    print(rec.summary())
    if rec.num_reg_images() != 90:
        raise ValueError("Incomplete reference. Replay needs all 90 poses.")
    (out / "sparse").mkdir()
    rec.write(out / "sparse")


if __name__ == "__main__":
    main()
