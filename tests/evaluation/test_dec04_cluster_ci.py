"""Test nhẹ cho evaluation/dec04_cluster_ci.py và helper chung (dữ liệu giả, không cần dataset thật)."""
import numpy as np
import pandas as pd
import pytest

from evaluation import dec04_cluster_ci as k5
from evaluation import hgb_retrain_common as hc
from ml.experiments.threshold_sweep_b2 import max_recall_threshold, min_fpr_threshold


def test_weighted_thresholds_match_b_rules():
    rng = np.random.default_rng(1)
    scores = np.round(rng.random(3000), 3)  # có điểm hòa
    labels = (rng.random(3000) < 0.2).astype(int)
    assert hc.max_recall_threshold_w(scores, labels, 0.998) == max_recall_threshold(scores, labels, 0.998)
    assert hc.min_fpr_threshold_w(scores, labels, 0.0025) == min_fpr_threshold(scores, labels, 0.0025)[0]
    w = rng.integers(0, 4, 3000)
    expanded_s, expanded_l = np.repeat(scores, w), np.repeat(labels, w)
    assert hc.max_recall_threshold_w(scores, labels, 0.998, w) == max_recall_threshold(expanded_s, expanded_l, 0.998)
    assert hc.min_fpr_threshold_w(scores, labels, 0.0025, w) == min_fpr_threshold(expanded_s, expanded_l, 0.0025)[0]


def test_feature_guard_and_ttl_strata():
    with pytest.raises(ValueError):
        hc.feature_columns_ok(["sbytes", "srcip"])
    X = pd.DataFrame({"sttl": [62, 254, 31, 31, None], "dttl": [252, 0, 252, 29, 252]})
    assert list(hc.ttl_stratum(X)) == ["sttl_62", "sttl_254", "dttl_252", "other", "dttl_252"]


def _info(n=4000, seed=0):
    rng = np.random.default_rng(seed)
    period = np.where(np.arange(n) < n // 2, "P1", "P2")
    base = np.where(period == "P1", 1421900000.0, 1424200000.0)
    stime = base + rng.integers(0, 6 * 3600, n)
    src = rng.choice([f"10.0.0.{i}" for i in range(6)], n)
    dst = rng.choice([f"10.0.1.{i}" for i in range(4)], n)
    rid = [f"r{i}" for i in range(n)]
    info = pd.DataFrame({"record_id": rid, "period": period, "stime": stime, "srcip": src, "dstip": dst,
                         "label": (rng.random(n) < 0.15).astype(int),
                         "attack_cat": "Normal", "half": hc.validation_half(rid)})
    info.loc[info["label"] == 1, "attack_cat"] = rng.choice(list(hc.FAMILIES), int(info["label"].sum()))
    info.loc[3, "stime"] = np.nan
    info.loc[3, "period"] = "unknown"
    return info


def test_cluster_codes_are_within_one_period():
    info = _info()
    for scheme in ("iid", "time15", "time5", "time60", "session", "hostpair"):
        cc = k5.cluster_codes(info, scheme)
        frame = pd.DataFrame({"code": cc["codes"], "period": info["period"]})
        assert frame.groupby("code")["period"].nunique().max() == 1
        assert set(cc["cluster_period"]) == {"P1", "P2", "unknown"}
    assert len(k5.cluster_codes(info, "iid")["cluster_period"]) == len(info)
    t15 = k5.cluster_codes(info, "time15")
    assert len(t15["cluster_period"]) < 60
    session = k5.cluster_codes(info, "session")
    assert len(session["cluster_period"]) > len(t15["cluster_period"])
    # cặp host không thứ tự
    swapped = info.copy()
    swapped[["srcip", "dstip"]] = swapped[["dstip", "srcip"]].to_numpy()
    assert np.array_equal(k5.cluster_codes(swapped, "hostpair")["codes"], k5.cluster_codes(info, "hostpair")["codes"])


def test_draw_weights_preserves_cluster_count_per_stratum():
    info = _info()
    cc = k5.cluster_codes(info, "time15")
    rng = np.random.default_rng(0)
    w = k5.draw_weights(cc["codes"], cc["cluster_period"], rng)
    counts = np.bincount(cc["codes"], weights=w) / np.bincount(cc["codes"])
    for stratum in ("P1", "P2", "unknown"):
        members = cc["cluster_period"] == stratum
        assert np.isclose(counts[members].sum(), members.sum())


def test_seed_arrays_match_helpers():
    info = _info()
    rng = np.random.default_rng(3)
    scores = np.clip(info["label"].to_numpy() * 0.5 + rng.random(len(info)) * 0.6, 0, 1)
    lab, half, period = info["label"].to_numpy(), info["half"].to_numpy(), info["period"].to_numpy()
    arr = k5.SeedArrays(scores, lab, half, period)
    va = half == "V_A"
    w = rng.integers(0, 3, len(info)).astype(float)
    assert arr.t_R(w) == hc.max_recall_threshold_w(scores[va], lab[va], 0.998, w[va])
    assert arr.t_H(w) == hc.min_fpr_threshold_w(scores[va], lab[va], 0.0025, w[va])
    m = arr.metrics(np.ones(len(info)), 0.6, 0.9)
    vb = half == "V_B"
    assert np.isclose(m["recall_tR"], np.mean(scores[vb & (lab == 1)] >= 0.6))
    assert np.isclose(m["fpr_tH_P2"], np.mean(scores[vb & (lab == 0) & (period == "P2")] >= 0.9))


def test_cluster_ci_wider_than_iid_when_clusters_correlated():
    info = _info(n=6000, seed=5)
    cc = k5.cluster_codes(info, "time15")
    rng = np.random.default_rng(7)
    shift = rng.normal(0, 0.25, len(cc["cluster_period"]))[cc["codes"]]  # hiệu ứng chung theo cụm
    scores = {"full": {}, "no_ttl": {}}
    for s in (42, 43):
        noise = rng.normal(0, 0.05, len(info))
        base = np.where(info["label"] == 1, 0.8, 0.2) + shift + noise
        scores["full"][s] = 1 / (1 + np.exp(-6 * (base - 0.5)))
        scores["no_ttl"][s] = 1 / (1 + np.exp(-6 * (base - 0.5 + 0.01)))
    out = k5.run_core(info, scores, n_boot=60, schemes_primary=("iid", "time15", "session"),
                      schemes_sensitivity=("hostpair",), log=lambda *a: None)
    iid = out["summaries"]["iid"]["full"]["two_stage"]["fpr_tR"]["pooled"]["ci_95"]
    t15 = out["summaries"]["time15"]["full"]["two_stage"]["fpr_tR"]["pooled"]["ci_95"]
    assert (t15[1] - t15[0]) > (iid[1] - iid[0])
    assert out["decision"]["verdict"] in {"keep_dec04_binary_review", "needs_B_review"}
    assert set(out["paired_no_ttl_minus_full"]) == {"iid", "time15", "session"}
    assert out["comparison_to_iid"]["full"]["two_stage"]["time15"]["fpr_tR"]["design_effect_seed_mean"] > 1
    md = k5.summary_markdown({**out, "reproduction": {}})
    assert "Kết luận theo luật" in md


def test_decision_rule():
    def summ(lb, ub, point):
        return {"full": {"two_stage": {"recall_tR": {"pooled": {"ci_95": [lb, 1.0]}},
                                       "fpr_tH": {"pooled": {"ci_95": [0.0, ub]}, "seed_mean": {"point": point}}}}}
    keep = k5.decide({"time15": summ(0.995, 0.003, 0.0026), "session": summ(0.992, 0.0031, 0.0026)})
    assert keep["verdict"] == "keep_dec04_binary_review"
    low = k5.decide({"time15": summ(0.995, 0.003, 0.0026), "session": summ(0.985, 0.0031, 0.0026)})
    assert low["verdict"] == "needs_B_review" and not low["checks"]["recall_V_B_tR_cluster_lb_ge_0.990"]
    under = k5.decide({"time15": summ(0.995, 0.0024, 0.002), "session": summ(0.995, 0.0023, 0.002)})
    assert under["verdict"] == "needs_B_review" and not under["checks"]["t_H_exceeds_cap_cluster_ub_gt_0.0025"]
