"""Evaluate RAG lab: split, luật ngưỡng abstention, luật đề xuất và chạy end-to-end trên fixture tổng hợp.

Fixture tổng hợp + adapter giả + embedder/reranker giả; không dùng bundle, fastembed hay fixture validation thật.
"""
import csv
import hashlib
import json
import time

import pytest

from llm.lab import evaluate, retrievers
from llm.lab.profiler import FORBIDDEN

PROTOCOL = json.loads(evaluate.DEFAULT_PROTOCOL.read_text(encoding="utf-8"))
RULE = PROTOCOL["adoption_rule"]

BASE = {
    "proto": "tcp", "state": "FIN", "service": "-", "dur": 0.5, "sbytes": 1000, "dbytes": 2000, "sttl": 31,
    "dttl": 29, "sloss": 1, "dloss": 1, "sload": 100000.0, "dload": 100000.0, "spkts": 10, "dpkts": 10,
    "swin": 255, "dwin": 255, "stcpb": 1, "dtcpb": 1, "smeansz": 100, "dmeansz": 200, "trans_depth": 0,
    "res_bdy_len": 0, "sjit": 10.0, "djit": 10.0, "sintpkt": 1.0, "dintpkt": 1.0, "tcprtt": 0.0007,
    "synack": 0.0005, "ackdat": 0.00013, "is_sm_ips_ports": 0, "ct_state_ttl": 0, "ct_flw_http_mthd": 0,
    "is_ftp_login": 0, "ct_ftp_cmd": 0, "ct_srv_src": 2, "ct_srv_dst": 2, "ct_dst_ltm": 2, "ct_src_ltm": 2,
    "ct_src_dport_ltm": 1, "ct_dst_sport_ltm": 1, "ct_dst_src_ltm": 2, "sport": 1234, "dsport": 80,
}
KINDS = {
    "Reconnaissance": {"dbytes": 0, "dpkts": 0, "spkts": 2, "state": "INT", "ct_src_dport_ltm": 5},
    "DoS": {"sload": 5e6, "ct_dst_src_ltm": 9, "dur": 0.0005},
    "Exploits": {"service": "http", "trans_depth": 1, "res_bdy_len": 5000},
    "Generic": {"service": "dns", "proto": "udp", "sttl": 254},
    "Normal": {"service": "ssh"},
}


class FakeAdapter:
    """Chấm theo bảng event_id -> score dựng sẵn trong test; ngưỡng như bundle."""
    model_version = "fake-model"
    threshold = 0.5
    threshold_source = "test"

    def __init__(self, scores):
        self.scores = scores

    def predict(self, payload):
        score = self.scores[payload["event_id"]]
        if score is None:
            return {"status": "error", "score": None, "error_code": "INFERENCE_FAILED"}
        return {"status": "success", "score": score, "binary_prediction": int(score >= self.threshold)}


def make_fixture(root):
    """40 event: 8 mỗi loại; Normal chia nửa flag (false positive), nửa không; 1 event lỗi chấm."""
    rows, events, scores = [], [], {}
    order = ["Reconnaissance", "DoS", "Exploits", "Generic", "Normal"]
    for i in range(40):
        kind = order[i % 5]
        event_id = f"evt-{i + 1:05d}"
        features = {**BASE, **KINDS[kind], "sport": 1000 + i}
        events.append({"event_id": event_id, "features": features, "run_id": "synthetic", "schema_version": "1.0.0",
                       "replay_timestamp": "2026-12-01T00:00:00Z"})
        if kind == "Normal":
            scores[event_id] = 0.9 if (i // 5) % 2 == 0 else 0.1
        else:
            scores[event_id] = 0.95
        rows.append({"run_id": "synthetic", "event_id": event_id, "record_id": f"rec-{i}", "stime": str(1000 + i),
                     "label": "0" if kind == "Normal" else "1", "attack_cat": kind})
    scores["evt-00040"] = None
    runtime, evaluator = root / "runtime", root / "evaluator"
    runtime.mkdir(parents=True)
    evaluator.mkdir()
    (runtime / "replay.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    with (evaluator / "ground_truth.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    manifest = {"run_id": "synthetic",
                "replay_sha256": evaluate.sha256_file(runtime / "replay.jsonl"),
                "ground_truth_sha256": evaluate.sha256_file(evaluator / "ground_truth.csv")}
    (runtime / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return scores


def test_split_rule():
    for event_id in ("evt-00001", "evt-00002", "abc"):
        parity = int(hashlib.sha256(event_id.encode()).hexdigest(), 16) % 2
        assert evaluate.split_of(event_id) == ("dev" if parity == 0 else "held_out")
    ids = [f"evt-{i:05d}" for i in range(1, 1001)]
    dev = sum(evaluate.split_of(e) == "dev" for e in ids)
    assert 400 < dev < 600


def metrics(hit=0.5, sens=0.5, ftr=0.2, p95=100.0):
    return {"technique_hit": {"rate": hit}, "sensitivity": {"mean_jaccard": sens},
            "false_technique_rate": {"rate": ftr}, "latency_ms": {"p95": p95}}


@pytest.mark.parametrize("child,expected", [
    (metrics(hit=0.55), "đề xuất áp dụng"),
    (metrics(hit=0.549), "không đề xuất"),
    (metrics(sens=0.40), "đề xuất áp dụng"),
    (metrics(sens=0.41), "không đề xuất"),
    (metrics(hit=0.60, ftr=0.25), "đề xuất áp dụng"),
    (metrics(hit=0.60, ftr=0.251), "không đề xuất"),
    (metrics(hit=0.60, p95=500.0), "đề xuất áp dụng"),
    (metrics(hit=0.60, p95=500.1), "không đề xuất"),
    (metrics(hit=0.60, p95=None), "không đề xuất"),
    # Nhánh từ chối: false technique giảm >= 10 điểm, hit giảm <= 2 điểm.
    (metrics(ftr=0.10), "đề xuất áp dụng"),
    (metrics(ftr=0.101), "không đề xuất"),
    (metrics(hit=0.48, ftr=0.10), "đề xuất áp dụng"),
    (metrics(hit=0.479, ftr=0.10), "không đề xuất"),
])
def test_adoption_rule(child, expected):
    assert evaluate.verdict(child, metrics(), RULE)["verdict"] == expected


def test_adoption_rule_not_run():
    assert evaluate.verdict(None, metrics(), RULE)["verdict"] == RULE["verdict_not_run"]
    assert evaluate.verdict(metrics(), None, RULE)["verdict"] == RULE["verdict_not_run"]


def test_card_hits_category(kb):
    index = retrievers.LabIndex(kb)
    assert evaluate.card_hits_category(index.by_id["technique:T1595.001"], "Reconnaissance", ["T1595"])
    assert evaluate.card_hits_category(index.by_id["category:DoS"], "DoS", [])
    assert not evaluate.card_hits_category(index.by_id["technique:T1190"], "DoS", ["T1498", "T1499"])
    assert not evaluate.card_hits_category(index.by_id["technique:T1595.001"], "Reconnaissance", ["T1595.002"])


def _result(technique, score):
    return {"slots": {"explain": ["feature:dur"], "technique": technique, "response": ["playbook:synthetic-ir#p1"]},
            "flat": ["feature:dur", *technique, "playbook:synthetic-ir#p1"], "abstained": False,
            "abstain_score": score, "graph_added": {"technique": [], "response": []}, "latency_ms": 1.0}


def test_choose_threshold_rule(kb):
    index = retrievers.LabIndex(kb)
    labels = {"a1": {"label": 1, "attack_cat": "DoS"}, "a2": {"label": 1, "attack_cat": "DoS"},
              "a3": {"label": 1, "attack_cat": "Reconnaissance"}, "n1": {"label": 0, "attack_cat": "Normal"},
              "n2": {"label": 0, "attack_cat": "Normal"}}
    ungated = {"a1": _result(["technique:T1498"], 5.0), "a2": _result(["technique:T1499"], 4.0),
               "a3": _result(["technique:T1190"], 1.0), "n1": _result(["technique:T1190"], 2.0),
               "n2": _result(["technique:T1046"], 3.0)}
    out = evaluate.choose_threshold(ungated, list(labels), labels, index, PROTOCOL["abstention_threshold_rule"])
    # Base hit 2/3; ngưỡng 4.0 giữ 2/3 và abstain cả 2 normal; 5.0 làm hit tụt 1/3 nên bị loại.
    assert out["dev_base_technique_hit"] == pytest.approx(0.6667, abs=1e-4)
    assert out["chosen"]["threshold"] == 4.0
    assert out["chosen"]["normal_abstain_rate"] == 1.0
    assert [row["ok"] for row in out["table"]] == [True, True, True, True, False]


def test_choose_threshold_tie_keeps_lowest(kb):
    index = retrievers.LabIndex(kb)
    labels = {"a1": {"label": 1, "attack_cat": "Reconnaissance"}, "n1": {"label": 0, "attack_cat": "Normal"},
              "n2": {"label": 0, "attack_cat": "Normal"}}
    ungated = {"a1": _result(["technique:T1190"], 2.0), "n1": _result(["technique:T1046"], 1.0),
               "n2": _result(["technique:T1046"], 4.0)}
    out = evaluate.choose_threshold(ungated, list(labels), labels, index, PROTOCOL["abstention_threshold_rule"])
    # Ngưỡng 2.0 và 4.0 cùng abstain 1/2 normal; hòa giữ ngưỡng thấp nhất.
    assert out["chosen"] == {"threshold": 2.0, "hit": 0.0, "normal_abstain_rate": 0.5}


def test_choose_threshold_none_when_nothing_helps(kb):
    index = retrievers.LabIndex(kb)
    labels = {"a1": {"label": 1, "attack_cat": "DoS"}, "n1": {"label": 0, "attack_cat": "Normal"}}
    ungated = {"a1": _result(["technique:T1498"], 1.0), "n1": _result(["technique:T1046"], 5.0)}
    out = evaluate.choose_threshold(ungated, list(labels), labels, index, PROTOCOL["abstention_threshold_rule"])
    assert out["chosen"]["threshold"] is None


def test_protocol_declared_before_run():
    assert PROTOCOL["status"] == "declared_before_run"
    assert RULE["technique_hit_gain_points"] == 5.0 and RULE["sensitivity_drop"] == 0.10
    assert RULE["max_false_technique_worsening_points"] == 5.0 and RULE["max_p95_latency_ms"] == 500
    assert PROTOCOL["abstention_threshold_rule"]["tolerance_points"] == 2.0


def test_end_to_end_isolates_labels(tmp_path, kb, fake_embedder, fake_reranker, monkeypatch):
    fixture = tmp_path / "fixture"
    scores = make_fixture(fixture)
    calls = {"retrieve": [], "profile": [], "labels": None}
    real_retrieve, real_profile = retrievers.retrieve, evaluate.profile
    categories = set(KINDS)

    def guard(features):
        assert not FORBIDDEN & set(features)
        assert not categories & {v for v in features.values() if isinstance(v, str)}

    def spy_retrieve(features, profile, kb_arg, cfg, **kwargs):
        guard(features)
        assert calls["labels"] is None, "retrieval chạy sau khi đã đọc nhãn"
        calls["retrieve"].append(time.perf_counter())
        return real_retrieve(features, profile, kb_arg, cfg, **kwargs)

    def spy_profile(features, quantiles):
        guard(features)
        calls["profile"].append(1)
        return real_profile(features, quantiles)

    def spy_labels(path):
        calls["labels"] = time.perf_counter()
        return evaluate.load_ground_truth(path)

    monkeypatch.setattr(retrievers, "retrieve", spy_retrieve)
    monkeypatch.setattr(evaluate, "profile", spy_profile)
    out = tmp_path / "out"
    report = evaluate.run(kb, fixture, out, ["V0", "V1", "V2", "V2d", "V3", "V4", "V5", "V6", "V7"],
                          adapter=FakeAdapter(scores), embedder=fake_embedder, reranker=fake_reranker,
                          label_loader=spy_labels)
    assert calls["labels"] is not None and max(calls["retrieve"]) < calls["labels"]
    assert (out / "rag-lab-report.json").is_file() and (out / "summary.md").is_file()
    assert (out / "retrievals.jsonl").is_file()
    saved = json.loads((out / "rag-lab-report.json").read_text(encoding="utf-8"))
    assert saved["protocol"]["status"] == "declared_before_run"

    counts = report["counts"]
    assert counts["events"] == 40 and counts["scoring_errors"] == 1
    assert counts["flagged"] == 8 * 4 + 4  # 32 attack, 4 normal được flag; event lỗi chấm là normal
    assert sum(counts["flagged_by_split"].values()) == counts["flagged"]
    assert len(calls["profile"]) == counts["flagged"]

    assert report["variants"]["V7"]["status"] == "not_run"
    for vid in ("V0", "V1", "V2", "V2d", "V3", "V4", "V5", "V6"):
        entry = report["variants"][vid]
        assert entry["status"] == "ok", vid
        for split in evaluate.SPLITS:
            m = entry["metrics"][split]
            assert m["errors"]["count"] == 0
            assert m["technique_hit"]["n"] + m["generic_excluded"]["count"] == m["n_attack"]
            assert set(m["generic_excluded"]["by_category"]) <= {"Generic"}
            assert m["false_technique_rate"]["n"] == m["n_normal"]
            assert m["latency_ms"]["p95"] is not None
            assert sum(c["n"] for c in m["per_category_technique_hit"].values()) == m["technique_hit"]["n"]
    assert set(report["verdicts"]) == {"V1", "V2", "V2d", "V3", "V4", "V5", "V6", "V7"}
    assert report["verdicts"]["V7"]["verdict"] == RULE["verdict_not_run"]
    for vid in ("V1", "V2", "V2d", "V3", "V4", "V5", "V6"):
        assert report["verdicts"][vid]["verdict"] in {RULE["verdict_yes"], RULE["verdict_no"]}
    assert report["variants"]["V5"]["config"]["abstain_threshold"] == report["abstention"]["chosen"]["threshold"]
    # V2 đủ ba slot với KB nhỏ
    assert report["variants"]["V2"]["metrics"]["held_out"]["slot_coverage"]["rate"] == 1.0
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "Giới hạn" in summary and "| V6 |" in summary and "cisa.gov" in summary
    assert "\u2014" not in summary
    assert str(tmp_path) not in json.dumps(saved)

    # Đầu vào cho generation: không nhãn, đọc được bằng llm.lab.generation, chạy offline không network.
    from llm.lab import generation
    raw = (out / "generation-input.json").read_text(encoding="utf-8")
    for key in ('"label"', '"attack_cat"', '"record_id"', '"ground_truth"'):
        assert key not in raw
    gen_events = generation.load_events(out / "generation-input.json", variant="V6")
    assert len(gen_events) == counts["flagged"]
    assert all(e["priority"] == "Medium" and e["_retrieval"] is not None for e in gen_events)
    gen_report = generation.run(gen_events, kb)
    assert gen_report["totals"]["events"] == counts["flagged"]


def test_end_to_end_is_deterministic(tmp_path, kb, fake_embedder, fake_reranker):
    fixture = tmp_path / "fixture"
    scores = make_fixture(fixture)
    reports = []
    for name in ("a", "b"):
        report = evaluate.run(kb, fixture, tmp_path / name, ["V0", "V2d", "V4", "V6"], adapter=FakeAdapter(scores),
                              embedder=fake_embedder, reranker=fake_reranker)
        reports.append({vid: {s: {k: v for k, v in m.items() if k != "latency_ms"} for s, m in e["metrics"].items()}
                        for vid, e in report["variants"].items()})
    assert reports[0] == reports[1]
    lines = [(tmp_path / n / "retrievals.jsonl").read_text(encoding="utf-8").splitlines() for n in ("a", "b")]
    strip = [[{k: v for k, v in json.loads(x).items() if k != "latency_ms"} for x in ls] for ls in lines]
    assert strip[0] == strip[1]


def test_replay_hash_mismatch_rejected(tmp_path):
    fixture = tmp_path / "fixture"
    make_fixture(fixture)
    with (fixture / "runtime" / "replay.jsonl").open("a", encoding="utf-8") as stream:
        stream.write("\n")
    with pytest.raises(ValueError):
        evaluate.load_replay(fixture)


def test_dense_unavailable_marks_variant_error(tmp_path, kb, monkeypatch):
    fixture = tmp_path / "fixture"
    scores = make_fixture(fixture)

    def boom(*args, **kwargs):
        raise ImportError("fastembed missing")

    monkeypatch.setattr(retrievers, "FastEmbedEmbedder", boom)
    monkeypatch.setattr(retrievers, "FastEmbedReranker", boom)
    report = evaluate.run(kb, fixture, tmp_path / "out", ["V2", "V3"], adapter=FakeAdapter(scores))
    assert report["variants"]["V2"]["status"] == "ok"
    assert report["variants"]["V3"]["status"] == "error"
    assert report["verdicts"]["V3"]["verdict"] == RULE["verdict_not_run"]


# --- protocol v2 --------------------------------------------------------------------------------------------------
PROTOCOL_V2_PATH = evaluate.DEFAULT_PROTOCOL.with_name("protocol.v2.json")
PROTOCOL_V2 = json.loads(PROTOCOL_V2_PATH.read_text(encoding="utf-8"))
RULE_V2 = PROTOCOL_V2["adoption_rule"]


def test_protocol_v2_declared_and_v1_untouched():
    assert PROTOCOL_V2["status"] == "declared_before_run"
    assert PROTOCOL_V2["variant_order"] == ["R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7"]
    assert [v["id"] for v in PROTOCOL_V2["variants"]] == PROTOCOL_V2["variant_order"]
    from llm.lab import variants
    for v in PROTOCOL_V2["variants"]:
        assert variants.VARIANTS[v["id"]]["extends"] == v["extends"]
    assert RULE_V2["version"] == 2 and RULE_V2["baseline"] == "R0"
    assert RULE_V2["specific_hit_gain_points"] == 5.0 and RULE_V2["max_p95_latency_ms"] == 500
    assert PROTOCOL_V2["abstention_threshold_rule"]["per_variant"] is True
    assert PROTOCOL_V2["abstention_threshold_rule"]["metric"] == "specific_hit"
    assert PROTOCOL_V2["fixture"] == PROTOCOL["fixture"] and PROTOCOL_V2["split"]["rule"] == PROTOCOL["split"]["rule"]
    # v1 vẫn là luật cũ (không bị sửa sau khi xem kết quả).
    assert PROTOCOL["protocol_id"] == "rag-lab-retrieval-v1" and "version" not in RULE
    assert "\u2014" not in PROTOCOL_V2_PATH.read_text(encoding="utf-8")


def test_implied_categories(kb):
    index = retrievers.LabIndex(kb)
    assert evaluate.implied_categories(index.by_id["category:DoS"], index) == {"DoS"}
    assert evaluate.implied_categories(index.by_id["technique:T1595.001"], index) == {"Reconnaissance"}
    assert evaluate.implied_categories(index.by_id["technique:T1498"], index) == {"DoS"}
    assert evaluate.implied_categories(index.by_id["technique:T1048"], index) == set()
    assert evaluate.slot_categories(["technique:T1046", "technique:T1190", "missing"], index) == \
        {"Reconnaissance", "Exploits"}


@pytest.mark.parametrize("implied,category,expected", [
    ({"DoS"}, "DoS", 1.0), ({"DoS", "Exploits"}, "DoS", 0.5), ({"Exploits"}, "DoS", 0.0), (set(), "DoS", 0.0),
])
def test_specific_credit(implied, category, expected):
    assert evaluate.specific_credit(implied, category) == expected


def test_specific_hit_penalises_broad_answers(kb):
    index = retrievers.LabIndex(kb)
    labels = {"a1": {"label": 1, "attack_cat": "DoS"}, "a2": {"label": 1, "attack_cat": "Reconnaissance"},
              "g1": {"label": 1, "attack_cat": "Generic"}}
    narrow = {"a1": _result(["technique:T1498"], 1.0), "a2": _result(["technique:T1046"], 1.0),
              "g1": _result(["technique:T1046"], 1.0)}
    broad = {e: _result(["technique:T1498", "technique:T1046"], 1.0) for e in labels}
    m_narrow = evaluate.compute_metrics(narrow, list(labels), labels, index)
    m_broad = evaluate.compute_metrics(broad, list(labels), labels, index)
    assert m_narrow["technique_hit"]["rate"] == m_broad["technique_hit"]["rate"] == 1.0
    assert m_narrow["specific_hit"]["rate"] == 1.0 and m_broad["specific_hit"]["rate"] == 0.5
    assert m_broad["specific_hit"]["n"] == 2  # Generic không có mapping, không vào mẫu số
    assert m_broad["per_category_specific_hit"]["DoS"] == {"credit": 0.5, "n": 1, "rate": 0.5}
    abstained = {**narrow, "a1": {**narrow["a1"], "abstained": True}}
    assert evaluate.compute_metrics(abstained, list(labels), labels, index)["specific_hit"]["rate"] == 0.5


def test_reference_ceilings(kb):
    index = retrievers.LabIndex(kb)
    labels = {"d1": {"label": 1, "attack_cat": "DoS"}, "d2": {"label": 1, "attack_cat": "DoS"},
              "r1": {"label": 1, "attack_cat": "Reconnaissance"}, "n1": {"label": 0, "attack_cat": "Normal"}}
    same = {"observations": [{"name": "short_flow"}], "deviating_features": []}
    other = {"observations": [{"name": "no_response"}], "deviating_features": []}
    # d1 và r1 cùng profile, d2 khác: trần profile = (1 + 1) / 3 với d1/r1 chỉ đúng được một.
    profiles = {"d1": same, "r1": same, "d2": other, "n1": same}
    out = evaluate.reference_ceilings(list(labels), labels, index, profiles)
    assert out["n"] == 3 and out["profile_groups"] == 2
    assert out["constant"] == pytest.approx(2 / 3, abs=1e-4)
    assert out["profile_oracle"] == pytest.approx(2 / 3, abs=1e-4)
    profiles["r1"] = {"observations": [{"name": "fanout_same_source"}], "deviating_features": []}
    assert evaluate.reference_ceilings(list(labels), labels, index, profiles)["profile_oracle"] == 1.0
    assert evaluate.reference_ceilings([], labels, index, profiles)["constant"] is None


def test_feature_conflicts(kb):
    index = retrievers.LabIndex(kb)
    labels = {"d1": {"label": 1, "attack_cat": "DoS"}, "r1": {"label": 1, "attack_cat": "Reconnaissance"},
              "d2": {"label": 1, "attack_cat": "DoS"}, "d3": {"label": 1, "attack_cat": "DoS"},
              "n1": {"label": 0, "attack_cat": ""}}
    items = [("d1", {"a": 1}), ("r1", {"a": 1}), ("d2", {"a": 2}), ("d3", {"a": 2}), ("n1", {"a": 3})]
    out = evaluate.feature_conflicts(items, labels, index)
    assert out["eligible_attacks"] == 4 and out["identical_vector_other_category"] == 2
    assert out["by_category"] == {"DoS": 1, "Reconnaissance": 1}
    items.append(("n2", {"a": 2}))
    labels["n2"] = {"label": 0, "attack_cat": ""}
    assert evaluate.feature_conflicts(items, labels, index)["identical_vector_other_category"] == 4


def metrics_v2(spec=0.5, ftr=0.2, p95=100.0):
    return {"specific_hit": {"rate": spec}, "false_technique_rate": {"rate": ftr}, "latency_ms": {"p95": p95}}


@pytest.mark.parametrize("child,parent,base,expected", [
    (metrics_v2(spec=0.55), metrics_v2(), metrics_v2(), "ứng viên áp dụng"),
    (metrics_v2(spec=0.549), metrics_v2(), metrics_v2(), "không đề xuất"),
    # Hơn variant gốc nhưng thấp hơn R0 quá 2 điểm.
    (metrics_v2(spec=0.55), metrics_v2(spec=0.40), metrics_v2(spec=0.571), "không đề xuất"),
    (metrics_v2(spec=0.55), metrics_v2(spec=0.40), metrics_v2(spec=0.57), "ứng viên áp dụng"),
    (metrics_v2(spec=0.60, ftr=0.25), metrics_v2(), metrics_v2(), "ứng viên áp dụng"),
    (metrics_v2(spec=0.60, ftr=0.251), metrics_v2(), metrics_v2(), "không đề xuất"),
    (metrics_v2(spec=0.60, p95=500.1), metrics_v2(), metrics_v2(), "không đề xuất"),
    (metrics_v2(spec=0.60, p95=None), metrics_v2(), metrics_v2(), "không đề xuất"),
    (metrics_v2(spec=0.48, ftr=0.10), metrics_v2(), metrics_v2(), "ứng viên áp dụng"),
    (metrics_v2(spec=0.479, ftr=0.10), metrics_v2(), metrics_v2(), "không đề xuất"),
    (metrics_v2(spec=0.50, ftr=0.101), metrics_v2(), metrics_v2(), "không đề xuất"),
])
def test_adoption_rule_v2(child, parent, base, expected):
    assert evaluate.verdict_v2(child, parent, base, RULE_V2)["verdict"] == expected


def test_adoption_rule_v2_reference_and_not_run():
    out = evaluate.verdict_v2(metrics_v2(spec=0.6), metrics_v2(), metrics_v2(), RULE_V2,
                              {"constant": 0.3, "profile_oracle": 0.8})
    assert out["beats_constant_answer"] is True and out["share_of_profile_oracle"] == 0.75
    assert evaluate.verdict_v2(metrics_v2(), metrics_v2(), None, RULE_V2)["verdict"] == RULE_V2["verdict_not_run"]


def test_choose_threshold_uses_declared_metric(kb):
    index = retrievers.LabIndex(kb)
    labels = {"a1": {"label": 1, "attack_cat": "DoS"}, "n1": {"label": 0, "attack_cat": "Normal"}}
    ungated = {"a1": _result(["technique:T1498", "technique:T1046"], 3.0), "n1": _result(["technique:T1046"], 1.0)}
    out = evaluate.choose_threshold(ungated, list(labels), labels, index, PROTOCOL_V2["abstention_threshold_rule"])
    assert out["metric"] == "specific_hit" and out["dev_base_technique_hit"] == 0.5
    assert out["chosen"]["threshold"] == 3.0


def test_end_to_end_v2(tmp_path, kb, fake_embedder):
    from tests.llm.lab.conftest import FakePairReranker
    fixture = tmp_path / "fixture"
    scores = make_fixture(fixture)
    out = tmp_path / "out"
    order = PROTOCOL_V2["variant_order"]
    report = evaluate.run(kb, fixture, out, order, adapter=FakeAdapter(scores), embedder=fake_embedder,
                          reranker=FakePairReranker(), protocol_path=PROTOCOL_V2_PATH)
    assert report["report_version"] == "rag-lab-report-v2"
    assert set(report["abstention"]["per_variant"]) == {"R5", "R7"}
    for vid in order:
        entry = report["variants"][vid]
        assert entry["status"] == "ok", vid
        for split in evaluate.SPLITS:
            m = entry["metrics"][split]
            assert m["errors"]["count"] == 0 and m["specific_hit"]["n"] == m["technique_hit"]["n"]
            assert 0.0 <= m["specific_hit"]["rate"] <= m["technique_hit"]["rate"]
    for vid in ("R5", "R7"):
        assert report["variants"][vid]["config"]["abstain_threshold"] == \
            report["abstention"]["per_variant"][vid]["chosen"]["threshold"]
    assert set(report["verdicts"]) == set(order[1:])
    for vid, v in report["verdicts"].items():
        assert v["verdict"] in {RULE_V2["verdict_yes"], RULE_V2["verdict_no"]}, vid
        assert "delta_specific_hit_vs_baseline_points" in v and "beats_constant_answer" in v
    assert report["verdicts"]["R5"]["extends"] == "R4"
    ref = report["reference"]
    for split in evaluate.SPLITS:
        c = ref[split]["ceilings"]
        assert c["constant"] <= c["profile_oracle"] <= 1.0
        for vid in ("R1", "R2", "R3", "R4", "R5"):
            assert report["variants"][vid]["metrics"][split]["specific_hit"]["rate"] <= c["profile_oracle"] + 1e-9
    assert ref["all_flagged_feature_conflicts"]["eligible_attacks"] == \
        sum(report["variants"]["R0"]["metrics"][s]["technique_hit"]["n"] for s in evaluate.SPLITS)
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "Mốc tham chiếu" in summary and "| R7 |" in summary and "specific_hit" in summary
    assert "\u2014" not in summary and str(tmp_path) not in summary


def test_cli_default_variants_follow_protocol(tmp_path, kb, monkeypatch):
    seen = {}

    def fake_run(kb_arg, fixture, output_dir, variant_ids, **kwargs):
        seen["ids"] = variant_ids
        return {"variants": {}}

    monkeypatch.setattr(evaluate, "run", fake_run)
    kb_path = tmp_path / "kb.json"
    kb_path.write_text(json.dumps(kb), encoding="utf-8")
    args = ["--kb", str(kb_path), "--fixture", str(tmp_path), "--output-dir", str(tmp_path / "o")]
    evaluate.main(args + ["--protocol", str(PROTOCOL_V2_PATH)])
    assert seen["ids"] == PROTOCOL_V2["variant_order"]
    evaluate.main(args)
    assert seen["ids"] == list(evaluate.variant_defs.DEFAULT_ORDER)


# --- protocol v3 --------------------------------------------------------------------------------------------------
PROTOCOL_V3_PATH = evaluate.DEFAULT_PROTOCOL.with_name("protocol.v3.json")
PROTOCOL_V3 = json.loads(PROTOCOL_V3_PATH.read_text(encoding="utf-8"))
RULE_V3 = PROTOCOL_V3["adoption_rule"]
PROF_SCAN = {"observations": [{"name": "no_response"}],
             "deviating_features": [{"feature": "dbytes", "band": "<=p10"}, {"feature": "nofeature", "band": ">p90"},
                                    {"feature": "dur", "band": "<=p10"}, {"feature": "sbytes", "band": ">p90"},
                                    {"feature": "sload", "band": ">p90"}]}
PROF_NONE = {"observations": [{"name": "ttl_anomaly"}], "deviating_features": []}


def _res(explain, technique, response, abstained=False):
    slots = {"explain": explain, "technique": technique, "response": response}
    return {"slots": slots, "flat": [c for s in slots.values() for c in s], "abstained": abstained,
            "abstain_score": None, "graph_added": {}, "latency_ms": 1.0}


def test_protocol_v3_declared_and_older_untouched():
    from llm.lab import variants
    assert PROTOCOL_V3["status"] == "declared_before_run" and RULE_V3["version"] == 3
    assert PROTOCOL_V3["variant_order"] == list(variants.V3_ORDER)
    assert [v["id"] for v in PROTOCOL_V3["variants"]] == PROTOCOL_V3["variant_order"]
    for v in PROTOCOL_V3["variants"]:
        assert variants.VARIANTS[v["id"]]["extends"] == v["extends"]
    assert RULE_V3["gain_points"] == 10.0 and RULE_V3["max_worsening_points"] == 5.0
    assert RULE_V3["max_p95_latency_ms"] == 500 and RULE_V3["baseline"] == "R0"
    assert PROTOCOL_V3["abstention_threshold_rule"]["mode"] == "grounding"
    assert PROTOCOL_V2["protocol_id"] == "rag-lab-retrieval-v2" and RULE_V2["version"] == 2
    assert "\u2014" not in PROTOCOL_V3_PATH.read_text(encoding="utf-8")


def test_grounding_event_counts(kb):
    index = retrievers.LabIndex(kb)
    row = evaluate.grounding_event(
        _res(["feature:dbytes"], ["technique:T1046", "technique:T1498", "category:DoS"], ["playbook:synthetic-ir#p1"]),
        PROF_SCAN, index)
    # Feature lệch có card: dbytes, dur, sbytes (nofeature bỏ qua, chỉ lấy 3 đầu) -> chỉ dbytes được phủ.
    assert row["feature_facts"] == 3 and row["feature_covered"] == 1
    assert row["observations"] == 1 and row["observations_covered"] == 1  # T1046 suggests no_response
    assert row["technique_cards"] == 3 and row["unsupported_cards"] == 2
    assert row["technique_eligible"] and row["supported_present"]
    assert row["response_detection_analysis"] is True
    row = evaluate.grounding_event(_res([], [], ["playbook:synthetic-ir#p2"]), PROF_NONE, index)
    assert row["technique_eligible"] is False and row["observations_covered"] == 0
    assert row["response_detection_analysis"] is False and row["feature_facts"] == 0


def test_compute_grounding_rates(kb):
    index = retrievers.LabIndex(kb)
    results = {"a": _res(["feature:dbytes"], ["technique:T1046"], ["playbook:synthetic-ir#p1"]),
               "b": _res([], ["technique:T1498"], ["playbook:synthetic-ir#p2"]),
               "c": _res([], [], [], abstained=True)}
    profiles = {"a": PROF_SCAN, "b": PROF_SCAN, "c": PROF_NONE}
    g = evaluate.compute_grounding(results, list(results), profiles, index)
    assert g["unsupported_technique_rate"] == {"count": 1, "n": 2, "rate": 0.5}
    assert g["events_with_unsupported_technique"]["count"] == 1
    assert g["supported_technique_recall"] == {"count": 1, "n": 2, "rate": 0.5}
    assert g["response_detection_analysis"]["count"] == 1 and g["technique_empty"] == 1
    assert g["feature_coverage"]["n"] == 6 and g["feature_coverage"]["count"] == 1


def test_choose_threshold_grounding_label_free(kb):
    index = retrievers.LabIndex(kb)

    def r(technique, score):
        return {**_res(["feature:dbytes"], technique, ["playbook:synthetic-ir#p1"]), "abstain_score": score}

    # a, b có căn cứ (T1046); c, d không. Ngưỡng 3.0 bỏ c, d mà giữ a, b.
    ungated = {"a": r(["technique:T1046"], 5.0), "b": r(["technique:T1046"], 3.0),
               "c": r(["technique:T1498"], 2.0), "d": r(["category:DoS"], 1.0)}
    profiles = {e: PROF_SCAN for e in ungated}
    out = evaluate.choose_threshold_grounding(ungated, list(ungated), profiles, index,
                                              PROTOCOL_V3["abstention_threshold_rule"])
    assert out["dev_base"] == {"unsupported": 0.5, "recall": 0.5}
    assert out["chosen"]["threshold"] == 3.0 and out["chosen"]["unsupported"] == 0.0
    assert [row["ok"] for row in out["table"]] == [True, True, True, False]


def g3(unsup=0.5, recall=0.5, fcov=0.5, ocov=0.5, resp=0.5, ftr=0.5, p95=100.0):
    return {"grounding": {"unsupported_technique_rate": {"rate": unsup}, "supported_technique_recall": {"rate": recall},
                          "feature_coverage": {"rate": fcov}, "observation_coverage": {"rate": ocov},
                          "response_detection_analysis": {"rate": resp}},
            "false_technique_rate": {"rate": ftr}, "latency_ms": {"p95": p95}}


@pytest.mark.parametrize("child,expected", [
    (g3(unsup=0.40), "ứng viên áp dụng"),
    (g3(unsup=0.401), "không đề xuất"),
    (g3(fcov=0.60), "ứng viên áp dụng"),
    (g3(resp=0.60), "ứng viên áp dụng"),
    (g3(unsup=0.40, recall=0.45), "ứng viên áp dụng"),
    (g3(unsup=0.40, recall=0.449), "không đề xuất"),
    (g3(unsup=0.40, ocov=0.449), "không đề xuất"),
    (g3(unsup=0.40, ftr=0.551), "không đề xuất"),
    (g3(unsup=0.40, ftr=0.0), "ứng viên áp dụng"),
    (g3(unsup=0.40, p95=500.1), "không đề xuất"),
    (g3(ftr=0.30), "không đề xuất"),  # giảm false technique một mình không phải cải thiện của v3
])
def test_adoption_rule_v3(child, expected):
    assert evaluate.verdict_v3(child, g3(), g3(), RULE_V3)["verdict"] == expected


def test_adoption_rule_v3_baseline_guard():
    out = evaluate.verdict_v3(g3(unsup=0.40), g3(), g3(unsup=0.349), RULE_V3)
    assert out["verdict"] == "không đề xuất" and out["worse_vs_baseline"] == ["unsupported_technique_rate"]
    assert evaluate.verdict_v3(g3(), None, g3(), RULE_V3)["verdict"] == RULE_V3["verdict_not_run"]


def test_end_to_end_v3(tmp_path, kb, fake_embedder):
    from tests.llm.lab.conftest import FakePairReranker
    fixture = tmp_path / "fixture"
    scores = make_fixture(fixture)
    out = tmp_path / "out"
    order = PROTOCOL_V3["variant_order"]
    report = evaluate.run(kb, fixture, out, order, adapter=FakeAdapter(scores), embedder=fake_embedder,
                          reranker=FakePairReranker(), protocol_path=PROTOCOL_V3_PATH)
    assert report["report_version"] == "rag-lab-report-v3"
    assert set(report["abstention"]["per_variant"]) == {"R5", "R7"}
    for vid in order:
        entry = report["variants"][vid]
        assert entry["status"] == "ok", vid
        for split in evaluate.SPLITS:
            g = entry["metrics"][split]["grounding"]
            assert g["errors"] == 0 and g["response_detection_analysis"]["n"] == entry["metrics"][split]["n_flagged"]
    for vid in ("R8", "R9"):
        for split in evaluate.SPLITS:
            assert report["variants"][vid]["metrics"][split]["grounding"]["unsupported_technique_rate"]["count"] == 0
    assert set(report["verdicts"]) == set(order[1:])
    assert all(v["verdict"] in {RULE_V3["verdict_yes"], RULE_V3["verdict_no"]} for v in report["verdicts"].values())
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "Card technique không căn cứ" in summary and "| R9 |" in summary and "Giới hạn" in summary
    assert "\u2014" not in summary and str(tmp_path) not in summary
    from llm.lab import generation
    events = generation.load_events(out / "generation-input.json", variant="R8")
    assert generation.run(events, kb)["totals"]["events"] == report["counts"]["flagged"]
