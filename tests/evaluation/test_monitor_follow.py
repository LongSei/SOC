"""monitor_follow: monitor theo lô trên traffic thật, kiểm bằng server giả theo đúng phân trang của backend."""
import contextlib
import io
import json
import os
import stat
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from evaluation import monitor_follow as mf
from evaluation import monitor_status as ms

ROOT = Path(__file__).resolve().parents[2]
DEMO_VAL = ROOT / "data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl"
TOKEN = "reader-follow-token-0123456789"
MODEL = "model-under-test"


def demo_events(ttl_shift_from=None):
    """1.000 event validation (fixture demo-val), không nhãn; tùy chọn sttl/dttl -1 từ một chỉ số."""
    out = []
    for i, line in enumerate(DEMO_VAL.read_text(encoding="utf-8").splitlines()):
        event = json.loads(line)
        features = dict(event["features"])
        if ttl_shift_from is not None and i >= ttl_shift_from:
            for col in ("sttl", "dttl"):
                if isinstance(features.get(col), (int, float)):
                    features[col] = max(0, features[col] - 1)
        out.append(item(event["event_id"], features))
    return out


def item(event_id, features, state="not_flagged", received_at_ms=None):
    return {"event_id": event_id, "received_at_ms": received_at_ms or int(time.time() * 1000), "state": state,
            "prediction": {"status": "success", "model_version": MODEL}, "features": features}


class FakeBackend:
    """Phân trang như ``SOCRepository.list_run_events``: seq tăng, ``next_cursor`` chỉ khi trang đầy."""

    def __init__(self, runs=None, status=200):
        self.runs = runs or {}
        self.visible = {}
        self.status = status
        self.calls = []

    def __call__(self, path):
        self.calls.append(path)
        if self.status != 200:
            detail = {401: "AUTH_REQUIRED", 403: "ROLE_REQUIRED:reader"}.get(self.status, "ERR")
            return self.status, {"detail": detail}
        parsed = urllib.parse.urlsplit(path)
        run_id = urllib.parse.unquote(parsed.path.split("/")[4])
        query = dict(urllib.parse.parse_qsl(parsed.query))
        limit, after = int(query["limit"]), int(query.get("cursor", 0))
        items = self.runs.get(run_id, [])[:self.visible.get(run_id, len(self.runs.get(run_id, [])))]
        rows = [(seq, x) for seq, x in enumerate(items, start=1) if seq > after][:limit + 1]
        more = len(rows) > limit
        rows = rows[:limit]
        return 200, {"run_id": run_id, "items": [json.loads(json.dumps(x)) for _, x in rows],
                     "next_cursor": str(rows[-1][0]) if more and rows else None}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.output = self.tmp / "status" / "monitor-status.json"
        self.token_file = self.tmp / "reader.token"
        self.token_file.write_text(TOKEN + "\n", encoding="utf-8")

    def run_once(self, backend, run_id="run-live", extra=()):
        argv = ["--base-url", "http://backend.invalid:8000", "--run-id", run_id, "--token-file",
                str(self.token_file), "--every", "5", "--output", str(self.output), "--once",
                "--commit", "abc123", *extra]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mf.main(argv, get_json=backend)
        return code, out.getvalue(), err.getvalue()

    def status(self):
        doc = json.loads(self.output.read_text(encoding="utf-8"))
        ms.validate_status(doc)
        return doc


class StatusSemanticsTests(Base):
    def test_no_traffic_writes_valid_unavailable_status(self):
        code, out, _ = self.run_once(FakeBackend())
        self.assertEqual(code, 0)
        doc = self.status()
        self.assertEqual((doc["run_id"], doc["events_seen"], doc["reference_ready"], doc["windows_evaluated"]),
                         ("run-live", 0, False, 0))
        self.assertIsNone(doc["degraded"])
        self.assertIsNone(doc["model"]["model_version"])
        for channel in doc["channels"].values():
            self.assertFalse(channel["available"])
            self.assertIn("reference chưa đủ: 0/500", channel["reason"])
            self.assertTrue(channel["reason"].startswith("model_unknown:"))
            self.assertNotIn("alarm", channel)
        self.assertEqual(json.loads(out.strip())["output_written"], True)

    def test_reference_not_ready_is_unavailable_not_zero(self):
        backend = FakeBackend({"run-live": demo_events()[:120]})
        self.assertEqual(self.run_once(backend)[0], 0)
        doc = self.status()
        self.assertEqual((doc["events_seen"], doc["reference_ready"]), (120, False))
        self.assertTrue(all("reference chưa đủ: 120/500" in c["reason"] for c in doc["channels"].values()))
        self.assertIsNone(doc["degraded"])
        self.assertEqual(doc["model"], {"model_version": MODEL, "bundle_manifest_sha256": None})

    def test_reference_ready_no_shift_no_alarm(self):
        backend = FakeBackend({"run-live": demo_events()})
        self.assertEqual(self.run_once(backend)[0], 0)
        doc = self.status()
        self.assertEqual((doc["events_seen"], doc["reference_ready"], doc["windows_evaluated"]), (1000, True, 2))
        for name, channel in doc["channels"].items():
            self.assertTrue(channel["available"], name)
            self.assertFalse(channel["alarm"], name)
            self.assertEqual(channel["alarm_windows"], 0, name)
        self.assertIs(doc["degraded"], False)
        self.assertEqual(doc["monitor_protocol"]["id"], "data/protocols/online-monitor.v2.json")
        self.assertEqual(ms.forbidden_content(doc), [])

    def test_ttl_shift_raises_ttl_drift_and_degraded(self):
        backend = FakeBackend({"run-live": demo_events(ttl_shift_from=500)})
        self.assertEqual(self.run_once(backend)[0], 0)
        doc = self.status()
        ttl = doc["channels"]["ttl_drift"]
        self.assertTrue(ttl["alarm"])
        self.assertEqual(ttl["alarm_windows"], 2)
        self.assertIn("oos_triple", ttl["alarm_reasons"])
        self.assertIs(doc["degraded"], True)

    def test_thresholds_are_the_locked_files(self):
        backend = FakeBackend({"run-live": demo_events()})
        self.run_once(backend)
        doc = self.status()
        self.assertEqual(doc["channels"]["drift"]["thresholds_file"],
                         "evaluation/reports/v1.0.0-A-monitor-psi-recal/thresholds.v3.json")
        self.assertEqual(doc["channels"]["ttl_drift"]["thresholds_file"],
                         "evaluation/reports/v1.0.0-A-monitor-ttl-drift/thresholds.ttl.v1.json")

    def test_window_other_than_protocol_rejected(self):
        with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stderr(io.StringIO()):
            self.run_once(FakeBackend(), extra=("--window", "100"))
        self.assertEqual(ctx.exception.code, 2)


class LoopTests(Base):
    def test_loop_mode_reads_new_events_each_cycle_and_retries_transient(self):
        backend = FakeBackend({"run-live": demo_events()[:300]})
        backend.visible["run-live"] = 100
        lines, errors = [], []
        calls = {"n": 0}

        def flaky(path):
            calls["n"] += 1
            if calls["n"] == 2:  # lượt 2 lỗi mạng: giữ trạng thái, lượt sau đọc tiếp
                raise mf.TransientError("không kết nối được backend: ConnectionResetError")
            return backend(path)

        args = mf.parse_args(["--base-url", "http://backend.invalid", "--run-id", "run-live", "--token-file",
                              str(self.token_file), "--every", "0.01", "--output", str(self.output)])
        stop = threading.Event()

        def log(line):
            lines.append(json.loads(line))
            backend.visible["run-live"] += 100
            if len(lines) == 3:
                stop.set()

        self.assertEqual(mf.App(args, get_json=flaky, log=log, err=errors.append).run(stop), 0)
        self.assertEqual([x["events_seen"] for x in lines], [100, 200, 300])
        self.assertEqual(len(errors), 1)
        self.assertEqual(self.status()["events_seen"], 300)


class CursorTests(Base):
    def test_incremental_once_runs_never_refeed_and_match_single_pass(self):
        events = demo_events(ttl_shift_from=600)
        backend = FakeBackend({"run-live": events})
        seen = []
        for visible in (130, 130, 501, 777, 1000, 1000):
            backend.visible["run-live"] = visible
            code, out, _ = self.run_once(backend)
            self.assertEqual(code, 0)
            seen.append(json.loads(out.strip())["events_seen"])
        self.assertEqual(seen, [130, 130, 501, 777, 1000, 1000])
        incremental = self.status()
        # Một lượt duy nhất trên cùng dữ liệu (state mới) cho cùng kết quả: dựng lại từ state không đổi số liệu.
        self.output.unlink()
        mf.default_state_path(self.output).unlink()
        self.run_once(FakeBackend({"run-live": events}))
        single = self.status()
        for doc in (incremental, single):
            doc.pop("run_finished_at")
        self.assertEqual(incremental, single)

    def test_reader_tail_dedupes_partial_last_page(self):
        events = demo_events()[:12]
        backend = FakeBackend({"r": events})
        backend.visible["r"] = 7
        reader = mf.RunReader(backend, "r", page=5)
        self.assertEqual([x["event_id"] for x in reader.read_new()], [e["event_id"] for e in events[:7]])
        self.assertEqual((reader.cursor, reader.tail), ("5", [events[5]["event_id"], events[6]["event_id"]]))
        self.assertEqual(reader.read_new(), [])
        backend.visible["r"] = 12
        self.assertEqual([x["event_id"] for x in reader.read_new()], [e["event_id"] for e in events[7:]])

    def test_processing_blocks_until_done_or_stale(self):
        events = demo_events()[:6]
        now = time.time()
        events[3] = {**events[3], "state": "processing", "prediction": None, "received_at_ms": int(now * 1000)}
        backend = FakeBackend({"r": events})
        reader = mf.RunReader(backend, "r", clock=lambda: now + 1)
        self.assertEqual(len(reader.read_new()), 3)
        self.assertTrue(reader.blocked_processing)
        self.assertEqual(reader.read_new(), [])
        events[3] = {**events[3], "state": "not_flagged"}
        self.assertEqual([x["event_id"] for x in reader.read_new()], [e["event_id"] for e in events[3:]])
        # Kẹt quá hạn: vẫn đưa vào (không phải not_flagged) để run không dừng mãi.
        stuck = demo_events()[:3]
        stuck[0] = {**stuck[0], "state": "processing", "received_at_ms": int((now - 3600) * 1000)}
        reader = mf.RunReader(FakeBackend({"s": stuck}), "s", clock=lambda: now)
        self.assertEqual(len(reader.read_new()), 3)

    def test_run_id_file_switches_run_and_resets_state(self):
        backend = FakeBackend({"run-a": demo_events()[:40], "run-b": demo_events()[:15]})
        run_file = self.tmp / "run-id"
        run_file.write_text("run-a\n", encoding="utf-8")
        self.run_once(backend, extra=("--run-id-file", str(run_file)))
        self.assertEqual((self.status()["run_id"], self.status()["events_seen"]), ("run-a", 40))
        run_file.write_text("run-b\n", encoding="utf-8")
        code, _, err = self.run_once(backend, extra=("--run-id-file", str(run_file)))
        self.assertEqual(code, 0)
        self.assertEqual((self.status()["run_id"], self.status()["events_seen"]), ("run-b", 15))
        self.assertIn("state_reset", err)

    def test_changed_thresholds_identity_rereads_from_start(self):
        backend = FakeBackend({"run-live": demo_events()[:50]})
        self.run_once(backend)
        state_path = mf.default_state_path(self.output)
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["identity"]["thresholds_v3_sha256"] = "0" * 64
        state["monitor"]["seen"] = 999  # sẽ bị bỏ cùng state
        state_path.write_text(json.dumps(state), encoding="utf-8")
        code, _, err = self.run_once(backend)
        self.assertEqual((code, self.status()["events_seen"]), (0, 50))
        self.assertIn("file ngưỡng đã đổi", err)



def with_model(events, model, suffix=None):
    """Bản sao event với model khác (và event_id khác nếu cần, để ghép nhiều đoạn vào một run)."""
    out = []
    for e in events:
        x = json.loads(json.dumps(e))
        x["prediction"]["model_version"] = model
        if suffix:
            x["event_id"] = f"{x['event_id']}-{suffix}"
        out.append(x)
    return out


def unscored(events):
    out = []
    for e in events:
        x = json.loads(json.dumps(e))
        x["state"] = "unscored"
        x["prediction"] = {"status": "error", "model_version": "unavailable"}
        out.append(x)
    return out


class ModelTrackingTests(Base):
    def comparable(self):
        doc = self.status()
        doc.pop("run_finished_at")
        return doc

    def single_model_status(self, events):
        """Status của một run chỉ có các event này (state mới), để so: reset không trộn model."""
        self.output.unlink()
        mf.default_state_path(self.output).unlink()
        self.run_once(FakeBackend({"run-live": events}))
        return self.comparable()

    def state(self):
        return json.loads(mf.default_state_path(self.output).read_text(encoding="utf-8"))

    def test_model_change_mid_run_resets_and_never_mixes(self):
        old = with_model(demo_events()[:600], "model-a")
        new = with_model(demo_events(ttl_shift_from=500), "model-b", suffix="b")
        backend = FakeBackend({"run-live": old + new})
        backend.visible["run-live"] = 1000  # 600 của model-a rồi 400 của model-b: reference model-b chưa đủ
        code, out, err = self.run_once(backend)
        self.assertEqual(code, 0)
        doc = self.status()
        self.assertEqual(doc["model"]["model_version"], "model-b")
        self.assertEqual((doc["events_seen"], doc["reference_ready"], doc["windows_evaluated"]), (400, False, 0))
        self.assertIsNone(doc["degraded"])
        for channel in doc["channels"].values():
            self.assertFalse(channel["available"])
            self.assertIn("reference chưa đủ: 400/500 event not_flagged đầu model model-b", channel["reason"])
            self.assertIn("reset model_changed", channel["reason"])
            self.assertIn("model-a", channel["reason"])
        self.assertIn('"model_reset"', err)
        self.assertEqual(json.loads(out.strip())["model_resets"], 1)
        reset = self.state()["model_resets"][0]
        self.assertEqual((reset["from_model"], reset["to_model"], reset["reason"], reset["at_event"]),
                         ("model-a", "model-b", "model_changed", 601))
        self.assertEqual((reset["discarded_events_seen"], reset["discarded_reference_ready"]), (600, True))
        # Đọc nốt: reference và cửa sổ chỉ từ event model-b, bằng đúng một run chỉ có model-b.
        backend.visible["run-live"] = 1600
        self.run_once(backend)
        mixed = self.comparable()
        self.assertEqual((mixed["reference_ready"], mixed["windows_evaluated"]), (True, 2))
        self.assertIs(mixed["degraded"], True)
        self.assertEqual(mixed, self.single_model_status(new))

    def test_old_model_events_after_change_are_skipped_and_counted(self):
        old = with_model(demo_events()[:520], "model-a")
        new = with_model(demo_events(), "model-b", suffix="b")
        stragglers = with_model(demo_events()[520:525], "model-a")
        events = old + new[:10] + stragglers + new[10:]
        backend = FakeBackend({"run-live": events})
        seen = []
        for visible in (532, 538, len(events)):  # dừng giữa các event lẫn: phần đang gom nằm trong state
            backend.visible["run-live"] = visible
            code, out, _ = self.run_once(backend)
            self.assertEqual(code, 0)
            seen.append(json.loads(out.strip()))
        self.assertEqual([x["stale_model_pending"] for x in seen], [2, 0, 0])
        self.assertEqual([x["stale_model_skipped"] for x in seen], [0, 5, 5])
        self.assertEqual([x["model_resets"] for x in seen], [1, 1, 1])
        state = self.state()
        self.assertEqual(state["stale_model_skipped"], {"model-a": 5})
        doc = self.comparable()
        self.assertEqual((doc["model"]["model_version"], doc["events_seen"]), ("model-b", 1000))
        self.assertEqual(doc, self.single_model_status(new))

    def test_sustained_return_of_old_model_is_rollback(self):
        a = with_model(demo_events()[:520], "model-a")
        b = with_model(demo_events()[:30], "model-b", suffix="b")
        back = with_model(demo_events()[520:520 + mf.ROLLBACK_CONFIRM + 10], "model-a")
        backend = FakeBackend({"run-live": a + b + back})
        code, _, err = self.run_once(backend)
        self.assertEqual(code, 0)
        doc = self.status()
        self.assertEqual(doc["model"]["model_version"], "model-a")
        self.assertEqual(doc["events_seen"], mf.ROLLBACK_CONFIRM + 10)  # event giữ tạm được đưa lại vào reference mới
        self.assertEqual([r["reason"] for r in self.state()["model_resets"]], ["model_changed", "model_rollback"])
        self.assertEqual(self.state()["stale_model_skipped"], {})
        self.assertIn("rollback", doc["channels"]["drift"]["reason"])
        self.assertEqual(err.count('"model_reset"'), 2)

    def test_unknown_model_before_first_success_is_unavailable_with_reason(self):
        head = unscored(demo_events()[:30])
        backend = FakeBackend({"run-live": head + demo_events()[30:]})
        backend.visible["run-live"] = 30
        self.assertEqual(self.run_once(backend)[0], 0)
        doc = self.status()
        self.assertIsNone(doc["model"]["model_version"])
        self.assertIsNone(doc["degraded"])
        for channel in doc["channels"].values():
            self.assertFalse(channel["available"])
            self.assertTrue(channel["reason"].startswith("model_unknown:"), channel["reason"])
            self.assertIn("30 event", channel["reason"])
            self.assertNotIn("alarm", channel)
        # Prediction thành công đầu tiên chỉ gán model, không reset; event unscored trước đó vẫn được đếm.
        backend.visible["run-live"] = 1000
        self.run_once(backend)
        doc = self.status()
        self.assertEqual((doc["model"]["model_version"], doc["events_seen"]), (MODEL, 1000))
        self.assertEqual(self.state()["model_resets"], [])
        self.assertTrue(doc["reference_ready"])

    def test_reset_reason_fits_schema_with_long_model_names(self):
        old = with_model(demo_events()[:3], "a" * 190)
        new = with_model(demo_events()[:3], "b" * 190, suffix="b")
        self.assertEqual(self.run_once(FakeBackend({"run-live": old + new}))[0], 0)
        doc = self.status()
        self.assertEqual(doc["model"]["model_version"], "b" * 190)
        reason = doc["channels"]["drift"]["reason"]
        self.assertLessEqual(len(reason), mf.REASON_MAX)
        self.assertIn("reset model_changed", reason)

class AtomicWriteTests(Base):
    def test_status_written_atomically_and_readable(self):
        self.run_once(FakeBackend({"run-live": demo_events()[:10]}))
        leftovers = [p.name for p in self.output.parent.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])
        self.assertEqual(stat.S_IMODE(os.stat(self.output).st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(os.stat(mf.default_state_path(self.output)).st_mode), 0o600)

    def test_failed_replace_keeps_previous_status(self):
        backend = FakeBackend({"run-live": demo_events()[:10]})
        self.run_once(backend)
        before = self.output.read_bytes()
        backend.runs["run-live"] = demo_events()[:20]
        real_replace = os.replace

        def fail_on_status(src, dst):
            if Path(dst) == self.output:
                raise OSError("disk full")
            return real_replace(src, dst)

        with mock.patch.object(ms.os, "replace", side_effect=fail_on_status):
            with self.assertRaises(OSError):
                self.run_once(backend)
        self.assertEqual(self.output.read_bytes(), before)
        self.assertEqual([p.name for p in self.output.parent.iterdir() if p.name.endswith(".tmp")], [])

    def test_transient_error_keeps_previous_status(self):
        backend = FakeBackend({"run-live": demo_events()[:10]})
        self.run_once(backend)
        before = self.output.read_bytes()

        def down(path):
            raise mf.TransientError("không kết nối được backend: ConnectionRefusedError")

        code, _, err = self.run_once(down)
        self.assertEqual(code, 1)
        self.assertIn("lỗi tạm thời", err)
        self.assertEqual(self.output.read_bytes(), before)


class AuthTests(Base):
    def test_401_and_403_are_clear_config_errors_without_token(self):
        for status, expected in ((401, "401 AUTH_REQUIRED"), (403, "403 ROLE_REQUIRED:reader")):
            code, out, err = self.run_once(FakeBackend(status=status))
            self.assertEqual(code, 2)
            self.assertIn(expected, err)
            self.assertNotIn(TOKEN, out + err)
            self.assertFalse(self.output.exists())

    def test_empty_token_file_rejected(self):
        self.token_file.write_text("\n", encoding="utf-8")
        code, out, err = self.run_once(None)
        self.assertEqual(code, 2)
        self.assertIn("--token-file rỗng", err)

    def test_http_client_sends_bearer_header(self):
        captured = {}

        class Response(io.BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_urlopen(request, timeout):
            captured["auth"] = request.get_header("Authorization")
            captured["url"] = request.full_url
            return Response(b'{"run_id": "r", "items": [], "next_cursor": null}')

        get = mf.http_get_json("http://backend:8000/", self.token_file)
        with mock.patch.object(mf.urllib.request, "urlopen", fake_urlopen):
            self.assertEqual(get(mf.events_path("run:1", None, 500))[0], 200)
        self.assertEqual(captured["auth"], f"Bearer {TOKEN}")
        self.assertEqual(captured["url"], "http://backend:8000/api/v1/runs/run%3A1/events?limit=500")

    def test_label_in_features_rejected(self):
        events = demo_events()[:3]
        events[1] = {**events[1], "features": {**events[1]["features"], "attack_cat": "Exploits"}}
        code, _, err = self.run_once(FakeBackend({"run-live": events}))
        self.assertEqual(code, 2)
        self.assertIn("nhãn", err)


if __name__ == "__main__":
    unittest.main()
