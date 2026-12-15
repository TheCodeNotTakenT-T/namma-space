"""Cross-check the field app, SOP and capture-check on the same input cases."""
import json
from pathlib import Path
import re
import sys
import tempfile
from unittest.mock import patch
import unittest

import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from namma import capture_check as cc


def take():
    t = np.arange(601) / 10.
    table = np.zeros((len(t), 11))
    table[:, 0] = t
    table[:, 1:6] = [900, 2/320, 120, .025, 100]
    table[:, 7:] = [2, .1, .1, .9]
    return table


META = dict(width=1920, height=1080, fps=30, coverage=[10, 6, 6, True])


class GuideTest(unittest.TestCase):
    def test_words_and_limits(self):
        base = root / "capture-app/app/src/main/java/com/rpk/nammacapture"
        guide = (base / "quality/WalkGuide.kt").read_text(encoding="utf8")
        sop = (root / "docs/CAPTURE_SOP.md").read_text(encoding="utf8")
        for key, label in re.findall(r'const val (\w+) = "([^"]+)"', guide):
            if key == "SIDE_SUFFIX":
                self.assertIn(label, sop)
                continue
            self.assertEqual(getattr(cc, key), label)
            self.assertIn(label, sop)
        rules = (base / "settings/Settings.kt").read_text(encoding="utf8")
        limits = dict(FAST_TURN=cc.FAST_TURN, MIN_OVERLAP=.5, CLIPPED_PART=.03, CLIPPED_TAKE_SHARE=.10,
                      BLUR_REL=cc.BLUR_REL, LOW_DETAIL=cc.LOW_DETAIL, SECTORS=12, EYE_SECTORS_NEEDED=10,
                      SLANT_SECTORS_NEEDED=6, CELL_SECONDS=.4, CLOSE_PASS_S=40, DOORWAY_HOLD_S=2.5,
                      DARK_LUMA=cc.DARK_LUMA, MIN_SECONDS=10, SHORT_SECONDS=20, REFILM_USABLE=.60,
                      REFILM_BLUR=.15, REFILM_FAST=.15, REFILM_LOW_DETAIL=.30, REFILM_OVERLAP=.25)
        for key, value in limits.items():
            self.assertEqual(float(re.search(rf'const val {key} = ([.0-9]+)', rules)[1]), value, key)
            if hasattr(cc, key):
                self.assertEqual(getattr(cc, key), value, key)

    def test_light_and_coverage(self):
        a = take()
        problems, _, n = cc.judge(a, 10, META)
        self.assertFalse(problems)
        self.assertEqual(n["route"], [cc.EYE, cc.FLOOR, cc.HIGH, cc.CLOSE, cc.BACK])
        self.assertEqual(n["clear_share"], 1)
        a[:, 4] = .09
        self.assertIn(cc.GLARE, cc.judge(a, 10, META)[0][0][1])
        a[:, 4:7] = [.031, 100, .2]
        p, _, n = cc.judge(a, 10, META)
        self.assertIn(cc.LIGHT, p[0][1])
        self.assertIn(cc.EDGE, p[0][2])
        self.assertEqual(n["backlit_s"], 60)
        a[:, 4] = .03
        self.assertFalse(cc.judge(a, 10, META)[0])
        p, _, _ = cc.judge(a, 10, dict(META, coverage=[9, 5, 5, False]))
        self.assertEqual([i[1].split(" (")[0] for i in p], [cc.EYE, cc.FLOOR, cc.HIGH, cc.BACK])
        self.assertIn("2.5 s", cc.judge(a, 10, dict(META, missed_pauses=1))[0][0][2])

    def test_use_only_the_selected_pass(self):
        a = take()
        info = dict(META, side_views=True, pass_window=(18., 58.))
        a[:160, 8] = 2.
        self.assertIn(cc.MISSED, cc.judge(a, 10, info)[0][0])
        a[220:250, 8] = 2.
        p, notes, n = cc.judge(a, 10, info)
        self.assertFalse(p)
        self.assertIn(cc.SEEN, notes[-1])
        self.assertTrue(23 <= n["side_seen_s"] < 25)
        self.assertEqual(n["route"][3], cc.SIDE)
        a[220:250, 4] = .04
        self.assertTrue(any(cc.MISSED in item for item in cc.judge(a, 10, info)[0]))

    def test_flow_from_pixels(self):
        world = np.random.default_rng(3).integers(60, 220, (180, 490), dtype=np.uint8)
        for step, expected in [(1, False), (3, True)]:
            a = take()[:41]
            prev = None
            for i in range(len(a)):
                cur = np.vstack([world[:90, i:i+320], world[90:, i*step:i*step+320]])
                if prev is not None:
                    motion, corners, *rest = cc._motion_and_detail(prev, cur)
                    a[i, 2], a[i, 5], a[i, 7:] = motion, corners, rest
                prev = cur
            _, _, n = cc.judge(a, 10, dict(META, side_views=True, pass_window=(0, 4)))
            self.assertEqual(n['side_seen_s'] > 0, expected)

    def test_file_matching_and_verdict(self):
        a = take()
        a[300:350, 8] = 2.
        with tempfile.TemporaryDirectory() as td:
            clip = Path(td) / 'sample_SideViews.mp4'
            clip.write_bytes(b'x')
            sidecar = clip.with_name(clip.stem + "_capture_report.json")
            report = dict(app="Namma Capture", files=[dict(name=clip.name, bytes=1)],
                          numbers=dict(pass_start_s=18, pass_end_s=58, **{"pass": cc.SIDE},
                                       turn_limit_deg_s=11, eye_sectors=10, floor_sectors=6,
                                       ceiling_sectors=6, loop_closed=True))
            sidecar.write_text(json.dumps(report))
            with patch.object(cc, "measure", side_effect=lambda p: (a, 10, dict(META))):
                def scan():
                    return cc.check([clip], say=lambda _: None)
                self.assertEqual(scan()[0]["verdict"], "good")
                a[:, 2] = .02  # 14 degrees/s, faster than 11, slower than the 20 fallback
                self.assertIn("Re-film needed", cc.render(scan()))
                a[:, 2] = 2/320
                clip.write_bytes(b'xx')
                self.assertFalse(cc.capture_info(clip))
                self.assertIn(cc.MISSED, cc.render(scan()))
                sidecar.write_text("not JSON")
                self.assertFalse(cc.capture_info(clip))


if __name__ == "__main__":
    unittest.main()
