"""The website stage rebuilds the web viewer when the code changed since it was built (namma.site.ensure_viewer).
10 Dec: a rebuilt space was published with a viewer built before the eye-height range changed, and the live site refused
its own walking setup ("Invalid saved eye height"). No GPU, no Node: the build commands are recorded, not run.

    python tests/test_ensure_viewer.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from namma import site  # noqa: E402


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        sys.exit(1)


class Ws:
    def status(self, **_):
        pass


def main():
    with tempfile.TemporaryDirectory() as tmp:
        viewer = Path(tmp) / "viewer"
        calls = []

        def fake_run(ws, *cmd, stdin=None, cwd=None):
            calls.append(cmd)
            if cmd[:2] == ("npm", "run"):
                (viewer / "dist" / "aholo").mkdir(parents=True, exist_ok=True)
                (viewer / "dist" / "aholo" / "index.html").write_text("<script src=new.js>")
            if cmd[:2] == ("npm", "ci"):
                (viewer / "node_modules").mkdir(parents=True, exist_ok=True)
            return ""

        site.VIEWER, site._run = viewer, fake_run
        source = {"tree": "aaa"}
        site.viewer_source = lambda: source["tree"]

        check(site.ensure_viewer(Ws()) and [c[:2] for c in calls] == [("npm", "ci"), ("npm", "run")],
              "no viewer yet: install and build")
        check((viewer / "dist" / ".namma-source").read_text() == "aaa", "the build is stamped with its source")
        calls.clear()
        check(not site.ensure_viewer(Ws()) and not calls, "same source: nothing rebuilt")
        source["tree"] = "bbb"
        check(site.ensure_viewer(Ws()) and [c[:2] for c in calls] == [("npm", "run")],
              "the viewer code changed: rebuilt (dependencies already installed)")
        check((viewer / "dist" / ".namma-source").read_text() == "bbb", "and stamped again")
        calls.clear()
        source["tree"] = None
        check(not site.ensure_viewer(Ws()) and not calls, "outside git (no source id): the existing build is used")
    print("ALL PASSED")


if __name__ == "__main__":
    main()
