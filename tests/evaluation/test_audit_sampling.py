"""Tests cho evaluation/audit_sampling.py trên dữ liệu tổng hợp có đáp án biết trước."""
from __future__ import annotations

import inspect
import json
from pathlib import Path

import numpy as np
import pytest

from evaluation import audit_sampling as aus

ROOT = Path(__file__).resolve().parents[2]

# Tổng thể tổng hợp: số flow không flag và số attack bị bỏ sót theo tầng (low, mid, high).
N_SYN = np.array([50_000, 2_000, 300])
F_SYN = np.array([5, 10, 30])
TP_SYN, FP_SYN = 4_000, 500


def test_protocol_declares_tool_and_rates():
    protocol = json.loads((ROOT / aus.PROTOCOL).read_text(encoding="utf-8"))
    assert protocol["tool"] == "evaluation/audit_sampling.py"
    assert tuple(protocol["rates"]) == aus.RATES
    assert protocol["replicates"]["count"] == aus.REPLICATES
    assert protocol["replicates"]["seed"] == aus.SEED
    assert protocol["inputs"]["scores"].split(" ")[0] == aus.DEFAULT_INPUTS["scores"]


def test_design_functions_take_no_labels():
    for fn in (aus.strata_of, aus.allocate, aus.audit_draw, aus.audit_u):
        params = set(inspect.signature(fn).parameters)
        assert not params & {"label", "labels", "y", "ground_truth", "attack_cat"}, fn.__name__


def test_strata_of_marks_flagged_and_cuts():
    scores = np.array([0.0, 0.0009, 0.001, 0.05, 0.1, 0.5, 0.6, 0.7])
    assert aus.strata_of(scores, 0.6).tolist() == ["low", "low", "mid", "mid", "high", "high", "flagged", "flagged"]


def test_allocate_srs_and_strat_budget():
    n_by = dict(zip(aus.STRATA, N_SYN.tolist()))
    assert set(aus.allocate(n_by, 0.01, "SRS").values()) == {0.01}
    for rate in aus.RATES:
        pi = aus.allocate(n_by, rate, "STRAT")
        assert all(0 < p <= 1 for p in pi.values())
        assert pi["high"] >= pi["mid"] >= pi["low"]
        expected = sum(pi[h] * n_by[h] for h in aus.STRATA)
        if pi["low"] > rate / aus.LOW_FLOOR_DIVISOR:
            assert expected == pytest.approx(rate * N_SYN.sum(), rel=1e-9)
    with pytest.raises(ValueError):
        aus.allocate(n_by, 0.0, "SRS")


def test_allocate_floor_keeps_low_stratum_positive():
    pi = aus.allocate({"low": 10, "mid": 1000, "high": 1000}, 0.01, "STRAT")
    assert pi["low"] == pytest.approx(0.001)


def test_estimate_hand_computed():
    out = aus.estimate(N={"low": 1000, "mid": 100, "high": 10}, n={"low": 10, "mid": 10, "high": 10},
                       y={"low": 0, "mid": 1, "high": 3}, pi={"low": 0.01, "mid": 0.1, "high": 1.0}, tp=87, fp=13)
    assert out["HT"]["fn"] == pytest.approx(13.0)
    assert out["Hajek"]["fn"] == pytest.approx(13.0)
    assert out["Hajek"]["recall"] == pytest.approx(87 / 100)
    assert out["Hajek"]["fpr"] == pytest.approx(13 / (13 + 1110 - 13))
    lo, hi = out["Hajek"]["recall_ci95"]
    assert lo <= out["Hajek"]["recall"] <= hi
    # Cận trên của recall không vượt recall khi FN = số attack đã thấy.
    assert hi <= 87 / (87 + 4) + 1e-12
    assert out["naive_alert_only_recall"] == 1.0
    with pytest.raises(ValueError):
        aus.estimate(N={"low": 5}, n={"low": 6}, y={"low": 0}, pi={"low": 1.0}, tp=1, fp=0)


@pytest.mark.parametrize("design", aus.DESIGNS)
def test_ht_unbiased_on_synthetic(design):
    pi = aus.allocate(dict(zip(aus.STRATA, N_SYN.tolist())), 0.01, design)
    cell = aus.simulate_cell(N_SYN, F_SYN, np.array([pi[h] for h in aus.STRATA]), TP_SYN, FP_SYN,
                             np.random.default_rng(7), replicates=20_000)
    est = cell["estimators"]["HT"]
    assert abs(est["fn_bias"]) <= 4 * est["fn_bias_mc_se"]
    # Hajek gần không chệch (ratio estimator): chệch nhỏ so với sai số chuẩn của nó.
    hj = cell["estimators"]["Hajek"]
    assert abs(hj["fn_bias"]) <= 4 * hj["fn_bias_mc_se"]


def test_naive_estimators_are_biased():
    pi = aus.allocate(dict(zip(aus.STRATA, N_SYN.tolist())), 0.01, "STRAT")
    cell = aus.simulate_cell(N_SYN, F_SYN, np.array([pi[h] for h in aus.STRATA]), TP_SYN, FP_SYN,
                             np.random.default_rng(11), replicates=5_000)
    true_fn = F_SYN.sum()
    est = cell["estimators"]
    assert est["naive_alert_only"]["recall_mean"] == 1.0 > cell["true"]["recall"]
    # Tầng high được kiểm toàn bộ (30 attack), tầng low/mid chỉ một phần: đếm thô bỏ sót phần còn lại.
    assert est["naive_unweighted_found"]["fn_mean"] < 0.8 * true_fn
    # Tầng high (tỷ lệ attack cao) được kiểm dày hơn: tỷ lệ không trọng số thổi phồng FN.
    assert est["naive_unweighted_rate"]["fn_mean"] > 2 * true_fn


def test_korn_graubard_coverage_on_synthetic():
    pi = aus.allocate(dict(zip(aus.STRATA, N_SYN.tolist())), 0.05, "STRAT")
    cell = aus.simulate_cell(N_SYN, F_SYN, np.array([pi[h] for h in aus.STRATA]), TP_SYN, FP_SYN,
                             np.random.default_rng(3), replicates=4_000)
    assert cell["intervals"]["Hajek_korn_graubard"]["recall_coverage"] >= 0.90


def test_korn_graubard_zero_found_has_positive_upper():
    lo, hi = aus.korn_graubard(np.array([0.0]), np.array([0.0]), 10_000.0, np.array([100.0]), np.array([100.0]))
    assert lo[0] == 0.0
    assert hi[0] == pytest.approx(10_000 * (1 - 0.025 ** (1 / 100)), rel=1e-6)


def test_noisy_analyst_inflates_fn():
    pi = aus.allocate(dict(zip(aus.STRATA, N_SYN.tolist())), 0.01, "SRS")
    cell = aus.simulate_cell(N_SYN, F_SYN, np.array([pi[h] for h in aus.STRATA]), TP_SYN, FP_SYN,
                             np.random.default_rng(5), replicates=5_000, sensitivity=0.9, false_attack_rate=0.001)
    expected = 0.9 * F_SYN.sum() + 0.001 * (N_SYN - F_SYN).sum()
    assert cell["estimators"]["HT"]["fn_mean"] == pytest.approx(expected, rel=0.05)


def test_audit_draw_is_deterministic_and_matches_probability():
    salt = b"test-salt-not-secret"
    ids = [f"e{i}" for i in range(20_000)]
    scores = np.where(np.arange(20_000) % 10 == 0, 0.9, 0.0)
    pi = {"low": 0.05, "mid": 0.5, "high": 1.0}
    rows = aus.audit_draw(salt, "run-1", ids, scores, 0.6, pi)
    assert len(rows) == 18_000  # flow đã flag không vào mẫu
    assert rows == aus.audit_draw(salt, "run-1", ids, scores, 0.6, pi)
    share = np.mean([r["selected"] for r in rows])
    assert share == pytest.approx(0.05, abs=0.006)
    assert all(r["inclusion_prob"] == 0.05 and r["stratum"] == "low" for r in rows)
    other = aus.audit_draw(b"other-salt", "run-1", ids, scores, 0.6, pi)
    assert [r["selected"] for r in rows] != [r["selected"] for r in other]
    with pytest.raises(ValueError):
        aus.audit_u(b"", "run-1", "e1")


def test_production_path_unbiased_over_salts():
    """Chọn bằng HMAC trên từng flow rồi ước lượng: trung bình qua nhiều salt khớp số attack bỏ sót thật."""
    rng = np.random.default_rng(1)
    n_flows = 3_000
    scores = np.concatenate([np.zeros(2_700), np.full(250, 0.05), np.full(50, 0.3)])
    labels = np.concatenate([rng.random(2_700) < 0.002, rng.random(250) < 0.04, rng.random(50) < 0.3]).astype(int)
    ids = [f"e{i}" for i in range(n_flows)]
    strata = aus.strata_of(scores, 0.6)
    N = {h: int(np.sum(strata == h)) for h in aus.STRATA}
    true_fn = int(labels.sum())
    pi = aus.allocate(N, 0.05, "STRAT")
    label_of = dict(zip(ids, labels))
    estimates = []
    for k in range(300):
        rows = aus.audit_draw(f"salt-{k}".encode(), "run", ids, scores, 0.6, pi)
        n = {h: 0 for h in aus.STRATA}
        y = {h: 0 for h in aus.STRATA}
        for r in rows:
            if r["selected"]:
                n[r["stratum"]] += 1
                y[r["stratum"]] += label_of[r["event_id"]]
        estimates.append(aus.estimate(N, n, y, pi, tp=100, fp=10)["HT"]["fn"])
    estimates = np.asarray(estimates)
    se = estimates.std(ddof=1) / np.sqrt(len(estimates))
    assert abs(estimates.mean() - true_fn) <= 4 * se


def test_minimum_rate_rule_picks_smallest_passing():
    def cell(rate, cov, rmse, width):
        return {"population": "V_B", "operating_point": "t_R", "analyst": "perfect", "design": "SRS", "rate": rate,
                "audited": {"expected": rate * 1000},
                "intervals": {"Hajek_korn_graubard": {"recall_coverage": cov, "recall_width_median": width}},
                "estimators": {"Hajek": {"recall_rmse": rmse}}}
    cells = [cell(0.01, 0.99, 0.001, 0.004), cell(0.001, 0.80, 0.001, 0.004), cell(0.005, 0.95, 0.002, 0.005)]
    out = aus.minimum_rate(cells, "SRS")
    assert out["minimum_rate"] == 0.005
    assert aus.minimum_rate(cells[1:2], "SRS")["minimum_rate"] is None
