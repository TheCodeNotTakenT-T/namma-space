"""Studio checks using local job records only. Run with python tests/test_studio.py."""
import ast
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from namma import studio
from namma.config import Config
from namma.workspace import write_json


class StudioTest(unittest.TestCase):
    @patch("namma.studio.session.running", return_value=False)
    def test_smoke_failure_explains_the_sample_and_offers_both_buttons(self, _running):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            job, smoke = root / "room", root / "room-smoke"
            cause = "RuntimeError: TSDF fusion produced an empty mesh <detail>"
            write_json(smoke / "status.json", {"state": "failed", "stage": "mesh", "error": cause})
            driver = {"job": str(job), "smoke_job": str(smoke), "state": "failed",
                      "error": "RuntimeError: Smoke test failed, full run not started: " + cause}
            status = root / "driver_status.json"
            write_json(status, driver)
            view = studio.build_view(root)
            html = studio.route(view, "STOP", "RETRY", "KEEP", "BYPASS")
            self.assertEqual(view["active"], "check")
            self.assertIn("3D surfaces", html)
            self.assertIn("first 20 seconds", html)
            self.assertIn("RETRY", html)
            self.assertIn("BYPASS", html)
            self.assertNotIn("STOP", html)
            self.assertNotIn("KEEP", html)
            self.assertNotIn("<detail>", html)
            self.assertIn("&lt;detail&gt;", html)
            # A failed sample can remain on disk throughout a later full run.
            for state in ("running", "stopped", "failed", "finished"):
                write_json(status, {**driver, "state": state, "error": "Reconstruction failed: " + cause,
                                    "step": "building the space"})
                view = studio.build_view(root)
                self.assertNotIn("BYPASS", studio.route(view, "STOP", "RETRY", "KEEP", "BYPASS"))
                self.assertEqual(view["stations"][1]["note"], "skipped")

    def test_notebook_retries_normally_unless_build_anyway_is_clicked(self):
        # Execute the real click handler without starting the notebook, a login or a driver.
        path = Path(__file__).resolve().parents[1] / "notebooks" / "namma_space.py"
        cell, = [node for node in ast.parse(path.read_text(encoding="utf-8")).body
                 if isinstance(node, ast.FunctionDef) and "build_anyway" in [a.arg for a in node.args.args]
                 and "start_driver" in [a.arg for a in node.args.args]]
        cell.decorator_list = []
        scope = {}
        exec(compile(ast.Module([cell], type_ignores=[]), str(path), "exec"), scope)
        for action, failed, running, expected in [
            ("carry_on", True, False, ["--resume"]),
            ("build_anyway", True, False, ["--resume", "--skip-smoke"]),
            ("build_anyway", False, False, None),
            ("build_anyway", True, True, None),
        ]:
            with self.subTest(action=action, failed=failed, running=running):
                args = {a.arg: Mock() for a in cell.args.args}
                for key in ("carry_on", "build_anyway", "stop", "keep"):
                    args[key] = SimpleNamespace(value=key == action)
                args["session"].running.return_value = running
                args["studio"].build_view.return_value = {"smoke_failure": failed}
                args["publish"].usable_token.return_value = ""
                scope["_"](**args)
                args["mo"].stop.assert_called_once_with(False)
                if expected:
                    args["start_driver"].assert_called_once_with(expected, "")
                else:
                    args["start_driver"].assert_not_called()

    def test_split_guidance_follows_the_running_engine(self):
        cfg = Config()
        def text():
            return studio.build_head("Build", "", "", "", "")
        self.assertIn(f"{cfg.train.part_frames:,} registered frames", text())
        self.assertIn(f"{cfg.train.part_min_extent:g} m", text())
        self.assertNotIn("700 frames", text())
        with patch("namma.studio.Config", return_value=cfg):
            cfg.train.part_frames = 1234
            self.assertIn("1,234 registered frames", text())
            cfg.train.part_frames = 0
            self.assertNotIn("train in parts", text())

    @patch("namma.studio.driver.MAX_VIDEO_BYTES", 4_000_000_000)
    def test_size_warning_at_discovery(self):
        files = [{"name": "ok", "bytes": 4_000_000_000}, {"name": "<big>", "bytes": 4_000_000_001}]
        html = studio.footage("", "", files, ["tick1", "tick2"], "", None)
        self.assertEqual(html.count("Over the 4 GB limit"), 1)
        self.assertLess(html.index("&lt;big&gt;"), html.index("Over the 4 GB limit"))
        self.assertTrue(studio.selection_problem(files, [True, True]))
        self.assertTrue(studio.selection_problem(files, [False, False]))
        self.assertFalse(studio.selection_problem(files, [True, False]))
        with patch("namma.studio.driver.MAX_VIDEO_BYTES", 5_000_000_000):
            self.assertFalse(studio.selection_problem(files, [True, True]))
            self.assertNotIn("limit per video", studio.walk(files, ["", ""]))

    @patch("namma.studio.session.running", return_value=False)
    def test_result_distinguishes_camera_maps_from_walkable_floors(self, _running):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            job = root / "demo"
            write_json(root / "driver_status.json", {"state": "finished", "job": str(job)})
            floor = {"walkableSquareMetres": 42, "scaleSource": "camera height"}
            cases = [
                ({"walking": floor, "ar_views": 90}, "90 reference views"),
                ({"walking": floor, "ar_views": 0}, "Manual AR only"),
                ({"walking": floor}, "No AR map recorded"),
                ({"walking": None, "ar_views": 0}, "Free flight only"),
            ]
            for metrics, expected in cases:
                with self.subTest(expected=expected):
                    write_json(job / "stages" / "site.json", {"metrics": metrics})
                    result = studio.result(studio.build_view(root), 1_000_000, "<button>Download</button>")
                    summary, _ = result.split("<details", 1)
                    self.assertIn(expected, summary)
                    if metrics["walking"]:
                        self.assertLess(summary.index("Download"), summary.index(expected))
                    self.assertEqual("AR map included" in summary, metrics.get("ar_views") == 90)
                    if not metrics["walking"]:
                        self.assertNotIn("AR", summary)

    @patch("namma.studio.session.running", return_value=True)
    def test_completed_metrics_survive_default_changes_but_are_hidden_during_rebuild(self, _running):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            job = root / "demo"
            write_json(job / "job.json", {"config": Config().to_dict()})
            write_json(job / "stages" / "train.json", {
                "settings": "previous", "metrics": {"psnr": 23.28, "ssim": .876, "gaussians": 6320}})
            write_json(job / "stages" / "site.json", {"settings": "previous", "metrics": {"walking": None}})
            status = root / "driver_status.json"
            write_json(status, {"state": "finished", "job": str(job)})
            result = studio.result(studio.build_view(root), 1000000)
            for expected in ("23.3 dB", "0.876", "6,320", "Free flight only"):
                self.assertIn(expected, result)
            write_json(status, {"state": "running", "job": str(job)})
            view = studio.build_view(root)
            self.assertEqual(view["state"], "running")
            self.assertNotIn("23.3 dB", studio.route(view))

    def test_missing_metrics_are_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_json(root / "driver_status.json", {"state": "finished", "job": str(root / "demo")})
            result = studio.result(studio.build_view(root), 1000000)
        self.assertNotIn("0.0 dB", result)
        self.assertNotIn("0.00 M", result)
        self.assertNotIn("Free flight", result)


if __name__ == "__main__":
    unittest.main()
