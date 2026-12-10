"""Test nhẹ cho evaluation/fuzzers_overlap.py với dữ liệu giả (không cần dataset thật, chạy được trong CI)."""
import numpy as np
import pandas as pd
import pytest

from evaluation import fuzzers_overlap as k1
from evaluation import hgb_retrain_common as hc

FEATURES = ["sport", "dsport", "proto", "sttl", "dttl", "ct_state_ttl", "sbytes", "dur", "stcpb", "dtcpb"]
FORBIDDEN = ["srcip", "dstip", "stime", "ltime", "label", "attack_cat"]


def _frame(rng, n, cat):
    attack = cat != "Normal"
    base = {"Normal": 0.0, "Fuzzers": 2.0, "Exploits": 5.0, "Generic": 8.0}[cat]
    X = pd.DataFrame({
        "sport": rng.integers(1024, 65535, n), "dsport": rng.choice([80, 443, 53], n),
        "proto": rng.choice(["tcp", "udp"], n), "sttl": rng.choice([254, 62] if attack else [31, 62], n),
        "dttl": rng.choice([252, 29], n), "ct_state_ttl": rng.integers(0, 3, n),
        "sbytes": rng.normal(base, 1.0, n).round(1), "dur": rng.exponential(1.0 + base, n).round(2),
        "stcpb": rng.integers(0, 10**6, n), "dtcpb": rng.integers(0, 10**6, n)})
    info = pd.DataFrame({"label": int(attack), "attack_cat": cat}, index=range(n))
    return X, info


def _split(rng, sizes, prefix):
    xs, infos = zip(*(_frame(rng, n, c) for c, n in sizes.items()))
    X = pd.concat(xs, ignore_index=True)
    info = pd.concat(infos, ignore_index=True)
    info["record_id"] = [f"{prefix}{i}" for i in range(len(info))]
    info["period"] = np.where(np.arange(len(info)) % 3 == 0, "P2", "P1")
    info["ttl_stratum"] = hc.ttl_stratum(X)
    return X, info


@pytest.fixture(scope="module")
def data():
    rng = np.random.default_rng(0)
    tr_X, tr_i = _split(rng, {"Normal": 2000, "Fuzzers": 150, "Exploits": 150, "Generic": 150}, "t")
    # Một benign train trùng strict (khác sport/stcpb/dtcpb) với Fuzzers train đầu tiên.
    f0 = tr_i.index[tr_i["attack_cat"] == "Fuzzers"][0]
    tr_X.loc[0] = tr_X.loc[f0]
    tr_X.loc[0, "sport"] = int(tr_X.loc[f0, "sport"]) + 1
    tr_i.loc[0, "ttl_stratum"] = hc.ttl_stratum(tr_X.loc[[0]])[0]
    va_X, va_i = _split(rng, {"Normal": 1600, "Fuzzers": 120, "Exploits": 120, "Generic": 120}, "v")
    va_i["half"] = hc.validation_half(va_i["record_id"])
    return {"train_X": tr_X, "train_info": tr_i, "validation_X": va_X, "validation_info": va_i, "f0": f0}


def test_within_train_collisions_counts(data):
    keys = k1.key_sets(data["train_X"], data["train_X"].iloc[:5], FEATURES)
    out = k1.within_train_collisions(keys, data["train_info"])
    assert out["exact43"]["families"]["Fuzzers"]["benign_rows_sharing_key_with_family"]["k"] == 0
    assert out["strict"]["families"]["Fuzzers"]["benign_rows_sharing_key_with_family"]["k"] >= 1
    assert out["strict"]["families"]["Fuzzers"]["family_rows_sharing_key_with_benign"]["k"] >= 1
    assert out["strict"]["families"]["any_attack"]["benign_rows_sharing_key_with_family"]["k"] >= 1
    assert "benign_by_stratum" in out["strict"]["families"]["Fuzzers"]


def test_restrict_to_va_drops_v_b(data):
    X, info, mask = k1.restrict_to_va(data["validation_X"], data["validation_info"])
    assert set(info["half"]) == {"V_A"} and len(X) == int(mask.sum())


def test_decompose_shapley_sums_to_total(data):
    _, info, _ = k1.restrict_to_va(data["validation_X"], data["validation_info"])
    rng = np.random.default_rng(2)
    lab = info["label"].to_numpy()
    full = np.clip(0.6 * lab + rng.random(len(info)) * 0.5, 0, 1)
    nof = np.clip(full - 0.1 * (info["attack_cat"].to_numpy() == "Fuzzers") - 0.05 * rng.random(len(info)), 0, 1)
    out = k1.decompose(full, nof, info)
    for st, part in out["decomposition"].items():
        if part is None:
            continue
        for order in ("order_boundary_first", "order_threshold_first", "shapley"):
            assert np.isclose(sum(part[order].values()), part["total_drop"])
    th = out["thresholds"]
    known = (lab == 0) | (info["attack_cat"].to_numpy() != "Fuzzers")
    assert th["t_noF"] == hc.max_recall_threshold_w(nof[known], lab[known])


def test_decision_rule_values():
    def table(fp, benign, exact_f, traceable):
        return {"V_A_benign": benign, "fp": fp, "traceable_exact_or_strict_train_attack": traceable,
                "membership": {"exact43:train_or_V_A_Fuzzers": {"fp_share": {"k": exact_f}}}}
    small = k1.decide(table(40, 10000, 0, 5))
    assert small["verdict"] == "do_not_propose_K2"
    traced = k1.decide(table(40, 10000, 0, 12))
    assert traced["verdict"] == "propose_K2_after_v1.0.0" and traced["checks"]["ii_traceable_cross_label_share_ge_0.30"]
    big = k1.decide(table(60, 10000, 5, 0))
    assert big["verdict"] == "propose_K2_after_v1.0.0" and big["checks"]["i_fp_outside_exact_Fuzzers_collision_ge_0.5_points"]


def test_run_core_ignores_v_b(data):
    rng = np.random.default_rng(4)
    va_X, va_i, _ = k1.restrict_to_va(data["validation_X"], data["validation_info"])
    lab = va_i["label"].to_numpy()
    full = {42: np.clip(0.7 * lab + rng.random(len(va_i)) * 0.4, 0, 1)}
    nof = {42: np.clip(full[42] - 0.2 * (va_i["attack_cat"].to_numpy() == "Fuzzers"), 0, 1)}
    payload = {"train_X": data["train_X"], "train_info": data["train_info"], "va_X": va_X, "va_info": va_i}
    out = k1.run_core(payload, full, nof, FEATURES, FORBIDDEN, with_distance=True, n_jobs=1, knn_sample=500,
                      control_sample=200, log=lambda *a: None)
    assert out["primary_seed"] == 42
    assert out["decision"]["verdict"] in {"propose_K2_after_v1.0.0", "do_not_propose_K2"}
    assert out["distance"]["V_A_fp_seed42"]["n"] == out["b_fp_V_A"]["42"]["fp"]
    assert "42" in out["c_lofo_decomposition"]
    # Đưa dòng V_B vào phải bị từ chối.
    bad = dict(payload, va_info=data["validation_info"], va_X=data["validation_X"])
    with pytest.raises(ValueError):
        k1.run_core(bad, full, nof, FEATURES, FORBIDDEN, with_distance=False, log=lambda *a: None)
    md = k1.summary_markdown({**out})
    assert "Kết luận theo luật" in md
