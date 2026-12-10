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
