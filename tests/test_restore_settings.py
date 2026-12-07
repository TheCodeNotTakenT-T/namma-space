"""Restoring a job from Drive brings back only what was made with the job's current settings.

    python tests/test_restore_settings.py

The case from 7 Dec: the church was built once (old settings: every stage on Drive), then built again with new
settings, and that build stopped after its training had saved a checkpoint. The next session must bring back the
keyframes and cameras (same settings) and the new checkpoint, and leave the old depth, training and website on
Drive: an old training receipt hid the checkpoint, so all 57,000 steps would have run again. A plain folder stands
in for Google Drive (fsspec's local filesystem). Needs fsspec and nothing else; runs in a second.
"""
import hashlib
import io
import json
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from namma import backup  # noqa: E402
from namma.config import Config  # noqa: E402
from namma.pipeline import SECTIONS  # noqa: E402
from namma.workspace import Workspace, write_json  # noqa: E402


def entry(drive, seq, stage, files, receipt=None, meta=None):
    """One verified Drive entry as namma.backup's uploader leaves it."""
    folder = drive / f"{seq:06d}-{stage}-abcdef"
    folder.mkdir(parents=True)
    listed = []
    for name, data in files.items():
        (folder / name).write_bytes(data)
        listed.append({"name": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    write_json(folder / "MANIFEST.json", {"job": "space", "stage": stage, "seq": seq, "meta": meta or {},
                                          "receipt": receipt, "files": listed})
    write_json(folder / "VERIFIED.json", {"ok": True})


def tar_of(rel, data):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo(rel)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def main():
    old, new = Config(), Config()
    old.train.max_steps = 30_000  # the earlier build: other training settings, same frames and cameras
    now = {s: new.stage_hash(*SECTIONS[s]) for s in SECTIONS}
    before = {s: old.stage_hash(*SECTIONS[s]) for s in SECTIONS}
    assert now["sfm"] == before["sfm"] and now["train"] != before["train"]

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        drive = tmp / "drive" / "space"
        receipt = lambda stage, settings: {"stage": stage, "settings": settings, "outputs": [], "metrics": {}}  # noqa: E731
        entry(drive, 1, "frames", {"frames.tar": tar_of("frames/images/a.jpg", b"jpeg")}, receipt("frames", now["frames"]))
        entry(drive, 2, "sfm", {"sfm.tar": tar_of("sfm/sparse/cameras.bin", b"cams")}, receipt("sfm", now["sfm"]))
        entry(drive, 3, "train", {"final.ply": b"old model"}, receipt("train", before["train"]))
        entry(drive, 4, "site", {"site.tar": tar_of("site/index.html", b"old site")},
              receipt("site", before["site"] + "-viewer01"))
        entry(drive, 5, "published", {"publish.json": b'{"url": "https://space.pages.dev"}'})
        entry(drive, 6, "checkpoint", {"step_055000.pt": b"new training"}, meta={"step": 55000, "settings": now["train"]})
        entry(drive, 7, "checkpoint", {"step_060000.pt": b"other training"}, meta={"step": 60000, "settings": "0" * 16})

        job = tmp / "jobs" / "space"
        write_json(job / "job.json", {"job_id": "space", "config": new.to_dict()})
        ws = Workspace(job)
        restored = backup.restore(job, "space", f"local:{tmp / 'drive'}")["restored"]
        assert restored == ["frames", "sfm", "publish.json", "checkpoint step 55000"], restored
        assert (job / "frames" / "images" / "a.jpg").exists() and (job / "sfm" / "sparse" / "cameras.bin").exists()
        assert ws.receipt("train") is None and ws.receipt("site") is None, "an old receipt came back"
        assert not (job / "site").exists() and not (job / "train" / "final.ply").exists(), "old outputs came back"
        assert (job / "train" / "ckpt" / "step_055000.pt").read_bytes() == b"new training"
        assert not (job / "train" / "ckpt" / "step_060000.pt").exists(), "another training's checkpoint came back"
        assert json.loads((job / "publish.json").read_text())["url"] == "https://space.pages.dev"
        print("restore: same-settings stages and checkpoint back; old training and website left on Drive")

        # A job without job.json yet (nothing to compare with) restores everything, as before.
        bare = tmp / "jobs" / "bare"
        restored = backup.restore(bare, "space", f"local:{tmp / 'drive'}")["restored"]
        assert restored[:3] == ["frames", "sfm", "train"] and "site" in restored, restored
        print("restore: without settings to compare, everything verified comes back")
    print("restore settings: all checks pass")


if __name__ == "__main__":
    main()
