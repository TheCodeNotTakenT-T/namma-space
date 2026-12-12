"""Test the website handoff with an actual local SfM dataset. No server or upload."""
import argparse
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

from namma.site import add_camera_map, zip_site


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    dataset = parser.parse_args().dataset
    with tempfile.TemporaryDirectory(dir="output") as tmp:
        root = Path(tmp)
        site = root / "site"
        scene = site / "scene"
        scene.mkdir(parents=True)
        manifest = scene / "scene.json"
        manifest.write_text('{"title":"AR packaging test"}')
        views = add_camera_map(dataset, site, root)
        with zipfile.ZipFile(zip_site(SimpleNamespace(root=root))) as archive:
            assert set(archive.namelist()) == {"scene/scene.json", "scene/ar.json"}
            saved = json.loads(archive.read("scene/scene.json"))
            assert saved["title"] == "AR packaging test"
            body = archive.read("scene/" + saved["arMap"]["file"])
            assert hashlib.sha256(body).hexdigest() == saved["arMap"]["sha256"]
            data = json.loads(body)
            assert 0 < len(data["views"]) == views <= 128
            assert all(set(v) == {"position", "rotation", "points", "codes"} for v in data["views"])
            print(views, "views,", len(body), "bytes,", archive.getinfo("scene/ar.json").compress_size, "zipped")
        before = manifest.read_bytes()
        try:
            add_camera_map(root / "missing", site, root)
        except (RuntimeError, ValueError, OSError):
            assert manifest.read_bytes() == before and (scene / "ar.json").read_bytes() == body
        else:
            raise AssertionError("Missing solve should leave the site alone")


if __name__ == "__main__":
    main()
