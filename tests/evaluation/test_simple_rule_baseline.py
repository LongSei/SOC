"""Test evaluation/simple_rule_baseline.py với dữ liệu tổng hợp (không cần dataset thật)."""
import math

import numpy as np
import pandas as pd
import pytest

from evaluation import simple_rule_baseline as srb


def _b_max_recall_threshold(scores, y, target):
    # Bản gốc của B (ml/experiments/threshold_sweep_b2.py), chép để so khớp.
    positives = scores[y == 1]
    required_tp = int(math.ceil(target * len(positives)))
    return float(np.partition(positives, len(positives) - required_tp)[len(positives) - required_tp])


def _synthetic(n=4000, seed=0):
    rng = np.random.default_rng(seed)
    y = (rng.random(n) < 0.3).astype(int)
    sttl = np.where(y == 1, rng.choice([62, 254], size=n), rng.choice([31, 31, 31, 254], size=n)).astype(float)
    dttl = np.where(y == 1, rng.choice([0, 252], size=n), rng.choice([29, 29, 252], size=n)).astype(float)
    ct = np.where(sttl == 254, 1.0, 0.0)
    frame = pd.DataFrame({
        "sttl": sttl, "dttl": dttl, "ct_state_ttl": ct,
        "dur": rng.exponential(1.0, n), "sbytes": rng.integers(0, 5000, n) + 2000 * y,
        "dbytes": rng.integers(0, 5000, n), "spkts": rng.integers(1, 50, n), "dpkts": rng.integers(0, 50, n),
        "smeansz": rng.integers(0, 1500, n), "dmeansz": rng.integers(0, 1500, n), "state": "FIN",
    })
    return frame, y


def test_max_recall_threshold_matches_b():
    rng = np.random.default_rng(1)
    scores = rng.random(1000)
    y = (rng.random(1000) < 0.2).astype(int)
    for target in (0.9, 0.995, 0.998, 1.0):
        assert srb.max_recall_threshold(scores, y, target) == _b_max_recall_threshold(scores, y, target)


def test_max_f1_threshold_picks_best_cut():
    scores = np.array([0.9, 0.8, 0.7, 0.6, 0.5, 0.4])
    y = np.array([1, 1, 0, 1, 0, 0])
    # cắt >=0.6: tp=3, fp=1 -> F1 = 6/7; cắt >=0.8: tp=2 -> F1 = 0.8
    assert srb.max_f1_threshold(scores, y) == 0.6


def test_or_rule_meets_target_with_min_fpr():
    sttl = np.array([254, 254, 62, 31, 31, 254], dtype=float)
    dttl = np.array([0, 252, 0, 29, 29, 252], dtype=float)
    y = np.array([1, 1, 1, 0, 0, 0])
    fit = srb.fit_or_rule(sttl, dttl, y, "recall")
    assert fit["target_met"] is True and fit["train_recall"] == 1.0
    assert fit["a"] == 62.0 and fit["train_fp"] == 1
    alert = srb.or_alert(pd.DataFrame({"sttl": sttl, "dttl": dttl}), fit["a"], fit["b"])
    assert alert.tolist() == [True, True, True, False, False, True]


def test_ttl_frame_rejects_non_ttl_columns():
    frame, _ = _synthetic(10)
    with pytest.raises(ValueError):
        srb.ttl_frame(frame, ("sttl", "sbytes"))


def test_fit_rules_ops_and_train_recall():
    frame, y = _synthetic()
    rules = srb.fit_rules(frame, y)
    assert set(rules) == {"R1-sttl", "R1-dttl", "R1-or", "R2-d1", "R2-d2", "R2-d3", "R4-logreg-nonttl"}
    for name, rule in rules.items():
        tr = rule.info["train_at_op"]["train_recall998"]
        assert tr["recall"] >= 0.998, name
    assert rules["R4-logreg-nonttl"].uses_ttl is False
    # R4 bất biến khi đổi TTL
    s0 = rules["R4-logreg-nonttl"].score(frame)
    s1 = rules["R4-logreg-nonttl"].score(srb.swap_ttl(frame, srb.BENIGN_SWAP_FIXED))
    assert np.max(np.abs(s0 - s1)) == 0.0
    # cây chỉ thấy cột TTL: đổi cột không TTL không đổi score
    t0 = rules["R2-d3"].score(frame)
    t1 = rules["R2-d3"].score(frame.assign(sbytes=0, dur=99.0))
    assert np.array_equal(t0, t1)


def test_binary_metrics_counts_and_ap():
    y = np.array([1, 1, 0, 0, 0])
    alert = np.array([True, False, True, False, False])
    m = srb.binary_metrics(y, alert, np.array([0.9, 0.1, 0.8, 0.2, 0.3]))
    assert (m["tp"], m["fn"], m["fp"], m["tn"], m["alerts"]) == (1, 1, 1, 2, 2)
    assert m["recall"] == 0.5 and m["fpr"] == pytest.approx(1 / 3) and m["precision"] == 0.5
    assert m["f1"] == pytest.approx(0.5) and m["ap"] is not None
    assert srb.binary_metrics(y, alert)["ap"] is None


def test_perturbations_follow_158():
    frame = pd.DataFrame({"sttl": [0.0, 254.0, 62.0], "dttl": [0.0, 252.0, 29.0], "ct_state_ttl": [2.0, 1.0, 0.0],
                          "sbytes": [1, 2, 3]})
    down = srb.perturb(frame, "hop_shift_both_-1")
    assert down.sttl.tolist() == [0.0, 253.0, 61.0] and down.dttl.tolist() == [0.0, 251.0, 28.0]
    assert down.ct_state_ttl.tolist() == [2.0, 1.0, 0.0] and down.sbytes.tolist() == [1, 2, 3]
    up = srb.perturb(frame, "hop_shift_both_+1")
    assert up.sttl.tolist() == [1.0, 255.0, 63.0]
    swap = srb.perturb(frame, "benign_swap_fixed")
    assert set(swap.sttl) == {31.0} and set(swap.dttl) == {29.0} and set(swap.ct_state_ttl) == {0.0}


def test_testbed_src_rule_only_matches_public_prefix():
    ips = ["175.45.176.3", "175.45.1761.2", "192.0.2.1", " 175.45.176.0", None]
    assert srb.testbed_src_alert(ips).tolist() == [True, False, False, True, False]


def test_cluster_bootstrap_identity_and_reproducible():
    rng = np.random.default_rng(3)
    n = 3000
    info = pd.DataFrame({
        "period": np.where(np.arange(n) < 1500, "P1", "P2"),
        "stime": 1421927400 + rng.integers(0, 6 * 3600, n),
        "srcip": rng.choice(["192.0.2.1", "192.0.2.2", "192.0.2.3"], n),
        "dstip": rng.choice(["198.51.100.1", "198.51.100.2"], n),
    })
    y = (rng.random(n) < 0.2).astype(int)
    a = rng.random(n) < 0.3
    alerts = {"DEC04": a, "same": a.copy(), "other": rng.random(n) < 0.3}
    for scheme in ("time15", "session"):
        cc = srb.cluster_codes(info, scheme)
        assert len(cc["codes"]) == n and set(cc["cluster_period"]) <= {"P1", "P2"}
        r1 = srb.cluster_bootstrap(y, alerts, cc, n_boot=200, seed=42)
        r2 = srb.cluster_bootstrap(y, alerts, cc, n_boot=200, seed=42)
        assert r1 == r2
        assert r1["models"]["same"]["diff_fpr_vs_ref_ci_95"] == [0.0, 0.0]
        lo, hi = r1["models"]["DEC04"]["fpr_ci_95"]
        point = np.sum(a & (y == 0)) / np.sum(y == 0)
        assert lo <= point <= hi


def test_verdict_rule():
    def m(recall, fpr):
        return {"recall": recall, "fpr": fpr}

    base = {"DEC04": m(0.998, 0.0138)}
    near = dict(base, **{n: m(0.90, 0.10) for n in srb.TTL_RULES})
    near["R2-d3"] = m(0.994, 0.0160)
    v = srb.verdict(near)
    assert v["verdict"] == "A" and v["noninferior_rules"] == ["R2-d3"]
    far = dict(base, **{n: m(0.99, 0.02) for n in srb.TTL_RULES})
    v = srb.verdict(far)
    assert v["verdict"] == "B" and not v["noninferior_rules"]


def test_restore_crlf_copy(tmp_path):
    import hashlib
    import json

    src = tmp_path / "src"
    src.mkdir()
    crlf = b'{\r\n "a": 1\r\n}\r\n'
    (src / "metadata.json").write_bytes(crlf.replace(b"\r\n", b"\n"))
    (src / "model.joblib").write_bytes(b"bin")
    manifest = {"artifacts": {"metadata.json": {"sha256": hashlib.sha256(crlf).hexdigest()},
                              "model.joblib": {"sha256": hashlib.sha256(b"bin").hexdigest()}}}
    (src / "manifest.json").write_text(json.dumps(manifest))
    report = srb.restore_crlf_copy(src, tmp_path / "out")
    assert report == {"metadata.json": "restored_crlf_match", "model.joblib": "match"}
    (src / "model.joblib").write_bytes(b"other")
    with pytest.raises(ValueError):
        srb.restore_crlf_copy(src, tmp_path / "out2")


def test_jsonable_handles_inf_and_numpy():
    import json

    out = srb.jsonable({"a": float("inf"), "b": np.float64(0.5), "c": [np.int64(3), np.bool_(True)]})
    assert out == {"a": "inf", "b": 0.5, "c": [3, True]}
    json.dumps(out, allow_nan=False)
