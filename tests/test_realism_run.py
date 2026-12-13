"""Offline checks only. The fake service records every operation and never uses the network."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.realism_run import decision, publish_new
from namma import publish


class TrialTest(unittest.TestCase):
    def test_pass_rule(self):
        def scores(delta=0, near=0, holes=0):
            return [dict(frame=k, group=k, psnr=25 + (near if k == "interleaved" else delta),
                         ssim=.8 + delta/50, holes=holes) for k in ("interleaved", "outside")]
        self.assertTrue(decision(scores(), scores(.45))["pass"])
        for candidate in (scores(.08), scores(.45, -.2), scores(.45, holes=.1)):
            self.assertFalse(decision(scores(), candidate)["pass"])

    def test_preview_is_create_only(self):
        for problem in [None, "taken", "conflict", "changed", "used", "history", "unknown"]:
            created = {}
            def api(token, method, path, body=None):
                if method == "POST":
                    if problem == "conflict":
                        raise RuntimeError("Conflict")
                    name = body["name"]
                    created.update(name=name, id="new", subdomain=name + ".pages.dev")
                    return created
                self.assertEqual(method, "GET")
                if path.endswith("/deployments"):
                    return ["previous"] if problem == "history" else None if problem == "unknown" else []
                if not created:
                    return {"name": "existing"} if problem == "taken" else None
                return dict(created, id="other" if problem == "changed" else "new",
                            latest_deployment=True if problem == "used" else None)

            with patch.object(publish, "_account", return_value={"id": "test"}), \
                    patch.object(publish, "_api", side_effect=api), \
                    patch.object(publish, "_answers", return_value=True), \
                    patch.object(publish, "_deploy") as upload:
                if problem:
                    with self.assertRaises(RuntimeError):
                        publish_new(None, None)
                    upload.assert_not_called()
                else:
                    self.assertEqual(publish_new(None, None), "https://" + created["subdomain"])
                    upload.assert_called_once()
                    self.assertEqual(upload.call_args.args[3], created["name"])


if __name__ == "__main__":
    unittest.main()
