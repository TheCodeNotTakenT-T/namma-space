"""A video too large for the machine is refused before it is copied, with advice a user can act on (no GPU, no Drive):

    python tests/test_video_size_guard.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from namma import driver  # noqa: E402


class FS:
    def __init__(self, sizes):
        self.sizes, self.opened = sizes, []

    def info(self, path):
        return {"size": self.sizes[path]}


def main():
    driver.check_video_sizes({"01_Hall.mp4": 2_200_000_000, "02_kitchen.mp4": 2_700_000_000})  # the house: fine
    try:
        driver.check_video_sizes({"01_lobby.mp4": 1_000_000_000, "Copy of Auditorium.mp4": 5_154_648_275})
    except RuntimeError as error:
        text = str(error)
        assert "Copy of Auditorium.mp4 (5.2 GB)" in text and "01_lobby" not in text and "1080p" in text, text
    else:
        raise AssertionError("a 5.2 GB video must be refused")

    # _fetch asks Drive for the sizes first and copies nothing when one is too large
    fs = FS({"Auditorium/Copy of Auditorium.mp4": 5_154_648_275})
    real_fs, real_fetch = driver.backup.drive_fs, driver.backup.fetch_video
    copied = []
    driver.backup.drive_fs = lambda spec: (fs, "")
    driver.backup.fetch_video = lambda *a, **k: copied.append(a)
    try:
        driver._fetch(Path("."), ["Auditorium/Copy of Auditorium.mp4"], "drive")
    except RuntimeError:
        pass
    else:
        raise AssertionError("_fetch must refuse")
    finally:
        driver.backup.drive_fs, driver.backup.fetch_video = real_fs, real_fetch
    assert not copied, "nothing may be copied"
    print("video size guard: OK")


if __name__ == "__main__":
    main()
