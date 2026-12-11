import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from evaluation import ml_slices as ms

ROOT = Path(__file__).resolve().parents[2]


def test_wilson_upper_and_k_max_follow_definition():
    n = 98000
    k = ms.k_max_wilson(n, 0.0025)
    assert k >= 0
    assert ms.wilson_upper(k, n) <= 0.0025 < ms.wilson_upper(k + 1, n)
    assert k < ms.k_max_point(n, 0.0025) == math.floor(0.0025 * n)
    assert ms.k_max_wilson(100, 0.0025) == -1


def test_newcombe_matches_published_example():
    # Newcombe (1998), phương pháp 10: 56/70 so với 48/80, chênh 0,2000, khoảng [0,0524; 0,3339].
    out = ms.newcombe_difference(48, 80, 56, 70)
    assert out["difference"] == pytest.approx(0.2)
    assert out["newcombe_95"][0] == pytest.approx(0.0524, abs=5e-4)
    assert out["newcombe_95"][1] == pytest.approx(0.3339, abs=5e-4)
    assert out["excludes_zero"] is True
    assert ms.newcombe_difference(1, 0, 1, 2) is None


def test_threshold_for_fp_budget_respects_budget_and_ties():
    benign = np.array([0.99, 0.98, 0.98, 0.97, 0.5, 0.1])
    for k in range(0, 6):
        theta = ms.threshold_for_fp_budget(benign, k)
        assert np.sum(benign >= theta) <= k
    theta = ms.threshold_for_fp_budget(benign, 2)
    assert theta == pytest.approx((0.98 + 0.99) / 2)
    assert np.sum(benign >= ms.threshold_for_fp_budget(benign, 3)) == 3
    with pytest.raises(ValueError):
        ms.threshold_for_fp_budget(benign, -1)


def test_raw_file_from_record_id():
    out = ms.raw_file_of(["unsw-v1-1-43560", "unsw-v1-4-2", "unsw-v2-1-1", "x"])
    assert out.tolist() == ["file_1", "file_4", "unknown", "unknown"]


def test_ttl_rule_and_verdict():
    X = pd.DataFrame({"sttl": [254, 62, 31, 31, 63], "dttl": [0, 0, 252, 29, 0]})
    assert ms.ttl_attack_like(X, ms.TTL_PRIMARY_STTL, ms.TTL_PRIMARY_DTTL).tolist() == [True, True, True, False, False]
    assert ms.ttl_attack_like(X, ms.TTL_SECONDARY_STTL).tolist() == [True, True, False, False, True]
    good = {"share": 0.9, "lift_ttl": 50.0}
    weak = {"share": 0.6, "lift_ttl": 2.0}
    assert ms.ttl_verdict({"V_A": good, "V_B": good})["verdict"] == "supported"
    assert ms.ttl_verdict({"V_A": good, "V_B": weak})["verdict"] == "partially_supported"
    assert ms.ttl_verdict({"V_A": good, "V_B": {"share": 0.3, "lift_ttl": 99.0}})["verdict"] == "rejected"
    assert ms.ttl_verdict({"V_A": {"share": 0.9, "lift_ttl": math.inf}, "V_B": good})["verdict"] == "supported"


def test_ttl_stats_counts_share_and_lift():
    X = pd.DataFrame({"sttl": [254, 254, 31, 31, 31, 31, 254], "dttl": [0] * 7})
    labels = np.array([0, 0, 0, 0, 0, 0, 1])
    flags = np.array([True, False, True, False, False, False, True])
    mask = ms.ttl_attack_like(X, ms.TTL_PRIMARY_STTL, ms.TTL_PRIMARY_DTTL)
    stats = ms.ttl_hypothesis_stats(X, labels, flags, mask)
    assert (stats["fp"], stats["fp_ttl_attack_like"]) == (2, 1)
    assert stats["share"] == pytest.approx(0.5)
    assert stats["fpr_ttl_attack_like"] == pytest.approx(0.5)
    assert stats["fpr_other"] == pytest.approx(0.25)
    assert stats["lift_ttl"] == pytest.approx(2.0)


def test_value_table_and_auc_ranking():
    X = pd.DataFrame({"sttl": [254, 254, 31, 31, 31, 31], "proto": ["udp", "udp", "tcp", "tcp", "tcp", "tcp"],
                      "dur": [5.0, 6.0, 0.1, 0.2, 0.3, np.nan]})
    labels = np.zeros(6, dtype=int)
    flags = np.array([True, True, False, False, False, False])
    table = ms.value_table(X["sttl"], labels, flags)
    assert table[0]["value"] == "254" and table[0]["fp"] == 2 and table[0]["share_of_fp"] == 1.0
    ranking = ms.auc_ranking(X, labels, flags)
    assert {row["feature"] for row in ranking} == {"sttl", "proto", "dur"}
    dur = next(row for row in ranking if row["feature"] == "dur")
    assert dur["auc_fp_vs_tn"] == pytest.approx(1.0)


def test_platt_recovers_parameters_and_is_monotone():
    rng = np.random.default_rng(1)
    z = rng.normal(0, 2, 20000)
    scores = 1 / (1 + np.exp(-z))
    labels = (rng.uniform(size=z.size) < 1 / (1 + np.exp(-(1.5 * z - 1.0)))).astype(int)
    platt = ms.Platt().fit(scores, labels)
    assert platt.a == pytest.approx(1.5, abs=0.1) and platt.b == pytest.approx(-1.0, abs=0.1)
    grid = np.linspace(0.01, 0.99, 50)
    assert np.all(np.diff(platt.predict(grid)) > 0)
    target = 0.3
    raw = platt.raw_threshold_for_logit(math.log(target / (1 - target)))
    assert platt.predict(np.array([raw]))[0] == pytest.approx(target, abs=1e-6)


def test_ece_and_brier_on_perfectly_calibrated_bins():
    probs = np.r_[np.full(1000, 0.1), np.full(1000, 0.9)]
    labels = np.r_[np.r_[np.ones(100), np.zeros(900)], np.r_[np.ones(900), np.zeros(100)]]
    assert ms.ece(labels, probs) == pytest.approx(0.0, abs=1e-12)
    assert ms.ece(labels, probs, scheme="mass") == pytest.approx(0.0, abs=1e-12)
    assert ms.ece(labels, np.full(2000, 0.5)) == pytest.approx(0.0, abs=1e-12)
    assert ms.ece(labels, np.full(2000, 0.7)) == pytest.approx(0.2)
    assert ms.brier(np.array([1, 0]), np.array([1.0, 0.0])) == 0.0


def test_em_prior_recovers_shifted_prior():
    rng = np.random.default_rng(2)

    def sample(n, prior):
        y = (rng.uniform(size=n) < prior).astype(int)
        x = rng.normal(np.where(y == 1, 1.5, -1.5), 1.0)
        return x, y

    pi_s = 0.3
    # Posterior đúng dưới prior nguồn pi_s cho hai phân phối chuẩn N(+-1,5; 1).
    x_t, y_t = sample(40000, 0.05)
    lr = np.exp(3.0 * x_t)
    post = pi_s * lr / (pi_s * lr + (1 - pi_s))
    pi_hat, adjusted, iterations = ms.em_prior(post, pi_s)
    assert pi_hat == pytest.approx(y_t.mean(), abs=0.01)
    assert iterations < 1000
    assert ms.brier(y_t, adjusted) < ms.brier(y_t, post)


def _feature_columns():
    manifest = json.loads((ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json").read_text(encoding="utf-8-sig"))
    return list(manifest["feature_columns"])


def _synthetic_validation(rows=6000, seed=7):
    rng = np.random.default_rng(seed)
    columns = _feature_columns()
    period = np.where(rng.uniform(size=rows) < 0.5, "P1", "P2")
    label = (rng.uniform(size=rows) < np.where(period == "P1", 0.05, 0.15)).astype(int)
    frame = {}
    for col in columns:
        if col == "proto":
            frame[col] = rng.choice(["tcp", "udp"], rows)
        elif col == "state":
            frame[col] = rng.choice(["FIN", "CON", "INT"], rows)
        elif col == "service":
            frame[col] = rng.choice(["-", "http", "dns"], rows)
        else:
            frame[col] = rng.gamma(2.0, 3.0, rows)
    X = pd.DataFrame(frame, columns=columns)
    attack_ttl = rng.uniform(size=rows) < np.where(label == 1, 0.9, 0.03)
    X["sttl"] = np.where(attack_ttl, 254, 31)
    X["dttl"] = np.where(attack_ttl, 252, 29)
    jan = int(pd.Timestamp("2015-01-22T10:00:00Z").timestamp())
    feb = int(pd.Timestamp("2015-02-18T03:00:00Z").timestamp())
    stime = np.where(period == "P1", jan, feb).astype(str)
    ids = [f"unsw-v1-{1 + (i % 4)}-{i}" for i in range(rows)]
    cats = np.where(label == 1, rng.choice(["DoS", "Fuzzers", "Worms"], rows), "Normal")
    info = ms.build_info(ids, label, cats, stime)
    noise = rng.normal(0, 1, rows)
    return X, info, noise


def test_run_end_to_end_on_synthetic_data_never_reads_test(tmp_path, monkeypatch):
    X, info, noise = _synthetic_validation()
    labels = info["label"].to_numpy()
    p2 = (info["period"] == "P2").to_numpy()

    def fake_score(path, frame):
        name = Path(path).name
        shift = {"seed-42": 0.0, "seed-43": 0.1, "seed-44": -0.1}.get(name, 0.2)
        ttl = (frame["sttl"].to_numpy() == 254).astype(float)
        logit = -5 + 6 * labels + 2.0 * ttl + 0.8 * p2 + noise + shift
        return 1 / (1 + np.exp(-logit)), {"model_version": f"fake-{name}", "preprocessing_version": "fake",
                                          "event_feature_count": 43, "bundle_threshold": 0.85,
                                          "model_joblib_sha256": "0" * 64}

    (tmp_path / "ds").mkdir()
    (tmp_path / "ds" / "split_manifest.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(ms, "load_validation", lambda root: (X, info))
    monkeypatch.setattr(ms, "score_bundle", fake_score)
    opened = []
    real_open = Path.open

    def tracking_open(self, *args, **kwargs):
        opened.append(self.name)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracking_open)
    report = ms.run(tmp_path / "ds", tmp_path / "out", commit="abc", repo_root=ROOT)
    assert not any(name.startswith("test_") or name.startswith("train_") for name in opened)
    assert report["test_split_accessed"] is False and report["train_split_accessed"] is False
    assert set(report["bundles"]) == {"dec04_seed42", "dec04_seed43", "dec04_seed44", "app_bundle"}
    assert set(report["M1"]["dec04_seed42"]) == {"t_R", "t_H"}
    assert set(report["M1"]["app_bundle"]) == {"bundle_threshold"}
    assert report["decisions"]["M2_ttl_hypothesis"]["verdict"] in {"supported", "partially_supported", "rejected"}
    m5 = report["M5"]
    for row in m5["per_seed"].values():
        assert row["k_max_wilson"] <= row["k_max_point"]
        assert row["t_H_safe"] >= row["t_H_point"]
    for row in m5["evaluation"]["t_H_safe_common"]["seeds"].values():
        assert row["V_A_fpr_wilson_upper"] <= ms.ALPHA
    transfer = report["M6"]["dec04_seed42"]["threshold_transfer"]
    assert set(transfer) == {"P1->P2", "P2->P1"}
    for direction in transfer.values():
        assert direction["targets"]["recall_0.995"]["source_eval"]["recall"] >= 0.995
        assert direction["targets"]["fpr_0.0025"]["source_eval"]["fpr"] <= 0.0025
    summary = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    assert "M5" in summary and "\u2014" not in summary
    saved = json.loads((tmp_path / "out" / "ml-slices.json").read_text(encoding="utf-8"))
    assert saved["decisions"]["M5"]["verdict"] in {"pass", "fail"}
    text = (tmp_path / "out" / "ml-slices.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text


def test_protocol_constants_match_code():
    protocol = json.loads((ROOT / "data/protocols/ml-slices.v1.json").read_text(encoding="utf-8"))
    assert protocol["status"] == "declared_before_run"
    assert protocol["inputs"]["splits_used"] == ["validation"]
    assert protocol["analyses"]["M5"]["alpha"] == ms.ALPHA
    bundles = protocol["bundles"]["dec04_baseline"]
    assert bundles["thresholds"] == {"t_R": ms.T_R, "t_H": ms.T_H}
    assert all(f"seed-{s}" in p for s, p in zip(ms.DEC04_SEEDS, bundles["paths"]))
    rule = protocol["analyses"]["M2"]["decision_rule"]
    assert "0.80" in rule["supported"] and "10" in rule["supported"] and "0.50" in rule["partially_supported"]
    assert "{62, 254}" in protocol["analyses"]["M2"]["measure"][3] and "252" in protocol["analyses"]["M2"]["measure"][3]
    assert "0.5 x" in protocol["analyses"]["M6"]["calibration"]["decision_rule"]
    assert "15" in protocol["analyses"]["M6"]["calibration"]["measures"]
    decisions = (ROOT / "docs/decisions.yaml").read_text(encoding="utf-8")
    assert repr(ms.T_H) in decisions and repr(ms.T_R) in decisions


def test_stage_bundle_restores_crlf_only_when_hash_matches(tmp_path):
    import hashlib

    src = tmp_path / "seed-1"
    src.mkdir()
    crlf = b'{\r\n  "a": 1\r\n}\r\n'
    (src / "metadata.json").write_bytes(crlf.replace(b"\r\n", b"\n"))
    (src / "model.joblib").write_bytes(b"model-bytes")
    manifest = {"artifacts": {"metadata.json": {"sha256": hashlib.sha256(crlf).hexdigest()},
                              "model.joblib": {"sha256": hashlib.sha256(b"model-bytes").hexdigest()}}}
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    staged, restored = ms.stage_bundle(src, tmp_path / "stage")
    assert restored == ["metadata.json"]
    assert (staged / "metadata.json").read_bytes() == crlf
    assert (src / "metadata.json").read_bytes() == crlf.replace(b"\r\n", b"\n")
    (src / "model.joblib").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="model.joblib"):
        ms.stage_bundle(src, tmp_path / "stage2")
