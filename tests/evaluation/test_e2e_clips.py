"""Phần thuần của clip e2e (không mở trình duyệt, không dựng server)."""
import io
import unittest
import urllib.error
import urllib.request
from unittest import mock

from evaluation.e2e import clips, llm_fault_launcher


class ClipsTest(unittest.TestCase):
    def test_every_clip_has_metadata_and_function(self):
        self.assertEqual(set(clips.CLIPS), set(clips.CLIP_FUNCS))
        self.assertNotIn("S10", clips.DEFAULT_ORDER)  # S10 cần compose monitoring, chạy job riêng
        for sid, (slug, title, goal, prs) in clips.CLIPS.items():
            self.assertRegex(slug, r"^[a-z0-9-]+$", sid)
            self.assertTrue(title and goal and prs, sid)

    def test_fixture_is_validation_without_labels(self):
        events = clips.load_fixture()
        self.assertEqual(len(events), 1000)
        for event in events[:50]:
            self.assertFalse({"label", "attack_cat"} & set(event["features"]))

    def test_fault_opener_only_fakes_provider_host(self):
        import llm.gemini

        sentinel = mock.Mock()
        sentinel.open.return_value = io.BytesIO(b"ok")
        with mock.patch.object(llm.gemini.request, "build_opener", lambda *h: sentinel):
            llm_fault_launcher.install_fake_llm("http429")
            opener = llm.gemini.request.build_opener()
            provider = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models/x:generateContent")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                opener.open(provider)
            self.assertEqual(ctx.exception.code, 429)
            sentinel.open.assert_not_called()
            other = urllib.request.Request("http://127.0.0.1:1/health")
            self.assertEqual(opener.open(other).read(), b"ok")


if __name__ == "__main__":
    unittest.main()


class S12Test(unittest.TestCase):
    """Phần thuần của S12 (luồng liên tục): dữ liệu phiên, phân vị, mốc tốc độ, lỗi stub giả lập."""

    def test_session_replay_keeps_order_shifts_only_segment(self):
        import json
        import tempfile
        from pathlib import Path

        from evaluation.e2e import s12
        from simulator.events import load_replay

        with tempfile.TemporaryDirectory() as tmp:
            info = s12.build_session_replay(Path(tmp) / "replay", "s12-test")
            events, manifest, _ = load_replay(info["replay"])
        demo = [json.loads(x) for x in s12.SOURCES[0][1].read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(events), 3000)
        self.assertEqual({e["run_id"] for e in events}, {"s12-test"})
        self.assertEqual(events[0]["event_id"], "dv-" + demo[0]["event_id"])
        self.assertEqual(events[0]["features"], demo[0]["features"])
        self.assertEqual(manifest["ttl_shifted_events"], s12.TTL_SEGMENT[1] - s12.TTL_SEGMENT[0])
        for event in events:
            self.assertFalse({"label", "attack_cat"} & set(event["features"]))
        self.assertTrue(all(e["event_id"].startswith("ms-") for e in events[1000:]))

    def test_percentile_nearest_rank_and_timeline(self):
        from evaluation.e2e import s12

        self.assertEqual(s12.percentile([1, 2, 3, 4], 0.5), 2)
        self.assertEqual(s12.percentile([1, 2, 3, 4], 0.95), 4)
        self.assertIsNone(s12.percentile([], 0.95))
        tl = s12.Timeline(0.0)
        with mock.patch.object(s12.time, "monotonic", side_effect=[0.01, 10.0, 20.0]):
            tl.set(4, "chờ")
            tl.set(1)
            tl.set(1)
        self.assertEqual([m["speed"] for m in tl.marks], [4, 1])

    def test_stub_fault_raises_503_only_while_file_exists(self):
        import tempfile
        from pathlib import Path

        from app.backend.services import brief_worker
        from llm.gemini import GenerationError

        original = brief_worker.DeterministicStubGenerator.generate
        try:
            with tempfile.TemporaryDirectory() as tmp:
                flag = Path(tmp) / "llm503"
                llm_fault_launcher.install_stub_fault(str(flag), 503)
                gen = brief_worker.DeterministicStubGenerator()
                payload = '{"allowed_checklist_items": ["Kiểm tra [doc-1]"]}'
                self.assertIn("summary", gen.generate(payload))
                flag.write_text("on")
                with self.assertRaises(GenerationError) as ctx:
                    gen.generate(payload)
                self.assertEqual(ctx.exception.code, "ERR_LLM_HTTP_503")
                flag.unlink()
                self.assertIn("summary", gen.generate(payload))
        finally:
            brief_worker.DeterministicStubGenerator.generate = original
