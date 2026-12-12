"""Prepare the public classroom regression clip for the optional Android JVM replay.

From capture-app/ run this script with Python and OpenCV, then run
gradlew :app:testDebugUnitTest --tests '*.ClassroomReplayTest'
"""

from pathlib import Path

import cv2


def main():
    root = Path(__file__).resolve().parents[1]
    clip = root.parent / "tests" / "sample" / "classroom_30s.mp4"
    out = root / "build" / "replay" / "classroom.y"
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(1)
    video = cv2.VideoCapture(str(clip))
    fps = video.get(cv2.CAP_PROP_FPS)
    if fps < 10:
        raise RuntimeError(f"Cannot sample {clip.name} at 10 Hz")
    count = 0
    i = 0
    with out.open("wb") as raw:
        while count < 300 and video.grab():
            if i == round(count * fps / 10):
                ok, bgr = video.retrieve()
                if not ok:
                    raise RuntimeError(f"Cannot read frame {i}")
                frame = cv2.resize(bgr, (480, 270), interpolation=cv2.INTER_AREA)
                raw.write(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).tobytes())
                count += 1
            i += 1
    video.release()
    if count < 300:
        raise RuntimeError(f"Expected 300 classroom frames, decoded {count}")
    print(f"Prepared {count} luma frames from {clip.name} for ClassroomReplayTest")


if __name__ == "__main__":
    main()
