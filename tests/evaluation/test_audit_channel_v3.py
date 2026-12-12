"""Tests cho kênh lấy mẫu kiểm tra v3 (fixture tổng hợp nhỏ, không đọc dữ liệu thật)."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from evaluation import audit_channel_v3 as ch
from evaluation import audit_v3_study as st
from evaluation.audit_sampling import T_R, validation_half


def test_assign_cells_priority_disagreement_then_novelty_then_score():
    s0 = np.array([0.0005, 0.0005, 0.0005, 0.05, 0.3, 0.9])
    s3 = np.array([0.4, 0.0005, 0.4, 0.05, 0.3, 0.9])
    nov = np.array([0.1, 0.9, 0.9, 0.1, 0.1, 0.9])
    cells = ch.assign_cells(s0, s3, nov, T_R, d_cut=0.2, u_cut=0.5)
    names = [ch.FINE[c] if c < ch.FLAGGED else "flagged" for c in cells]
    assert names[0] == ("D", "low")
    assert names[1] == ("N", "low")
    assert names[2] == ("D", "low")  # cả hai điều kiện: D thắng
    assert names[3] == ("-", "mid")
    assert names[4] == ("-", "high")
    assert names[5] == "flagged"  # flow bị flag không vào tầng kiểm dù lạ
    no_d = ch.assign_cells(s0, None, nov, T_R, d_cut=None, u_cut=0.5)
    assert ch.FINE[no_d[0]] == ("-", "low") and ch.FINE[no_d[2]] == ("N", "low")


def test_tier_cuts_use_only_unflagged_flows():
    s0 = np.array([0.0, 0.0, 0.0, 0.0, 0.99])
    s3 = np.array([0.0, 0.1, 0.2, 0.3, 0.0])
    nov = np.array([1.0, 2.0, 3.0, 4.0, 100.0])
    cuts = ch.tier_cuts(s0, s3, nov, T_R, 0.75)
    assert cuts["u_cut"] == 4.0  # flow bị flag (nov 100) không ảnh hưởng
    assert cuts["d_cut"] == pytest.approx(0.3)
    assert ch.tier_cuts(s0, None, nov, T_R, 0.75)["d_cut"] is None


def test_design_map_partitions_disjoint():
    v3 = ch.design_map("v3_neyman")
    v2 = ch.design_map("v2")
    assert len(v3) == len(ch.FINE) == 9
    assert set(v3.tolist()) == {0, 1, 2, 3, 4}
    assert set(v2.tolist()) == {0, 1, 2}
    for i, (tier, score) in enumerate(ch.FINE):
        assert ch.DESIGN_STRATA["v2"][v2[i]] == score
        assert ch.DESIGN_STRATA["v3_neyman"][v3[i]] == (tier if tier in ("D", "N") else score)


@pytest.mark.parametrize("design", ch.DESIGNS)
@pytest.mark.parametrize("budget", [50, 1000, 20000])
def test_every_unflagged_stratum_has_positive_probability(design, budget):
    strata = ch.DESIGN_STRATA[design]
    N = np.array([[500, 480, 96000, 440, 90]], dtype=float)[:, -len(strata):]
    prev_n = np.zeros_like(N)
    prev_y = np.zeros_like(N)
    pi = ch.allocate(design, N, budget, prev_n if design == "v3_neyman" else None,
                     prev_y if design == "v3_neyman" else None)
    assert pi.shape == N.shape
    assert np.all(pi > 0) and np.all(pi <= 1)


def test_fixed_allocation_spends_budget_and_tier_shares():
    N = np.array([[500.0, 500.0, 96000.0, 440.0, 90.0]])
    pi = ch.alloc_v3_fixed(N, 1000)
    assert pi[0, 0] == pytest.approx(0.5) and pi[0, 1] == pytest.approx(0.5)
    assert float(np.sum(N * pi)) == pytest.approx(1000, rel=1e-6)


def test_neyman_allocation_proportional_to_s_and_respects_floor():
    N = np.array([[500.0, 500.0, 96000.0, 440.0, 90.0]])
    prev_n = [[250, 250, 400, 44, 45]]
    zero = np.zeros_like(N)
    quiet = ch.alloc_neyman(N, 1000, zero, prev_n=prev_n, prev_y=[[0, 0, 0, 0, 0]])
    hot = ch.alloc_neyman(N, 1000, zero, prev_n=prev_n, prev_y=[[0, 30, 0, 0, 0]])
    p = (np.array([0, 0, 0, 0, 0]) + 0.5) / (np.array(prev_n[0]) + 1.0)
    s = np.sqrt(p * (1 - p))
    assert quiet[0, 0] / quiet[0, 2] == pytest.approx(s[0] / s[2], rel=1e-6)  # n_h tỷ lệ N_h S_h
    assert hot[0, 1] > quiet[0, 1]
    floor = ch.neyman_floor(N, 1000)
    fixed = ch.alloc_v3_fixed(N, 1000)
    assert np.allclose(floor[0, [0, 1, 4]], fixed[0, [0, 1, 4]])
    assert np.allclose(floor[0, [2, 3]], 0.5 * fixed[0, [2, 3]])
    with_floor = ch.alloc_neyman(N, 1000, floor, prev_n=prev_n, prev_y=[[0, 30, 0, 0, 0]])
    assert np.all(with_floor >= floor - 1e-12)
    for pi in (quiet, hot, with_floor):
        assert float(np.sum(N * pi)) == pytest.approx(1000, rel=1e-4)
    # Kỳ đầu (không có lịch sử) = v3_fixed.
    assert np.allclose(ch.allocate("v3_neyman", N, 1000), fixed)


def test_neyman_floor_binds_when_budget_small_and_all_when_large():
    N = np.array([[500.0, 500.0, 96000.0, 440.0, 90.0]])
    floor = ch.neyman_floor(N, 1000)
    tiny = ch.alloc_neyman(N, 10, floor, [[1] * 5], [[0] * 5])
    assert np.allclose(tiny, floor)
    big = ch.alloc_neyman(N, 1e9, floor, [[1] * 5], [[0] * 5])
    assert np.allclose(big, 1.0)


def test_estimate_missed_bounds_and_recall_monotone():
    est = ch.estimate_missed([[1000, 100]], [[10, 50]], [[1, 5]], [[0.01, 0.5]])
    assert est["m"][0] == pytest.approx(1 / 0.01 + 5 / 0.5)
    assert est["found"][0] <= est["lo"][0] <= est["m"][0] <= est["hi"][0] <= 1100
    lo, hi = ch.recall_bounds(5000, est["lo"], est["hi"])
    assert lo[0] == pytest.approx(5000 / (5000 + est["hi"][0]))
    assert hi[0] == pytest.approx(5000 / (5000 + est["lo"][0]))
    with pytest.raises(ValueError):
        ch.estimate_missed([[10]], [[11]], [[0]], [[0.5]])
    with pytest.raises(ValueError):
        ch.estimate_missed([[10]], [[1]], [[0]], [[0.0]])


def test_uncapped_ci_not_wider_than_capped():
    args = ([[200, 50]], [[20, 50]], [[0, 10]], [[0.1, 1.0]])
    cap = ch.estimate_missed(*args, cap=True)
    alt = ch.estimate_missed(*args, cap=False)
    assert alt["hi"][0] - alt["lo"][0] <= cap["hi"][0] - cap["lo"][0] + 1e-9


def test_ht_unbiased_under_neyman_like_probabilities():
    rng = np.random.default_rng(1)
    N = np.array([400, 300, 50000])
    F = np.array([20, 5, 30])
    pi = np.array([0.5, 0.3, 0.004])
    sel = rng.binomial(np.broadcast_to(F, (20000, 3)), pi)
    m = ch.estimate_missed(np.broadcast_to(N, (20000, 3)), sel + 0, sel, np.broadcast_to(pi, (20000, 3)))["m"]
    se = m.std(ddof=1) / np.sqrt(len(m))
    assert abs(m.mean() - F.sum()) < 4 * se


def test_injected_flagged_attack_counts_in_recall_denominator():
    orig = {"attack": np.array([0] * 8 + [2, 100]), "benign": np.array([1000] * 9 + [10])}
    pa = np.zeros(10)
    pa[ch.FLAGGED] = 1.0  # mọi attack chèn bị flag
    pb = np.zeros(10)
    pb[6] = 1.0
    spec = ch.make_period(orig, pa, pb, k_attack=50, k_benign=20)
    pop = ch.draw_period(spec, np.random.default_rng(0), 3)
    assert np.all(pop["tp"] == 150)
    assert np.all(pop["ns3_attack"].sum(axis=1) == 0)
    assert np.all(pop["ns3_benign"][:, 6] == 20)
    pa2 = np.zeros(10)
    pa2[0] = 1.0  # attack chèn không bị flag, ở tầng D low
    pop2 = ch.draw_period(ch.make_period(orig, pa2, pb, 50, 0), np.random.default_rng(0), 2)
    assert np.all(pop2["tp"] == 100) and np.all(pop2["ns3_attack"][:, 0] == 50)


def _toy_periods(k_attack: int):
    orig = {"attack": np.array([0, 0, 1, 0, 0, 0, 0, 0, 3, 5000]),
            "benign": np.array([300, 2, 50, 200, 2, 2, 90000, 400, 80, 1300])}
    pa = np.zeros(10)
    pa[3] = 0.9
    pa[6] = 0.1
    pb = np.zeros(10)
    pb[3] = 0.5
    pb[6] = 0.5
    healthy = ch.make_period(orig, pa, pb, 0, 100)
    drop = ch.make_period(orig, pa, pb, k_attack, 100)
    return [healthy] * 3 + [drop] * 2


def test_run_chain_shapes_and_neyman_reacts_after_onset():
    periods = _toy_periods(90)
    out = ch.run_chain(periods, "v3_neyman", 1000, np.random.default_rng(3), 300)
    assert len(out) == 5
    assert out[3]["k_attack"] == 90
    assert out[3]["true_recall_mean"] < ch.RECALL_TARGET
    # phân bổ kỳ sau chốt từ số đếm kỳ trước: sàn của N giữ đúng 25% ngân sách theo N dự báo
    assert out[4]["design_N_hat_mean"]["N"] == pytest.approx(out[3]["N_mean"]["N"], abs=0.01)
    assert out[4]["pi_mean"]["N"] >= min(1.0, 250 / out[3]["N_mean"]["N"]) - 0.05
    s = ch.summarize_period(out[3], 300)
    assert 0 <= s["alarm"]["rate"] <= 1 and s["alarm"]["n"] == 300
    assert "alarm" in s and isinstance(s["alarm"]["cp95"], list)
    v2 = ch.run_chain(periods, "v2", 1000, np.random.default_rng(3), 300)
    assert set(v2[0]["pi_mean"]) == {"low", "mid", "high"}


def test_clopper_pearson_and_newcombe():
    lo, hi = ch.clopper_pearson(0, 2000)
    assert lo == 0 and 0 < hi < 0.002
    lo, hi = ch.clopper_pearson(2000, 2000)
    assert hi == 1 and lo > 0.998
    d = ch.newcombe_diff(1900, 2000, 100, 2000)
    assert d[0] > 0.8 and d[1] < 0.95


def test_plan_next_writes_probabilities(tmp_path):
    period = {"period_id": "p1", "unflagged_by_stratum": {"D": 500, "N": 480, "low": 96000, "mid": 440, "high": 90},
              "audited_by_stratum": {"D": 250, "N": 240, "low": 400, "mid": 44, "high": 45},
              "confirmed_positive_by_stratum": {"D": 0, "N": 3, "low": 0, "mid": 0, "high": 4}}
    path = tmp_path / "period.json"
    path.write_text(json.dumps(period), encoding="utf-8")
    out = tmp_path / "plan.json"
    assert ch.main(["plan", "--period", str(path), "--budget", "1000", "--output", str(out)]) == 0
    plan = json.loads(out.read_text(encoding="utf-8"))
    assert plan["history_used"] is True
    assert all(0 < p <= 1 for p in plan["inclusion_prob"].values())
    assert plan["expected_audited"] == pytest.approx(1000, rel=1e-3)
    bad = dict(period, confirmed_positive_by_stratum={"D": 300})
    with pytest.raises(ValueError):
        ch.plan_next(bad, 1000)


def _synthetic_data(seed: int = 0):
    rng = np.random.default_rng(seed)
    n = 6000
    ids = [f"r{i}" for i in range(n)]
    lab = (rng.random(n) < 0.05).astype(int)
    s0 = np.where(lab == 1, rng.beta(5, 1, n), rng.beta(0.3, 20, n))
    val = pd.DataFrame({"record_id": ids, "s_v0": s0, "s_v3": np.clip(s0 + rng.normal(0, 0.02, n), 0, 1),
                        "nov": rng.normal(0.4, 0.05, n), "label": lab, "half": validation_half(ids)})
    m = 300
    nl = (rng.random(m) < 0.8).astype(int)
    ns3 = pd.DataFrame({"event_id": [f"e{i}" for i in range(m)], "s_v0": rng.beta(0.5, 5, m) * 0.5,
                        "s_v3": rng.random(m) * 0.5, "nov": rng.normal(0.6, 0.05, m), "label": nl,
                        "scenario": np.where(nl == 1, "x", "benign")})
    return {"validation": val, "ns3": ns3}


def test_simulate_end_to_end_synthetic(tmp_path):
    rep = st.simulate(None, None, tmp_path, replicates=60, verify=False, data=_synthetic_data(),
                      budgets_vb=(250, 1000), budgets_1m=(1000, 2000))
    assert (tmp_path / "audit-sampling-v3.json").is_file()
    v = rep["verdicts"]
    assert v["primary"]["verdict"] in ("đạt", "trượt")
    assert set(v["guardrails"]) >= {"G1_false_alarm_per_period_upper_le_0.05", "G2_near_threshold_power_lb_ge_0.90",
                                     "G3_coverage_lb_ge_0.94", "false_retrain_over_horizon"}
    assert rep["sources"]["ns3_attack"]["flows"] > 0
    loaded = json.loads((tmp_path / "audit-sampling-v3.json").read_text(encoding="utf-8"))
    assert loaded["quantile"] == st.QUANTILE


def test_inject_count_matches_v2():
    assert st.inject_count(5009, 8, 0.981) == 89
    assert st.inject_count(5009, 8, 0.95) == 256


def test_novelty_model_fits_on_normal_rows_and_rejects_label_features():
    from evaluation import audit_v3_scoring as sc

    rng = np.random.default_rng(0)
    X = pd.DataFrame({"dur": rng.random(300), "proto": rng.choice(["tcp", "udp"], 300), "sbytes": rng.integers(0, 9, 300)})
    model = sc.NoveltyModel(["dur", "proto", "sbytes"], ["srcip", "dstip", "stime", "ltime", "label", "attack_cat"],
                            n_jobs=1).fit(X)
    s1 = model.score(X.head(20))
    s2 = sc.NoveltyModel(["dur", "proto", "sbytes"], ["srcip", "dstip", "stime", "ltime", "label", "attack_cat"],
                         n_jobs=1).fit(X).score(X.head(20))
    assert np.array_equal(s1, s2)  # random_state cố định: tái lập
    odd = pd.DataFrame({"dur": [50.0], "proto": ["icmp"], "sbytes": [10 ** 6]})
    assert model.score(odd)[0] > np.median(model.score(X))
    with pytest.raises(ValueError):
        sc.NoveltyModel(["dur", "label"], ["srcip", "dstip", "stime", "ltime", "label", "attack_cat"])
    with pytest.raises(ValueError):
        sc.compare("x", np.array([0.1]), np.array([0.2]))
    assert sc.compare("x", np.array([0.1]), np.array([0.1]))["ok"]
