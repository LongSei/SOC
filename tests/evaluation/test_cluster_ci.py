"""CI theo cụm trong cổng thay model (protocol promotion-gate-cluster-ci.v1): chỉ báo cáo, không đổi luật pass."""
import copy
import csv
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from evaluation import cluster_ci as cc
from evaluation import promotion_gate as pg

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "ml/registry/models.v1.json"
CI_REPORT = ROOT / "evaluation/reports/v1.0.0-A-online-monitor/ci-48046224061/online-report.json"
CANDIDATE = "v0.2.0-baseline-seed-42"
T_R = 0.617296224162088
DEMO_START = 1424258734  # stime đầu của cohort demo (data/fixtures/unsw-v2-demo-val/README.md)


def registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def report():
    return json.loads(CI_REPORT.read_text(encoding="utf-8"))


def fake_loader(bundle, threshold):
    meta = json.loads((Path(bundle) / "metadata.json").read_text(encoding="utf-8-sig"))
    return SimpleNamespace(model_version=meta["model_version"], threshold=threshold)


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def demo_like_rows():
    """1.000 event trong ~5 phút, khớp số đếm của cohort demo trong online-report CI (262/15 và 263/23)."""
    rows = []
    for i in range(1000):
        attack = i < 263
        prod = int(attack and i != 0) if attack else int(i < 263 + 15)
        cand = 1 if attack else int(i < 263 + 23)
        rows.append({"event_id": f"evt-{i:05d}", "label": int(attack), "stime": DEMO_START + (i * 313) // 1000,
                     "production_pred": prod, "candidate_pred": cand})
    return rows


def clustered_validation_rows(n_clusters=40, size=50):
    """Lỗi tập trung theo cụm: mỗi cụm attack hoặc phát hiện hết hoặc trượt nhiều; benign FP dồn vào vài cụm."""
    rows, rng = [], np.random.default_rng(0)
    for k in range(n_clusters):
        miss_cluster = k % 8 == 0
        noisy_benign = k % 10 == 3
        for j in range(size):
            attack = j % 2 == 0
            if attack:
                score = 0.1 if (miss_cluster and j % 4 == 0) else 0.9
            else:
                score = 0.8 if (noisy_benign and j % 3 == 0) else 0.2
            rows.append({"label": int(attack), "score": score + float(rng.uniform(-0.01, 0.01)),
                         "stime": 1_000_000 + k * cc.BLOCK_SECONDS + j, "period": "P1" if k < 20 else "P2"})
    return rows


# --------------------------------------------------------------------------------------------------------------
# Module


def test_protocol_constants_match_code():
    protocol = json.loads((ROOT / cc.PROTOCOL_PATH).read_text(encoding="utf-8"))
    assert protocol["bootstrap"]["replicates"] == cc.N_BOOT == 2000
    assert protocol["bootstrap"]["seed"] == cc.SEED == 193
    assert ">= 5" in protocol["min_clusters"]["compute"] and cc.MIN_CLUSTERS == 5
    assert "29" in protocol["min_clusters"]["warning"] and cc.FEW_CLUSTERS == 30
    assert "900" in protocol["clusters"]["primary_key"] and cc.BLOCK_SECONDS == 900
    assert protocol["informational_checks"]["affects_pass"] is False
    assert (cc.R3_RECALL_TARGET, cc.R5_RECALL_NONINFERIORITY, cc.R5_ALERT_VOLUME_MAX_RATIO) == \
        (pg.RECALL_TARGET, pg.RECALL_NONINFERIORITY, pg.ALERT_VOLUME_MAX_RATIO)


def test_cluster_key_choice_missing_keys_and_strata():
    rows = [{"stime": 0, "srcip": "a", "dstip": "b", "period": "P1"},
            {"stime": 10, "srcip": "b", "dstip": "a", "period": "P1"},   # cùng cặp không thứ tự, cùng khối
            {"stime": 10, "srcip": "a", "dstip": "c", "period": "P1"},
            {"stime": 950, "srcip": "a", "dstip": "b", "period": "P1"},  # khối 15 phút khác
            {"stime": None, "srcip": "a", "dstip": "b", "period": "P2"},  # thiếu stime: cụm riêng
            {"stime": 5, "srcip": "", "dstip": "b", "period": "P2"},     # thiếu host: cụm riêng
            {"stime": 5, "srcip": "a", "dstip": "b", "period": None}]    # thiếu đợt: tầng unknown
    out = cc.cluster_codes(rows)
    assert out["scheme"] == "session" and out["stratified_by"] == "period"
    assert out["codes"][0] == out["codes"][1] and len(set(out["codes"].tolist())) == 6
    assert out["rows_singleton_missing_key"] == 2 and out["rows_singleton_unknown_period"] == 1
    assert sorted(out["cluster_stratum"].tolist()) == ["P1", "P1", "P1", "P2", "P2", "unknown"]
    time_only = cc.cluster_codes([{"stime": 0}, {"stime": 899}, {"stime": 900}])
    assert time_only["scheme"] == "time15" and time_only["stratified_by"] is None
    assert time_only["codes"].tolist() == [0, 0, 1]
    with pytest.raises(cc.InputUnavailable, match="khóa cụm"):
        cc.cluster_codes([{"label": 1}])


def test_stratified_draw_keeps_cluster_count_per_stratum():
    strata = np.array(["P1"] * 7 + ["P2"] * 3)
    rng = np.random.default_rng(1)
    for _ in range(20):
        counts = cc.draw_counts(strata, rng)
        assert counts[:7].sum() == 7 and counts[7:].sum() == 3


def test_offline_ci_is_deterministic_and_wider_than_iid_when_errors_cluster():
    rows = clustered_validation_rows()
    a = cc.offline_cluster_ci(rows, 0.5, n_boot=400)
    b = cc.offline_cluster_ci(rows, 0.5, n_boot=400)
    assert a == b
    recall = a["metrics"]["recall"]
    assert recall["status"] == "ok" and recall["clusters_in_denominator"] == 40
    assert recall["cluster"]["ci_95"][0] <= recall["point"] <= recall["cluster"]["ci_95"][1]
    assert recall["width_ratio_cluster_over_iid"] > 1.5 and recall["design_effect"] > 2
    assert a["metrics"]["fpr"]["width_ratio_cluster_over_iid"] > 1.5
    assert a["clusters"]["key"] == "time15" and a["clusters"]["clusters_by_stratum"] == {"P1": 20, "P2": 20}
    assert a["informational_checks"]["recall_ci_lower_ge_target"] is False
    assert a["affects_pass"] is False


def test_single_or_few_clusters_give_no_ci():
    rows = [{"label": i % 2, "pred": 1, "stime": 100} for i in range(200)]
    out = cc.offline_cluster_ci(rows, 0.5, n_boot=50)
    assert out["clusters"]["clusters_total"] == 1
    for metric in out["metrics"].values():
        assert metric["status"] == "insufficient_clusters" and "cluster" not in metric
    assert out["informational_checks"]["recall_ci_lower_ge_target"] is None
    rows = [{"label": 1, "pred": 1, "stime": k * 900} for k in range(6)] + [{"label": 0, "pred": 0, "stime": 0}]
    out = cc.offline_cluster_ci(rows, 0.5, n_boot=50)
    assert out["metrics"]["recall"]["status"] == "ok" and out["metrics"]["recall"]["few_clusters"] is True
    assert out["metrics"]["fpr"]["status"] == "insufficient_clusters"


def test_precision_undefined_without_positive_predictions_and_missing_predictions_counted():
    rows = [{"label": k % 2, "score": None if k == 0 else 0.1, "stime": k * 900} for k in range(10)]
    out = cc.offline_cluster_ci(rows, 0.5, n_boot=50)
    assert out["metrics"]["precision"]["status"] == "undefined" and out["metrics"]["precision"]["point"] is None
    assert out["counts"]["no_prediction_counted_as_negative"] == 1
    assert out["metrics"]["recall"]["point"] == 0.0


def test_shadow_ci_is_paired_and_checks_report_counts():
    rows = demo_like_rows()
    for i, row in enumerate(rows):  # 40 khối 15 phút để có CI
        row["stime"] = DEMO_START + (i % 40) * cc.BLOCK_SECONDS
    evaluation = report()["cohorts"]["demo"]["evaluation"]
    out = cc.shadow_cluster_ci(rows, n_boot=300, report_counts=evaluation)
    m = out["metrics"]
    assert m["recall_diff"]["point"] == pytest.approx(m["candidate_recall"]["point"] - m["production_recall"]["point"])
    assert m["alert_ratio"]["point"] == pytest.approx(286 / 277)
    assert out["consistency"] == {"matches_online_report": True, "mismatches": []}
    assert out["counts"]["production"] == {"tp": 262, "fp": 15, "no_prediction_counted_as_negative": 0}
    evaluation["candidate_shadow"]["fp"] = 99
    bad = cc.shadow_cluster_ci(rows, n_boot=50, report_counts=evaluation)
    assert bad["consistency"]["matches_online_report"] is False


def test_demo_like_cohort_has_too_few_clusters():
    """Cohort demo: 1.000 event trong ~5 phút, không có srcip/dstip: time15 chỉ cho 1-2 cụm."""
    out = cc.shadow_cluster_ci(demo_like_rows(), n_boot=50)
    assert out["clusters"]["key"] == "time15" and out["clusters"]["clusters_total"] <= 2
    assert all(metric["status"] == "insufficient_clusters" for metric in out["metrics"].values())


@pytest.mark.parametrize("content, reason", [
    (None, "--shadow-events"),
    ("", "rỗng"),
    ('{"label": 1, "production_pred": 1}\n', "candidate_pred"),
    ('{"label": 1, "production_pred": 1, "candidate_pred": 1}\n', "khóa cụm"),
    ('{"label": 2, "production_pred": 1, "candidate_pred": 1, "stime": 1}\n', "label"),
])
def test_shadow_missing_or_bad_input_is_not_available(tmp_path, content, reason):
    path = None
    if content is not None:
        path = tmp_path / "s.jsonl"
        path.write_text(content, encoding="utf-8")
    out = cc.safe_shadow(path)
    assert out["status"] == "not_available" and reason in out["reason"] and out["affects_pass"] is False


def test_missing_file_and_unknown_format(tmp_path):
    assert "Không có file" in cc.safe_offline(tmp_path / "none.csv", T_R)["reason"]
    other = tmp_path / "x.parquet"
    other.write_text("x", encoding="utf-8")
    assert "không hỗ trợ" in cc.safe_offline(other, T_R)["reason"]
    assert cc.safe_offline(None, T_R)["status"] == "not_available"


def test_csv_and_jsonl_inputs_agree(tmp_path):
    rows = clustered_validation_rows(n_clusters=12, size=10)
    a = cc.safe_offline(write_csv(tmp_path / "v.csv", rows), 0.5, n_boot=100)
    b = cc.safe_offline(write_jsonl(tmp_path / "v.jsonl", rows), 0.5, n_boot=100)
    assert a["status"] == "computed" and a["metrics"] == b["metrics"]


# --------------------------------------------------------------------------------------------------------------
# Gate: luật pass không đổi


def strip_ci(result):
    out = copy.deepcopy(result)
    out["details"].pop("cluster_ci", None)
    return out


def test_gates_without_events_report_not_available_and_keep_rules():
    r3 = pg.gate_offline(registry(), CANDIDATE, ROOT)
    r5 = pg.gate_shadow_quality(report())
    assert r3["passed"] and r5["passed"]
    assert r3["details"]["cluster_ci"]["status"] == "not_available"
    assert r5["details"]["cluster_ci"]["status"] == "not_available"
    assert strip_ci(r3) == pg._gate_offline_rules(registry(), CANDIDATE, ROOT)
    assert strip_ci(r5) == pg._gate_shadow_quality_rules(report())


def test_r3_pass_unchanged_when_cluster_ci_says_target_not_proven(tmp_path):
    """Recall điểm đạt nhưng cận dưới CI cụm thấp hơn target: gate vẫn pass (chỉ báo cáo)."""
    rows = []
    for k in range(40):
        for j in range(30):
            attack = j < 25
            missed = attack and k == 0 and j < 5  # 5 attack trượt dồn trong 1 cụm: recall 0,995
            rows.append({"label": int(attack), "score": (0.1 if missed else 0.9) if attack else 0.2,
                         "stime": k * cc.BLOCK_SECONDS})
    path = write_jsonl(tmp_path / "v.jsonl", rows)
    evidence = tmp_path / "ev.json"
    evidence.write_text(json.dumps({"m": {"threshold": T_R, "recall": 995 / 1000}}), encoding="utf-8")
    reg = registry()
    reg["models"][1]["validation_evidence"] = {"file": "ev.json", "pointer": "/m"}
    without = pg.gate_offline(reg, CANDIDATE, tmp_path)
    with_ci = pg.gate_offline(reg, CANDIDATE, tmp_path, path)
    assert with_ci["passed"] and strip_ci(with_ci) == strip_ci(without)
    ci = with_ci["details"]["cluster_ci"]
    assert ci["status"] == "computed" and ci["threshold"] == T_R
    assert ci["metrics"]["recall"]["point"] == pytest.approx(995 / 1000)
    assert ci["informational_checks"]["recall_ci_lower_ge_target"] is False
    assert ci["consistency"]["matches"] is True


def test_r3_fail_unchanged_when_cluster_ci_is_present(tmp_path):
    evidence = tmp_path / "ev.json"
    evidence.write_text(json.dumps({"m": {"threshold": T_R, "recall": 0.99}}), encoding="utf-8")
    reg = registry()
    reg["models"][1]["validation_evidence"] = {"file": "ev.json", "pointer": "/m"}
    path = write_jsonl(tmp_path / "v.jsonl", clustered_validation_rows(n_clusters=10, size=10))
    without = pg.gate_offline(reg, CANDIDATE, tmp_path)
    with_ci = pg.gate_offline(reg, CANDIDATE, tmp_path, path)
    assert not with_ci["passed"] and with_ci["failures"] == without["failures"]
    assert with_ci["details"]["cluster_ci"]["status"] == "computed"


def test_r5_pass_and_fail_unchanged_with_events_and_errors(tmp_path, monkeypatch):
    rows = demo_like_rows()
    for i, row in enumerate(rows):
        row["stime"] = DEMO_START + (i % 40) * cc.BLOCK_SECONDS
    path = write_jsonl(tmp_path / "s.jsonl", rows)
    rep = report()
    with_ci = pg.gate_shadow_quality(rep, path)
    assert with_ci["passed"] and strip_ci(with_ci) == strip_ci(pg.gate_shadow_quality(rep))
    ci = with_ci["details"]["cluster_ci"]
    assert ci["status"] == "computed" and ci["consistency"]["matches_online_report"] is True
    assert ci["informational_checks"]["alert_ratio_ci_upper_le_max"] in (True, False)

    bad = report()
    bad["cohorts"]["demo"]["evaluation"]["candidate_shadow"]["fp"] = 60
    failing = pg.gate_shadow_quality(bad, path)
    assert not failing["passed"] and failing["failures"] == pg.gate_shadow_quality(bad)["failures"]

    def boom(*args, **kwargs):
        raise RuntimeError("lỗi giả")
    monkeypatch.setattr(cc, "shadow_cluster_ci", boom)
    errored = pg.gate_shadow_quality(rep, path)
    assert errored["passed"] and errored["details"]["cluster_ci"]["status"] == "error"


def test_run_gate_decision_identical_with_and_without_events(tmp_path):
    pinned = tmp_path / "seed-42"
    pinned.mkdir()
    src = ROOT / registry()["models"][1]["bundle_dir"]
    for name in ("manifest.json", "metadata.json"):
        (pinned / name).write_bytes((src / name).read_bytes())
    shadow = write_jsonl(tmp_path / "s.jsonl", demo_like_rows())
    validation = write_jsonl(tmp_path / "v.jsonl", clustered_validation_rows(n_clusters=10, size=10))
    plain = pg.run_gate(REGISTRY, CANDIDATE, CI_REPORT, pinned, root=ROOT, loader=fake_loader)
    rich = pg.run_gate(REGISTRY, CANDIDATE, CI_REPORT, pinned, root=ROOT, loader=fake_loader,
                       validation_events=validation, shadow_events=shadow)
    assert plain["decision"] == rich["decision"] == "eligible_for_promotion_pr"
    assert [(g["gate"], g["passed"], g["failures"]) for g in plain["gates"]] == \
        [(g["gate"], g["passed"], g["failures"]) for g in rich["gates"]]
    assert plain["inputs"]["shadow_events_sha256"] is None and rich["inputs"]["shadow_events_sha256"]
    md = pg.summary_markdown(rich)
    assert "theo cụm" in md and "insufficient_clusters" in md and "\u2014" not in md
    assert "not_available" in pg.summary_markdown(plain)


def test_cli_accepts_event_inputs(tmp_path, monkeypatch):
    shadow = write_jsonl(tmp_path / "s.jsonl", demo_like_rows())
    out = tmp_path / "d.json"
    monkeypatch.chdir(ROOT)
    calls = {}
    real = pg.run_gate

    def spy(*args, **kwargs):
        calls.update(kwargs)
        return real(*args, **{**kwargs, "loader": fake_loader, "root": ROOT})
    monkeypatch.setattr(pg, "run_gate", spy)
    assert pg.main(["gate", "--registry", str(REGISTRY), "--candidate", CANDIDATE, "--shadow-report", str(CI_REPORT),
                    "--shadow-events", str(shadow), "--output", str(out)]) == 0
    assert calls["shadow_events"] == shadow and calls["validation_events"] is None
    decision = json.loads(out.read_text(encoding="utf-8"))
    r5 = next(g for g in decision["gates"] if g["gate"] == "R5_shadow_quality")
    assert r5["details"]["cluster_ci"]["status"] == "computed"
