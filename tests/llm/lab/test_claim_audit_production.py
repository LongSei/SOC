"""Kiểm công cụ audit claim production (claim-audit.v2): tách đơn vị, mẫu sha256, phiếu/khóa, canary và trần chi phí."""
import csv
import json
from pathlib import Path

import pytest

from llm.lab import claim_audit, claim_audit_production as cap

PROTOCOL = json.loads(cap.DECLARATION.read_text(encoding="utf-8"))
SRC = "development.md#flow-observation"


def _brief(summary, uncertainty, checklist=("Bước A [development.md#flow-observation]",), status="success"):
    return {"status": status, "summary": summary, "uncertainty": uncertainty, "checklist": list(checklist),
            "source_references": [SRC]}


def test_protocol_declares_v1_compatible_rules():
    assert PROTOCOL["status"] == "declared_before_run"
    assert PROTOCOL["sample"]["events"] == 40 and PROTOCOL["sample"]["seed"] == cap.SEED
    assert PROTOCOL["sample_size"]["target_total"] == 300
    assert "test" not in " ".join(f["path"] for f in PROTOCOL["source_events"]["fixtures"])


def test_model_text_strips_core_and_disclaimer_only_at_start():
    s = "Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên trung bình. Luồng UDP có 2 gói tin."
    assert cap.model_text("summary", s) == "Luồng UDP có 2 gói tin."
    u = "Corpus development chưa được duyệt, không phải playbook chung. Đơn vị thời lượng chưa được xác nhận."
    assert cap.model_text("uncertainty", u) == "Đơn vị thời lượng chưa được xác nhận."
    assert cap.model_text("summary", "Luồng UDP. Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên cao.") \
        .endswith("mức ưu tiên cao.")


def test_extract_units_sentences_citations_dedupe_and_checklist_not_rated():
    brief = _brief("Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên trung bình. Nguồn gửi 168 byte. "
                   "Đích không trả lời [development.md#flow-observation]. Nguồn gửi 168 byte.",
                   "Corpus development chưa được duyệt, không phải playbook chung. Thiếu IP gốc.")
    units, dup, n_check = cap.extract_units(brief)
    assert [u["text"] for u in units] == ["Nguồn gửi 168 byte.",
                                          "Đích không trả lời [development.md#flow-observation].", "Thiếu IP gốc."]
    assert [u["section"] for u in units] == ["summary", "summary", "uncertainty"]
    assert units[1]["refs"] == [SRC] and units[0]["refs"] == []
    assert dup == 1 and n_check == 1


def test_extract_units_rejects_more_than_max_citations():
    refs = " ".join(f"[a#{i}]" for i in range(claim_audit.MAX_CITATIONS + 1))
    with pytest.raises(ValueError):
        cap.extract_units(_brief(f"Câu có nhiều nguồn {refs}.", "Thiếu IP gốc."))


def _fixture(tmp_path: Path, run_id: str, n: int) -> Path:
    d = tmp_path / run_id / "runtime"
    d.mkdir(parents=True)
    rows = [{"run_id": run_id, "event_id": f"evt-{i:03d}", "features": {"sbytes": i, "label": 1},
             "replay_timestamp": "2026-12-01T00:00:00Z", "schema_version": "1.0.0"} for i in range(n)]
    (d / "replay.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return tmp_path / run_id


def test_select_flagged_pool_and_sha_order(tmp_path):
    fx = [_fixture(tmp_path, "w-a", 10), _fixture(tmp_path, "w-b", 6)]
    predict = lambda e: {"status": "success", "binary_prediction": int(e["features"]["sbytes"] % 2 == 0)}
    sel = cap.select(fx, predict, per_window=3)
    a, b = sel["windows"]
    assert a["flagged_count"] == 5 and b["flagged_count"] == 3
    assert a["sampled"] == cap.sample_order("w-a", a["flagged"])[:3]
    assert [s["order"] for s in sel["sample"]] == list(range(1, 7))
    assert [s["run_id"] for s in sel["sample"]] == ["w-a"] * 3 + ["w-b"] * 3


def _run(results):
    return {"results": results}


def test_build_sheet_v1_columns_key_strata_and_failures_kept_in_count(tmp_path):
    events = {"w-a": {"evt-1": {"features": {"sbytes": 168, "label": 1, "attack_cat": "DoS"}},
                      "evt-2": {"features": {"sbytes": 5}}}}
    ok = _brief("Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên trung bình. Nguồn gửi 168 byte "
                "[development.md#flow-observation].", "Thiếu IP gốc.")
    run = _run([{"run_id": "w-a", "event_id": "evt-1", "brief_status": "ready", "brief": ok},
                {"run_id": "w-a", "event_id": "evt-2", "brief_status": "failed",
                 "brief": _brief("x", "y", status="failure")}])
    items, meta = cap.build_sheet(run, events, {SRC: "Thân đoạn"}, PROTOCOL)
    assert meta["counts"]["success"] == 1 and meta["counts"]["failure_or_other"] == 1
    assert meta["pool_sizes"] == {"kept": 2} and meta["meets_minimum"] is False
    manifest = cap.write_sheet(items, meta, tmp_path / "out", PROTOCOL)
    with (tmp_path / "out" / "sheet.csv").open(encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == claim_audit.sheet_columns()
    text = (tmp_path / "out" / "sheet.csv").read_text(encoding="utf-8-sig")
    assert "evt-1" not in text and "w-a" not in text and "attack_cat" not in text and "label=" not in text
    cited = next(r for r in rows if r["cite1_ref"])
    assert cited["cite1_card_text"] == "Thân đoạn" and cited["loai_claim"] == "tóm tắt"
    key = json.loads((tmp_path / "out" / "key.json").read_text(encoding="utf-8"))
    assert {i["stratum"] for i in key["items"]} == {"kept"} and key["protocol"] == PROTOCOL["name"]
    assert set(manifest["sha256"]) == {"sheet.csv", "sheet.jsonl", "key.json"}


class FakeApi:
    def __init__(self, telemetry: Path, provider_status="200_STOP", tokens=(1000, 100)):
        self.telemetry, self.provider_status, self.tokens, self.posted = telemetry, provider_status, tokens, []

    def __call__(self, method, path, body=None):
        if path == "/api/v1/status":
            return 200, {"brief_worker": {"mode": "gemini"}, "policy_mode": "binary-review"}
        if method == "POST":
            alert = f"alt-{len(self.posted)}"
            self.posted.append(body["event_id"])
            with self.telemetry.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"alert_id": alert, "provider_status": self.provider_status, "attempts": 1,
                                     "prompt_tokens": self.tokens[0], "completion_tokens": self.tokens[1]}) + "\n")
            return 201, {"alert_id": alert, "outcome": "Alert", "brief_status": "pending"}
        if path.endswith("/brief"):
            return 200, {"status": "success"}
        if path.startswith("/api/v1/alerts/"):
            return 200, {"brief_status": "ready"}
        return 200, {"prediction": {"binary_prediction": 1}}


def _selection(n):
    return {"sample": [{"order": i + 1, "run_id": "w-a", "event_id": f"evt-{i}"} for i in range(n)]}


def _events(n):
    return {"w-a": {f"evt-{i}": {"run_id": "w-a", "event_id": f"evt-{i}", "features": {}} for i in range(n)}}


CANARY = {"run_id": "dev", "event_id": "evt-c", "features": {}}


def test_drive_stops_before_sample_when_canary_provider_not_ok(tmp_path):
    api = FakeApi(tmp_path / "t.jsonl", provider_status="HTTP_503")
    run = cap.drive(api, _selection(3), _events(3), CANARY, tmp_path / "t.jsonl", price_in=1e-6, price_out=1e-6)
    assert run["stop_reason"] == "canary_provider_not_ok" and api.posted == ["evt-c"]
    assert [r["state"] for r in run["results"]] == ["not_run"] * 3


def test_drive_cost_breaker_marks_rest_not_run(tmp_path):
    api = FakeApi(tmp_path / "t.jsonl", tokens=(1000, 0))
    # Mỗi lời gọi 0,001 USD; dừng khi tổng >= 0,0025 (sau canary + 2 event).
    run = cap.drive(api, _selection(5), _events(5), CANARY, tmp_path / "t.jsonl", price_in=1e-6, price_out=0.0,
                    cost_stop=0.0025)
    assert run["stop_reason"] == "cost_breaker"
    assert [r["state"] for r in run["results"]] == ["terminal", "terminal", "not_run", "not_run", "not_run"]
    assert run["cost"]["estimated_usd"] == pytest.approx(0.003)
