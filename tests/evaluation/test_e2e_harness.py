"""Phần không cần trình duyệt của evaluation/e2e/scenarios.py (Playwright chỉ chạy trong workflow e2e)."""
import json
import unittest
from pathlib import Path
import tempfile

from evaluation.e2e import scenarios as e2e


class HelperTests(unittest.TestCase):
    def test_tokens_cover_every_user_and_parse_as_server_spec(self):
        from app.backend.core.security import parse_token_spec

        tokens = e2e.make_tokens()
        self.assertEqual(set(tokens), set(e2e.USERS))
        parsed = parse_token_spec(e2e.token_spec(tokens))
        self.assertEqual({(role, user) for role, user, _ in parsed}, {(r, u) for u, r in e2e.USERS.items()})
        self.assertTrue(all(len(token) >= 16 for _, _, token in parsed))

    def test_masker_hides_every_token(self):
        tokens = {"analyst-a": "a" * 20, "sim-ingest": "b" * 24}
        text = json.dumps({"cookie": "soc_session=" + "a" * 20, "body": {"token": "b" * 24}})
        masked = e2e.Masker(tokens)(text)
        self.assertNotIn("a" * 20, masked)
        self.assertNotIn("b" * 24, masked)
        self.assertIn("<token:analyst-a>", masked)
        self.assertIn("<token:sim-ingest>", masked)
        paths = e2e.Masker({}, {"/repo/root": "<repo>", "/": "<khong-thay>"})
        self.assertEqual(paths("lỗi tại /repo/root/app/x.py"), "lỗi tại <repo>/app/x.py")

    def test_run_lengths_keeps_order(self):
        self.assertEqual(e2e.run_lengths(["Medium", "Medium", "Unscored", "Medium"]),
                         "Medium x2, Unscored x1, Medium x1")
        self.assertEqual(e2e.run_lengths([]), "(trống)")

    def test_profiles_never_expose_tokens_and_set_expected_modes(self):
        tokens = e2e.make_tokens()
        db = Path("/x/state/soc.db")
        main = e2e.profile_env("main", tokens, db, 1234)
        self.assertEqual((main["SOC_ML_ADAPTER"], main["SOC_POLICY_MODE"], main["SOC_BRIEF_WORKER"]),
                         ("bundle", "binary-review", "stub"))
        self.assertEqual(main["GEMINI_API_KEY"], "")
        self.assertEqual(e2e.profile_env("llm-fail", tokens, db, 1)["SOC_BRIEF_WORKER"], "gemini")
        self.assertEqual(e2e.profile_env("ml-down", tokens, db, 1)["SOC_ML_BUNDLE_DIR"], str(e2e.MISSING_BUNDLE))
        self.assertFalse(e2e.MISSING_BUNDLE.exists())
        shown = json.dumps(e2e.public_env(main))
        self.assertTrue(all(token not in shown for token in tokens.values()))
        self.assertNotIn("/x/", shown)
        with self.assertRaises(ValueError):
            e2e.profile_env("khac", tokens, db, 1)

    def test_replay_fixture_loads(self):
        events = e2e.load_events()
        self.assertEqual(len(events), 50)
        self.assertEqual(len({e["event_id"] for e in events}), 50)
        self.assertTrue(all("label" not in e["features"] and "attack_cat" not in e["features"] for e in events))

    def test_summary_lists_failures_and_videos(self):
        run = {"commit": "abc", "started_at_utc": "t0", "finished_at_utc": "t1", "ci_run": None,
               "playwright": "1.55.0", "python": "3.11", "replay": "r.jsonl", "replay_events": 50,
               "scenarios": [{"id": "s1", "title": "T", "invariants_passed": 1, "invariants_total": 2, "error": None,
                              "files": ["video-analyst-a.webm", "01-dashboard.png"],
                              "checks": [{"name": "ok", "ok": True, "detail": None},
                                         {"name": "hỏng", "ok": False, "detail": {"x": 1}}],
                              "observations": [{"name": "thứ tự", "value": "Medium x2"}],
                              "browser_dialogs": [], "console": []}]}
        text = e2e.summary_markdown(run)
        self.assertIn("| s1 | T | 1/2 | - | `video-analyst-a.webm` |", text)
        self.assertIn("**Không đạt:** hỏng", text)
        self.assertIn("Quan sát: thứ tự", text)
        self.assertNotIn("\u2014", text)

    def test_cli_refuses_existing_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                e2e.main(["--output-dir", tmp])

    def test_cli_refuses_gemini_without_key(self):
        import os
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            with self.assertRaises(SystemExit):
                e2e.main(["--output-dir", str(Path(tmp) / "out"), "--only", "s1g"])
            self.assertFalse((Path(tmp) / "out").exists())


if __name__ == "__main__":
    unittest.main()
