"""Tests cho evaluation/audit_channel.py (protocol audit-sampling.v2) trên dữ liệu tổng hợp."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from evaluation import audit_channel as ac

ROOT = Path(__file__).resolve().parents[2]

N_SYN = np.array([50_000, 2_000, 300])
TP_SYN, FP_SYN = 4_000, 500


def _period(**overrides):
    period = {
        "period_id": "p1",
        "design_version": "soc-audit-sampling-v2",
        "threshold": 0.6,
        "unflagged_by_stratum": {"low": 50_000, "mid": 2_000, "high": 300},
        "inclusion_prob": {"low": 0.004, "mid": 0.1, "high": 0.5},
        "alerts": {"tp": TP_SYN, "fp": FP_SYN},
        "audited_by_stratum": {"low": 200, "mid": 200, "high": 150},
        "confirmed_positive_by_stratum": {"low": 0, "mid": 0, "high": 0},
    }
    period.update(overrides)
    return period


def _audit(event_id, stratum, *verdicts):
    return {"event_id": event_id, "stratum": stratum,
            "verdicts": [{"reviewer_id": r, "verdict": v} for r, v in verdicts]}


def test_protocol_matches_constants():
    protocol = json.loads((ROOT / ac.PROTOCOL).read_text(encoding="utf-8"))
    assert protocol["protocol_version"] == ac.PROTOCOL_VERSION
    assert tuple(protocol["rates"]) == ac.RATES
    assert protocol["replicates"]["count"] == ac.REPLICATES
    assert protocol["replicates"]["seed_base"] == ac.SEED_BASE
    assert protocol["monitoring_rule"]["recall_target"] == ac.RECALL_TARGET
    s4 = protocol["scenarios"]["S4_volume_curve"]
    assert tuple(s4["volumes_flows_per_day"]) == ac.VOLUMES
    assert tuple(s4["budgets_expected_audited"]) == ac.BUDGETS
    assert ac.NS3_SHA256 in protocol["inputs"]["ns3_missed_scores"]


def test_classify_audit_requires_two_distinct_reviewers():
    assert ac.classify_audit(_audit("e", "low", ("u1", "attack"), ("u2", "attack"))) == "confirmed"
    assert ac.classify_audit(_audit("e", "low", ("u1", "attack"), ("u1", "attack"))) == "pending_second_review"
    assert ac.classify_audit(_audit("e", "low", ("u1", "attack"))) == "pending_second_review"
    assert ac.classify_audit(_audit("e", "low", ("u1", "attack"), ("u2", "benign"))) == "disputed"
    assert ac.classify_audit(_audit("e", "low", ("u1", "benign"))) == "negative"
    assert ac.classify_audit(_audit("e", "low", ("u1", "unsure"))) == "unsure"
    assert ac.classify_audit({"event_id": "e", "stratum": "low", "verdicts": []}) == "not_reviewed"
    with pytest.raises(ValueError):
        ac.classify_audit(_audit("e", "low", ("u1", "maybe")))


def test_status_no_positive_no_alarm_and_not_certified():
    status = ac.period_status(_period())
    assert status["schema"] == ac.STATUS_SCHEMA
    assert status["status"] == "ok" and status["alarm"] is False
    assert status["recommend_retrain"] is False and status["low_stratum_positive"] is False
    assert status["estimate"]["fn_hat"] == 0
    assert status["estimate"]["recall_ci95"][1] == 1.0
    assert any("không phải chứng nhận" in r for r in status["reasons"])


def test_status_alarm_from_confirmed_high_positives():
    period = _period(confirmed_positive_by_stratum={"low": 0, "mid": 0, "high": 40})
    status = ac.period_status(period)
    assert status["alarm"] is True and status["status"] == "alarm"
    assert status["estimate"]["fn_hat"] == pytest.approx(80.0)
    # Cận dưới FN không nhỏ hơn số positive đã xác nhận.
    assert status["estimate"]["fn_ci95"][0] >= 40
    assert status["recommend_retrain"] is False  # không có kỳ trước, không có PSI


def test_recommend_retrain_rules():
    alarm_period = _period(confirmed_positive_by_stratum={"low": 0, "mid": 0, "high": 40})
    prev_alarm = {"period_id": "p0", "alarm": True}
    prev_ok = {"period_id": "p0", "alarm": False}
    assert ac.period_status(alarm_period, prev_alarm)["recommend_retrain"] is True
    assert ac.period_status(alarm_period, prev_ok, psi_max=0.2)["recommend_retrain"] is True
    assert ac.period_status(alarm_period, prev_ok, psi_max=0.19)["recommend_retrain"] is False
    assert ac.period_status(alarm_period, None, psi_max=None)["recommend_retrain"] is False
    # Không báo động thì không bật cờ, kể cả PSI cao và kỳ trước báo động.
    assert ac.period_status(_period(), prev_alarm, psi_max=0.9)["recommend_retrain"] is False


def test_low_stratum_positive_warning_alone_does_not_retrain():
    period = _period(confirmed_positive_by_stratum={"low": 1, "mid": 0, "high": 0})
    status = ac.period_status(period, {"period_id": "p0", "alarm": True}, psi_max=0.5)
    assert status["low_stratum_positive"] is True
    assert status["estimate"]["fn_hat"] == pytest.approx(250.0)
    if not status["alarm"]:
        assert status["recommend_retrain"] is False


def test_status_from_audit_records_counts_only_confirmed():
    audits = [_audit("a", "high", ("u1", "attack"), ("u2", "attack")),
              _audit("b", "high", ("u1", "attack")),
              _audit("c", "mid", ("u1", "attack"), ("u2", "benign")),
              _audit("d", "low", ("u1", "benign")),
              _audit("e", "low", ("u1", "unsure")),
              {"event_id": "f", "stratum": "low", "verdicts": []}]
    period = _period(audits=audits)
    period.pop("audited_by_stratum")
    period.pop("confirmed_positive_by_stratum")
    status = ac.period_status(period)
    assert status["confirmed_positive_by_stratum"] == {"low": 0, "mid": 0, "high": 1}
    assert status["audited_by_stratum"] == {"low": 2, "mid": 1, "high": 2}
    assert (status["pending_second_review"], status["disputed"], status["unsure"], status["not_reviewed"]) == (1, 1, 1, 1)
    assert status["estimate"]["fn_hat"] == pytest.approx(2.0)
    with pytest.raises(ValueError):
        ac.period_status(dict(period, audits=audits + [audits[0]]))


def test_status_handles_empty_stratum_in_period():
    period = _period(unflagged_by_stratum={"low": 50_000, "mid": 0, "high": 300},
                     inclusion_prob={"low": 0.004, "mid": 0.0, "high": 0.5},
                     audited_by_stratum={"low": 200, "mid": 0, "high": 0},
                     confirmed_positive_by_stratum={"low": 0, "mid": 0, "high": 0})
    status = ac.period_status(period)
    assert status["status"] == "ok"
    with pytest.raises(ValueError):
        ac.period_status(_period(inclusion_prob={"low": 0.0, "mid": 0.1, "high": 0.5}))
    with pytest.raises(ValueError):
        ac.period_status(_period(confirmed_positive_by_stratum={"low": 300, "mid": 0, "high": 0}))


def test_insufficient_data_when_no_tp_and_no_positive():
    status = ac.period_status(_period(alerts={"tp": 0, "fp": 3}))
    assert status["status"] == "insufficient_data" and status["alarm"] is False


def test_psi_from_monitor_report(tmp_path):
    report = {"cohorts": {"demo": {"drift_windows": [{"max_psi": 0.05}, {"max_psi": 0.31}]},
                          "shifted": {"drift_windows": [{"max_psi": 0.9}, {"max_psi": None}]}}}
    path = tmp_path / "online-report.json"
    path.write_text(json.dumps(report))
    assert ac.psi_from_monitor_report(path) == pytest.approx(0.9)
    assert ac.psi_from_monitor_report(path, "demo") == pytest.approx(0.31)
    path.write_text(json.dumps({"cohorts": {}}))
    assert ac.psi_from_monitor_report(path) is None


def test_cli_status_writes_file(tmp_path):
    period = tmp_path / "period.json"
    period.write_text(json.dumps(_period(confirmed_positive_by_stratum={"low": 0, "mid": 0, "high": 40})))
    prev = tmp_path / "prev.json"
    prev.write_text(json.dumps({"period_id": "p0", "alarm": True}))
    out = tmp_path / "status" / "audit-status.json"
    assert ac.main(["status", "--period", str(period), "--previous-status", str(prev), "--output", str(out)]) == 0
    status = json.loads(out.read_text())
    assert status["alarm"] is True and status["recommend_retrain"] is True
    assert status["previous_period"] == {"period_id": "p0", "alarm": True}


def test_ht_unbiased_with_srs_empty_strata_where_hajek_is_not():
    F = np.array([0, 0, 30])
    pi = np.array([0.002, 0.002, 0.002])
    cell = ac.simulate_alarm_cell(N_SYN, F, TP_SYN, FP_SYN, pi, np.random.default_rng(1), replicates=20_000)
    assert cell["empty_stratum_rate_by_stratum"]["high"] > 0.4
    assert abs(cell["ht"]["fn_bias"]) <= 3 * cell["ht"]["fn_bias_mc_se"]
    assert cell["hajek_v1"]["fn_bias"] < -3 * cell["hajek_v1"]["fn_bias_mc_se"]


def test_full_audit_alarm_is_deterministic():
    F = np.array([0, 0, 60])  # recall 4000/4060 < 0,995
    cell = ac.simulate_alarm_cell(N_SYN, F, TP_SYN, FP_SYN, np.ones(3), np.random.default_rng(2), replicates=200)
    assert cell["alarm_rate"] == 1.0 and cell["ci_coverage"] == 1.0
    F_ok = np.array([0, 0, 5])
    cell = ac.simulate_alarm_cell(N_SYN, F_ok, TP_SYN, FP_SYN, np.ones(3), np.random.default_rng(3), replicates=200)
    assert cell["alarm_rate"] == 0.0


def test_injection_shifts_truth_and_strata():
    F = np.array([0, 0, 0])
    cell = ac.simulate_alarm_cell(N_SYN, F, TP_SYN, FP_SYN, np.full(3, 0.01), np.random.default_rng(4),
                                  replicates=2000, inject_k=100, inject_probs=np.array([1.0, 0.0, 0.0]))
    assert cell["true"]["fn_mean"] == 100
    assert cell["true"]["injected_mean_by_stratum"] == {"low": 100.0, "mid": 0.0, "high": 0.0}
    assert cell["true"]["unflagged_mean"] == N_SYN.sum() + 100
    assert abs(cell["ht"]["fn_bias"]) <= 3 * cell["ht"]["fn_bias_mc_se"]


def test_noisy_single_raises_false_alarm_vs_double():
    F = np.array([0, 0, 5])
    pi = np.array([0.02, 0.2, 1.0])
    single = ac.simulate_alarm_cell(N_SYN, F, TP_SYN, FP_SYN, pi, np.random.default_rng(5), 2000,
                                    sensitivity=0.9, false_attack_rate=0.001)
    double = ac.simulate_alarm_cell(N_SYN, F, TP_SYN, FP_SYN, pi, np.random.default_rng(5), 2000,
                                    sensitivity=0.81, false_attack_rate=1e-6)
    assert single["alarm_rate"] > double["alarm_rate"]
    assert single["low_stratum_positive_rate"] > double["low_stratum_positive_rate"]


def test_inject_count_and_scaling():
    assert ac.inject_count(5009, 8, 0.981) == 89
    assert ac.inject_count(100, 50, 0.99) == 0
    base = {"N": np.array([1000, 10, 3]), "F": np.array([0, 1, 3]), "tp": 50, "fp": 7, "inject_k": 4}
    scaled = ac.scale_population(base, 2.5)
    assert scaled["N"].tolist() == [2500, 25, 8] and scaled["F"].tolist() == [0, 2, 8]
    assert (scaled["tp"], scaled["fp"], scaled["inject_k"]) == (125, 18, 10)


def test_ns3_stratum_counts(tmp_path):
    path = tmp_path / "scores.jsonl"
    rows = [{"event_id": "a", "score": 0.0001, "flagged": 0, "scenario": "x", "is_attack": 1},
            {"event_id": "b", "score": 0.05, "flagged": 0, "scenario": "x", "is_attack": 1},
            {"event_id": "c", "score": 0.2, "flagged": 0, "scenario": "x", "is_attack": 1},
            {"event_id": "d", "score": 0.9, "flagged": 1, "scenario": "x", "is_attack": 1},
            {"event_id": "e", "score": 0.0001, "flagged": 0, "scenario": "benign", "is_attack": 0}]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    with pytest.raises(ValueError):
        ac.ns3_stratum_counts(path)
    out = ac.ns3_stratum_counts(path, verify=False)
    assert out["by_stratum"] == {"low": 1, "mid": 1, "high": 1} and out["missed_attack_flows"] == 3
