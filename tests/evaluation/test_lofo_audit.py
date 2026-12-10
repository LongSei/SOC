"""Test nhẹ cho evaluation/lofo_audit.py với dữ liệu giả (không cần dataset thật, chạy được trong CI)."""
import math

import numpy as np
import pandas as pd
import pytest

from evaluation import lofo_audit as lo

FAMILIES = ("Alpha", "Beta", "Gamma")
FEATURES = ["sport", "dsport", "proto", "sttl", "dttl", "ct_state_ttl", "sbytes", "dur", "stcpb", "dtcpb"]
FORBIDDEN = ["srcip", "dstip", "stime", "ltime", "label", "attack_cat"]


def _rows(rng, n, cat, label):
    base = {"Normal": 0.0, "Alpha": 3.0, "Beta": 6.0, "Gamma": 9.0}[cat]
    return pd.DataFrame({
        "sport": rng.integers(1024, 65535, n), "dsport": rng.choice([80, 443, 53], n),
        "proto": rng.choice(["tcp", "udp"] if label == 0 else ["tcp", "ospf"], n),
        "sttl": rng.choice([31, 62] if label == 0 else [254, 62], n), "dttl": rng.choice([29, 252], n),
        "ct_state_ttl": rng.integers(0, 3, n), "sbytes": rng.normal(base, 1.0, n).round(2),
        "dur": rng.exponential(1.0 + base, n).round(3), "stcpb": rng.integers(0, 10**6, n),
        "dtcpb": rng.integers(0, 10**6, n),
    }), pd.DataFrame({"label": label, "attack_cat": cat}, index=range(n))


def _split(rng, sizes, with_half):
    xs, infos = [], []
    for cat, n in sizes.items():
        x, info = _rows(rng, n, cat, 0 if cat == "Normal" else 1)
        xs.append(x)
        infos.append(info)
    X = pd.concat(xs, ignore_index=True)
    info = pd.concat(infos, ignore_index=True)
    info["record_id"] = [f"r{i}" for i in range(len(info))]
    info["period"] = np.where(np.arange(len(info)) % 3 == 0, "P2", "P1")
    if with_half:
        info["half"] = lo.validation_half(info["record_id"])
    return X, info


@pytest.fixture(scope="module")
def data():
    rng = np.random.default_rng(0)
    tr_X, tr_i = _split(rng, {"Normal": 3000, "Alpha": 200, "Beta": 200, "Gamma": 200}, False)
    va_X, va_i = _split(rng, {"Normal": 2000, "Alpha": 120, "Beta": 120, "Gamma": 120}, True)
    va_i["record_id"] = ["v" + r for r in va_i["record_id"]]
    va_i["half"] = lo.validation_half(va_i["record_id"])
    # Một cặp vector trùng chéo họ trong validation: dòng Beta đầu tiên lấy đúng vector của dòng Alpha đầu tiên.
    a0 = va_i.index[va_i["attack_cat"] == "Alpha"][0]
    b0 = va_i.index[va_i["attack_cat"] == "Beta"][0]
    va_X.loc[b0] = va_X.loc[a0]
    return {"train_X": tr_X, "train_info": tr_i, "validation_X": va_X, "validation_info": va_i, "a0": a0, "b0": b0}


def test_period_and_half_rules():
    out = lo.period_of(pd.Series(["1421900000", "1424200000", "", "x"]))
    assert list(out) == ["P1", "P2", "unknown", "unknown"]
    halves = lo.validation_half(["1", "2", "3", "4"])
    assert set(halves) <= {"V_A", "V_B"}


def test_variant_features_ttl_and_forbidden():
    feats = lo.variant_features(FEATURES)
    assert [c for c in feats["full"] if c not in feats["no_ttl"]] == list(lo.TTL_COLUMNS)
    with pytest.raises(ValueError):
        lo.variant_features(FEATURES + ["attack_cat"])
    with pytest.raises(ValueError):
        lo.variant_features([c for c in FEATURES if c != "sttl"])


def test_vector_keys_nan_and_dtype_consistent():
    a = pd.DataFrame({"x": [1, 2], "s": ["tcp", "udp"]})
    b = pd.DataFrame({"x": [1.0, np.nan], "s": ["tcp", None]})
    ka, kb = lo.vector_keys([a, b], ["x", "s"])
    assert ka[0] == kb[0]
    assert ka[1] != kb[1]
    c = pd.DataFrame({"x": [np.nan], "s": [None]})
    kb2, kc = lo.vector_keys([b, c], ["x", "s"])
    assert kb2[1] == kc[0]


def test_strata_cross_family_tier(data):
    base = FEATURES
    ktr, kva = lo.vector_keys([data["train_X"], data["validation_X"]], base)
    near = [c for c in base if c not in lo.NEAR_DROP_COLUMNS]
    ntr, nva = lo.vector_keys([data["train_X"], data["validation_X"]], near)
    strata = lo.compute_strata(data["train_info"], data["validation_info"], ktr, kva, ntr, nva)
    assert strata["tier"][data["a0"]] == "b" and strata["tier"][data["b0"]] == "b"
    attacks = data["validation_info"]["label"].to_numpy() == 1
    assert (strata["tier"][attacks] == "a").sum() == attacks.sum() - 2
    assert (strata["tier"][~attacks] == "").all()
    assert not strata["literal_train_match"].any()
    elig = lo.eligibility(data["validation_info"], strata, kva, FAMILIES, min_unique=10)
    for family in FAMILIES:
        e = elig[family]
        assert e["tier_a_rows"] + e["tier_b_rows"] == e["V_B_rows"]
        assert e["eligible"]


def test_cap_threshold_and_budget():
    benign = np.array([0.9, 0.8, 0.8, 0.5, 0.1])
    t = lo.cap_threshold(benign, 1)
    assert np.sum(benign >= t) == 1
    t2 = lo.cap_threshold(benign, 2)
    assert np.sum(benign >= t2) == 1  # điểm hòa ở biên bị loại hết, FP thêm có thể nhỏ hơn cap
    assert lo.cap_threshold(benign, 5) == -math.inf
    assert lo.budget_count(9999) == 9 and lo.budget_count(10000) == 10


def test_fold_thresholds_budget_and_known_only():
    rng = np.random.default_rng(1)
    n = 4000
    labels = np.r_[np.zeros(3000, int), np.ones(1000, int)]
    cats = np.r_[["Normal"] * 3000, ["Alpha"] * 500, ["Beta"] * 500]
    half = np.where(np.arange(n) % 2 == 0, "V_A", "V_B")
    scores = np.where(labels == 1, rng.uniform(0.6, 1.0, n), rng.uniform(0.0, 0.7, n))
    scores[(cats == "Beta")] = rng.uniform(0.0, 0.3, 500)  # họ bị bỏ, điểm thấp
    nov = {"if": rng.uniform(0, 1, n)}
    th = lo.fold_thresholds(scores, labels, cats, half, "Beta", nov)
    va_known = (half == "V_A") & (cats == "Alpha")
    assert np.mean(scores[va_known] >= th["t_R"]) >= lo.T_R_TARGET_V_A
    benign_va = (half == "V_A") & (labels == 0)
    fp0 = np.sum(scores[benign_va] >= th["t_R"])
    assert th["budget_fp_V_A"] == math.floor(0.001 * benign_va.sum())
    assert np.sum(scores[benign_va] >= th["t_M"]) <= fp0 + th["budget_fp_V_A"]
    assert th["t_M"] <= th["t_R"]
    flags = lo.detector_flags(scores, nov, th)
    assert np.sum(flags["hgb_or_if"] & benign_va) <= fp0 + th["budget_fp_V_A"]


def test_bootstrap_paired_and_deterministic():
    keys = np.array([1, 1, 2, 3, 3, 3, 4], dtype=np.uint64)
    flags = {"hgb_or_if": np.array([1, 1, 0, 1, 1, 1, 0], bool), "hgb_t_M": np.array([0, 0, 0, 1, 1, 1, 0], bool)}
    table = lo.cluster_table(keys, flags)
    assert list(table["rows"]) == [2, 1, 3, 1]
    tables = {"Alpha": table, "Beta": lo.cluster_table(keys, {k: ~v for k, v in flags.items()})}
    one = lo.macro_and_bootstrap(tables, ["hgb_or_if", "hgb_t_M"], n_boot=300)
    two = lo.macro_and_bootstrap(tables, ["hgb_or_if", "hgb_t_M"], n_boot=300)
    assert one == two
    expected = np.mean([5 / 7, 2 / 7]) - np.mean([3 / 7, 4 / 7])
    assert one["difference"]["point"] == pytest.approx(expected)
    assert one["difference"]["ci_95"][0] <= one["difference"]["point"] <= one["difference"]["ci_95"][1]


def test_decide_rule():
    agg = {"families": ["A", "B", "C"], "difference": {"point": 0.06, "ci_95": [0.01, 0.1]}}
    ok = lo.decide(agg, {"mean": 0.001}, {"mean": 0.002})
    assert ok["verdict"] == "recommend_novelty"
    assert lo.decide(agg, {"mean": 0.002}, {"mean": 0.002})["verdict"] == "negative"
    assert lo.decide(agg, {"mean": 0.001}, {"mean": 0.003})["verdict"] == "negative"
    weak = {"families": ["A", "B", "C"], "difference": {"point": 0.06, "ci_95": [-0.01, 0.1]}}
    assert lo.decide(weak, {"mean": 0.001}, {"mean": 0.002})["failed"] == ["macro_gain_ci_low_gt_0"]
    assert lo.decide({"families": ["A"], "difference": None}, {"mean": 0}, {"mean": 0})["verdict"] == "not_evaluable"


def test_run_core_end_to_end(data):
    from sklearn.ensemble import HistGradientBoostingClassifier

    template = HistGradientBoostingClassifier(max_iter=15, categorical_features="from_dtype", class_weight="balanced")
    core_data = {k: data[k] for k in ("train_X", "train_info", "validation_X", "validation_info")}
    report = lo.run_core(core_data, template, FEATURES, FORBIDDEN, families=FAMILIES, knn_sample=500,
                         min_unique=10, n_boot=50, n_jobs=1, log=lambda *_: None)
    assert set(report["variants"]) == {"full", "no_ttl"}
    full = report["variants"]["full"]
    assert full["n_features"] == len(FEATURES) and report["variants"]["no_ttl"]["n_features"] == len(FEATURES) - 3
    assert set(full["folds"]) == set(FAMILIES)
    fold = full["folds"]["Alpha"]
    assert fold["train_attacks"] == 400  # Alpha bị bỏ khỏi train
    held = fold["metrics"]["hgb_or_if"]["held_out"]
    assert held["a_unique"]["n"] + held["b_cross"]["n"] == held["all"]["n"]
    assert fold["metrics"]["hgb_or_if"]["V_A_fp"] <= fold["thresholds"]["fp_V_A_at_t_R"] + fold["thresholds"]["budget_fp_V_A"]
    assert full["decision"]["verdict"] in {"recommend_novelty", "negative", "not_evaluable"}
    assert "_raw_scores" in report and "full__hgb__Alpha" in report["_raw_scores"]
    md = lo.summary_markdown({"protocol": "p", "protocol_sha256": "x", "code_commit": "c",
                              **{k: v for k, v in report.items() if k != "_raw_scores"}})
    assert "Alpha" in md and chr(0x2014) not in md


def test_run_core_rejects_undeclared_family(data):
    core_data = {k: data[k] for k in ("train_X", "train_info", "validation_X", "validation_info")}
    with pytest.raises(ValueError):
        lo.run_core(core_data, None, FEATURES, FORBIDDEN, families=("Alpha", "Beta"), log=lambda *_: None)
