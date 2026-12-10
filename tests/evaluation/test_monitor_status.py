import copy
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evaluation import monitor_calibration as mc
from evaluation import monitor_live as ml
from evaluation import monitor_status as ms
from evaluation import monitor_ttl_drift as mtd

ROOT = Path(__file__).resolve().parents[2]
V3_FILE = "evaluation/reports/v1.0.0-A-monitor-psi-recal/thresholds.v3.json"
TTL_FILE = "evaluation/reports/v1.0.0-A-monitor-ttl-drift/thresholds.ttl.v1.json"
V3_DOC = ms.load_threshold_doc(ROOT / V3_FILE)
TTL_DOC = ms.load_threshold_doc(ROOT / TTL_FILE)
PROTOCOL = {"id": "data/protocols/online-monitor.v2.json", "sha256": "a" * 64}
MODEL = {"model_version": "v0.2.0_f2_optimized", "bundle_manifest_sha256": "b" * 64, "source": "default"}
NULL_TTL = {"hi_ttl_share": 0.3, "oos_triple": 0.0, "oos_state_triple": 0.0, "psi_sttl": 0.05, "psi_dttl": 0.1,
            "flagged_events": 20, "flagged_in_support": 1.0}
HOP_TTL = {**NULL_TTL, "hi_ttl_share": 0.0, "oos_triple": 1.0, "oos_state_triple": 1.0, "psi_sttl": 4.0,
           "flagged_in_support": 0.0}


def v3_block(psi_max=0.4, missing_delta=0.0):
    stats = {"events": 250, "not_flagged_events": 200, "psi_all": {"sbytes": psi_max, "dur": 0.1},
             "psi_not_flagged": {"sbytes": psi_max, "dur": 0.1}, "missing_rate": {"ct_ftp_cmd": missing_delta},
             "missing_delta": {"ct_ftp_cmd": missing_delta}, "dq_columns": []}
    return {**mc.evaluate(stats, V3_DOC["selected"]), "not_flagged_events": 200}


def summary(ttl_features=(NULL_TTL, NULL_TTL), psi=(0.4, 0.4), missing=(0.0, 0.0)):
    windows = []
    for i, (t, p, m) in enumerate(zip(ttl_features, psi, missing)):
        windows.append({"window": i, "start_index": 500 + 250 * i, "end_index": 749 + 250 * i, "events": 250,
                        "v3": v3_block(p, m), "ttl_drift": mtd.evaluate(t, TTL_DOC["selected"])})
    return {"events_seen": 500 + 250 * len(windows), "reference_size": 500, "window": 250, "reference_ready": True,
            "windows": windows}


def build(monitor=None, v3_doc=V3_DOC, ttl_doc=TTL_DOC, **kw):
    args = dict(run_id="monitor-control", run_finished_at="2026-12-10T10:00:00+07:00", commit="abc1234",
                monitor_protocol=PROTOCOL, model=MODEL, v3_doc=v3_doc, ttl_doc=ttl_doc)
    args.update(kw)
    return ms.build_status(monitor if monitor is not None else summary(), **args)


class BuildStatusTests(unittest.TestCase):
    def test_valid_status_fields(self):
        doc = build()
        ms.validate_status(doc)
        self.assertEqual(doc["schema_version"], "monitor-status.v1")
        self.assertEqual(doc["run_finished_at"], "2026-12-10T03:00:00Z")  # đổi về UTC
        self.assertEqual(doc["windows_evaluated"], 2)
        self.assertIs(doc["degraded"], False)
        drift = doc["channels"]["drift"]
        self.assertEqual(drift["protocol"]["id"], "data/protocols/online-monitor.v3.json")
        self.assertEqual(drift["statistics"], [{"name": "psi_max", "value": 0.4, "threshold": 2.35, "direction": "upper"}])
        self.assertEqual(doc["channels"]["capture_trace"]["statistics"][0]["threshold"], 0.15)
        ttl = doc["channels"]["ttl_drift"]
        self.assertEqual(ttl["protocol"]["id"], "data/protocols/ttl-drift.v1.json")
        self.assertEqual(ttl["disabled_statistics"], ["hi_ttl_share"])
        self.assertEqual({s["name"] for s in ttl["statistics"]},
                         {"oos_triple", "oos_state_triple", "psi_sttl", "psi_dttl", "flagged_in_support"})
        self.assertEqual(next(s for s in ttl["statistics"] if s["name"] == "flagged_in_support")["direction"], "lower")

    def test_degraded_follows_ttl_alarm_of_last_window(self):
        doc = build(summary(ttl_features=(NULL_TTL, HOP_TTL)))
        ttl = doc["channels"]["ttl_drift"]
        self.assertTrue(ttl["alarm"])
        self.assertIs(doc["degraded"], True)
        self.assertEqual(ttl["alarm_windows"], 1)
        self.assertIn("oos_triple", ttl["alarm_reasons"])
        recovered = build(summary(ttl_features=(HOP_TTL, NULL_TTL)))
        self.assertIs(recovered["degraded"], False)
        self.assertEqual(recovered["channels"]["ttl_drift"]["alarm_windows"], 1)

    def test_drift_and_capture_alarm(self):
        doc = build(summary(psi=(0.4, 3.0), missing=(0.0, 0.9)))
        self.assertTrue(doc["channels"]["drift"]["alarm"])
        self.assertEqual(doc["channels"]["drift"]["alarm_reasons"], ["sbytes"])
        self.assertTrue(doc["channels"]["capture_trace"]["alarm"])
        self.assertEqual(doc["channels"]["capture_trace"]["alarm_reasons"], ["ct_ftp_cmd"])
        self.assertIs(doc["degraded"], False)

    def test_missing_thresholds_or_windows_are_unavailable_not_zero(self):
        doc = build(v3_doc=None, ttl_doc=None)
        for name in ms.CHANNELS:
            self.assertEqual(set(doc["channels"][name]), {"available", "reason"})
        self.assertIsNone(doc["degraded"])
        empty = build({"events_seen": 300, "reference_ready": False, "windows": []})
        self.assertEqual(empty["windows_evaluated"], 0)
        self.assertFalse(empty["channels"]["ttl_drift"]["available"])
        self.assertIsNone(empty["degraded"])

    def test_insufficient_statistic_is_null(self):
        f = {**NULL_TTL, "flagged_events": 3, "flagged_in_support": None}
        doc = build(summary(ttl_features=(f,), psi=(0.4,), missing=(0.0,)))
        stat_ = next(s for s in doc["channels"]["ttl_drift"]["statistics"] if s["name"] == "flagged_in_support")
        self.assertIsNone(stat_["value"])


class InvalidStatusTests(unittest.TestCase):
    def assertInvalid(self, doc):
        with self.assertRaises(ValueError):
            ms.validate_status(doc)

    def test_schema_violations(self):
        base = build()
        for mutate in (
            lambda d: d.pop("run_finished_at"),
            lambda d: d.update(schema_version="monitor-status.v2"),
            lambda d: d.update(run_finished_at="2026-12-10T10:00:00+07:00"),
            lambda d: d.update(windows_evaluated=-1),
            lambda d: d["channels"].pop("ttl_drift"),
            lambda d: d["channels"]["drift"].pop("statistics"),
            lambda d: d["channels"]["drift"]["statistics"][0].update(direction="sideways"),
            lambda d: d["model"].update(bundle_manifest_sha256="not-a-hash"),
            lambda d: d["channels"].update(ttl_drift={"available": False, "reason": "x", "alarm": False}),
            lambda d: d.update(extra=1),
        ):
            doc = copy.deepcopy(base)
            mutate(doc)
            self.assertInvalid(doc)

    def test_label_score_percent_rejected(self):
        base = build()
        for mutate in (
            lambda d: d.update(label=1),
            lambda d: d["channels"]["drift"].update(attack_cat="Fuzzers"),
            lambda d: d["channels"]["drift"]["statistics"].append(
                {"name": "score", "value": 0.9, "threshold": 0.5, "direction": "upper"}),
            lambda d: d["channels"]["drift"]["alarm_reasons"].append("label"),
            lambda d: d["model"].update(model_version="recall 99%"),
        ):
            doc = copy.deepcopy(base)
            mutate(doc)
            self.assertInvalid(doc)

    def test_degraded_must_match_ttl_alarm(self):
        doc = build()
        doc["degraded"] = True
        self.assertInvalid(doc)
        doc["degraded"] = None
        self.assertInvalid(doc)

    def test_status_never_contains_label_fields(self):
        text = json.dumps(build(summary(ttl_features=(NULL_TTL, HOP_TTL), psi=(0.4, 3.0)))).lower()
        for token in ("label", "attack_cat", "score", "probability", "%"):
            self.assertNotIn(token, text)


class AtomicWriteTests(unittest.TestCase):
    def test_write_then_replace_leaves_no_temp(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "monitor-status.json"
            ms.write_status_atomic(build(), path)
            first = json.loads(path.read_text())
            self.assertEqual(first["schema_version"], "monitor-status.v1")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
            ms.write_status_atomic(build(summary(ttl_features=(NULL_TTL, HOP_TTL))), path)
            self.assertIs(json.loads(path.read_text())["degraded"], True)
            self.assertEqual(os.listdir(path.parent), ["monitor-status.json"])

    def test_invalid_doc_keeps_old_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "monitor-status.json"
            ms.write_status_atomic(build(), path)
            before = path.read_bytes()
            bad = build()
            bad["label"] = 1
            with self.assertRaises(ValueError):
                ms.write_status_atomic(bad, path)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(os.listdir(tmp), ["monitor-status.json"])

    def test_failure_during_replace_keeps_old_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "monitor-status.json"
            ms.write_status_atomic(build(), path)
            before = path.read_bytes()
            with mock.patch.object(ms.os, "replace", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    ms.write_status_atomic(build(summary(ttl_features=(NULL_TTL, HOP_TTL))), path)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(os.listdir(tmp), ["monitor-status.json"])


class ReportAndLiveTests(unittest.TestCase):
    def report(self, finished_at="2026-12-10T01:02:03Z"):
        run = {"run_id": "monitor-control-ttl-shift", "monitor": summary(ttl_features=(NULL_TTL, HOP_TTL))}
        if finished_at:
            run["finished_at"] = finished_at
        return {"protocol": "data/protocols/online-monitor.v2.json", "protocol_sha256": "c" * 64, "commit": "f00ba12",
                "production": {"source": "default", "bundle": "ml/bundle", "model_version": "v0.2.0_f2_optimized",
                               "threshold": 0.85},
                "thresholds_v3": V3_FILE, "descriptive_ttl": {"thresholds_file": TTL_FILE},
                "runs": {"ttl_shift": run}}

    def test_from_report_and_cli(self):
        doc = ms.from_report(self.report(), "ttl_shift")
        self.assertEqual(doc["run_finished_at"], "2026-12-10T01:02:03Z")
        self.assertIs(doc["degraded"], True)
        self.assertIsNone(doc["model"]["bundle_manifest_sha256"])  # report cũ không ghi hash: không tự tính lại
        report = self.report()
        report["production"]["manifest_sha256"] = "d" * 64
        self.assertEqual(ms.from_report(report, "ttl_shift")["model"]["bundle_manifest_sha256"], "d" * 64)
        self.assertNotIn("threshold", doc["model"])
        with self.assertRaises(KeyError):
            ms.from_report(self.report(), "control")
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "monitor-v2-report.json"
            report_path.write_text(json.dumps(self.report(finished_at=None)))
            os.utime(report_path, (1765328400, 1765328400))
            out = Path(tmp) / "status.json"
            self.assertEqual(ms.main(["--report", str(report_path), "--run", "ttl_shift", "--output", str(out)]), 0)
            written = json.loads(out.read_text())
            self.assertEqual(written["run_finished_at"], ms.utc_timestamp(1765328400))
            ms.validate_status(written)

    def test_live_monitor_summary_exports(self):
        config = mtd.load_live_config()
        columns = ["state", "sttl", "dttl", "ct_state_ttl", "sbytes", "proto", *ml.FTP_HTTP]
        m = ml.LiveMonitor(columns, reference_size=500, window=250, thresholds=mc.load_thresholds(), ttl=config)
        for i in range(1000):
            hop = i >= 750
            m.feed({"event_id": f"evt-{i:05d}", "state": "not_flagged", "received_at_ms": 0,
                    "features": {"state": "FIN", "sttl": 30 if hop else 31, "dttl": 28 if hop else 29,
                                 "ct_state_ttl": 0, "sbytes": 100 + i % 40, "proto": "tcp",
                                 "ct_flw_http_mthd": 0, "is_ftp_login": 0, "ct_ftp_cmd": 0}})
        doc = build(m.summary())
        self.assertEqual(doc["windows_evaluated"], 2)
        self.assertTrue(doc["channels"]["drift"]["available"])
        self.assertIs(doc["channels"]["ttl_drift"]["alarm"], True)
        self.assertIs(doc["degraded"], True)
        self.assertEqual(doc["channels"]["ttl_drift"]["alarm_windows"], 1)


class ExampleFileTests(unittest.TestCase):
    def test_committed_examples_valid(self):
        folder = ROOT / "evaluation/reports/v1.0.0-A-monitor-status/examples"
        docs = {p.name: json.loads(p.read_text()) for p in sorted(folder.glob("monitor-status.*.json"))}
        self.assertEqual(set(docs), {"monitor-status.control.json", "monitor-status.shift.json",
                                     "monitor-status.ttl_shift.json"})
        for doc in docs.values():
            ms.validate_status(doc)
        self.assertIs(docs["monitor-status.control.json"]["degraded"], False)
        self.assertIs(docs["monitor-status.ttl_shift.json"]["degraded"], True)


if __name__ == "__main__":
    unittest.main()
