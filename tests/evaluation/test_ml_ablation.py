import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from evaluation import ml_ablation as ab
from evaluation import temporal_shift as ts

ROOT = Path(__file__).resolve().parents[2]


def _feature_columns():
    manifest = json.loads((ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json").read_text(encoding="utf-8-sig"))
    return list(manifest["feature_columns"])


def test_encode_ftp_http_flag_marks_blank_fills_zero_and_clips_login():
    frame = pd.DataFrame({"is_ftp_login": [np.nan, 0, 1, 4], "ct_ftp_cmd": [np.nan, 0, 2, 4],
                          "ct_flw_http_mthd": [1, np.nan, 0, np.nan], "dur": [1.0, 2.0, 3.0, 4.0]})
    out = ab.encode_ftp_http_flag(frame)
    assert out["is_ftp_login_blank"].tolist() == [1, 0, 0, 0]
    assert out["ct_flw_http_mthd_blank"].tolist() == [0, 1, 0, 1]
    assert out["is_ftp_login"].tolist() == [0.0, 0.0, 1.0, 1.0]
    assert out["ct_ftp_cmd"].tolist() == [0.0, 0.0, 2.0, 4.0]
    assert out["ct_flw_http_mthd"].tolist() == [1.0, 0.0, 0.0, 0.0]
    assert frame["is_ftp_login"].isna().sum() == 1  # không sửa frame gốc


def test_build_configs_feature_lists():
    configs = ab.build_configs(_feature_columns())
    assert list(configs) == list(ab.CONFIG_ORDER)
    counts = {name: len(c["features"]) for name, c in configs.items()}
    assert counts == {"full": 43, "no_ttl": 40, "no_ports": 41, "no_ttl_ports": 38,
                      "ftp_http_flag": 46, "ftp_http_drop": 40}
    assert not set(configs["no_ttl_ports"]["features"]) & {"sttl", "dttl", "ct_state_ttl", "sport", "dsport"}
    assert not set(configs["ftp_http_drop"]["features"]) & set(ab.FTP_HTTP_COLUMNS)
    for config in configs.values():
        assert not set(config["features"]) & ts.FORBIDDEN_FEATURES
    with pytest.raises(ValueError, match="attack_cat"):
        ab.build_configs(_feature_columns() + ["attack_cat"])


def test_threshold_helpers_come_from_b_and_follow_dec04():
    max_recall_threshold, min_fpr_threshold = ab._threshold_helpers()
    rng = np.random.default_rng(1)
    labels = np.r_[np.ones(1000, dtype=int), np.zeros(4000, dtype=int)]
    scores = np.r_[rng.uniform(0.3, 1.0, 1000), rng.uniform(0.0, 0.7, 4000)]
    t_r = max_recall_threshold(scores, labels, ab.T_R_TARGET_V_A)
    assert np.mean(scores[labels == 1] >= t_r) >= 0.998
    t_h = min_fpr_threshold(scores, labels, ab.FPR_ALPHA)[0]
    assert np.sum(scores[labels == 0] >= t_h) <= int(np.floor(0.0025 * 4000))


def _pooled(ap, fpr_r, recall_h, recall_r=0.997, gap=0.02):
    seeds = {}
    for i, seed in enumerate(ab.SEEDS):
        jitter = 1e-5 * i
        seeds[str(seed)] = {
            "sets": {"V_B": {"average_precision": ap + jitter, "at_t_R": {"fpr": fpr_r + jitter, "recall": recall_r},
                             "at_t_H": {"recall": recall_h + jitter}}},
            "period_gap_fpr_at_t_R": gap, "t_R_confirmed_on_V_B": recall_r >= 0.995,
        }
    return {"seeds": seeds}


def test_compare_pooled_verdicts_follow_protocol():
    full = _pooled(0.987, 0.014, 0.90)
    assert ab.compare_pooled(full, _pooled(0.970, 0.014, 0.90), ab.SEEDS)["verdict"] == "worse"
    assert ab.compare_pooled(full, _pooled(0.987, 0.020, 0.90), ab.SEEDS)["verdict"] == "worse"
    assert ab.compare_pooled(full, _pooled(0.987, 0.014, 0.85), ab.SEEDS)["verdict"] == "worse"
    assert ab.compare_pooled(full, _pooled(0.987, 0.0141, 0.901), ab.SEEDS)["verdict"] == "no_material_change"
    assert ab.compare_pooled(full, _pooled(0.993, 0.014, 0.90), ab.SEEDS)["verdict"] == "better"
    assert ab.compare_pooled(full, _pooled(0.984, 0.014, 0.90), ab.SEEDS)["verdict"] == "unclear"
    low = ab.compare_pooled(full, _pooled(0.987, 0.014, 0.90, recall_r=0.99, gap=0.01), ab.SEEDS)
    assert low["seeds_failing_t_R_confirmation_on_V_B"] == list(ab.SEEDS)
    assert low["period_gap_verdict"] == "gap_reduced"


def test_compare_pooled_noise_guard_blocks_noisy_metric():
    full = _pooled(0.987, 0.014, 0.90)
    full["seeds"]["43"]["sets"]["V_B"]["average_precision"] = 0.977  # khoảng seed 0,01 => guard 0,02
    out = ab.compare_pooled(full, _pooled(0.975, 0.014, 0.90), ab.SEEDS)
    assert out["passes_noise_guard"]["ap"] is False
    assert out["verdict"] != "worse"


def _temporal(fpr, recall, ap):
    return {str(s): {"directions": {d: {"cross_period": {"fpr": fpr, "recall": recall, "average_precision": ap}}
                                    for d in ("train_P1", "train_P2")}} for s in ab.SEEDS}


def test_compare_temporal_verdicts():
    full = _temporal(0.023, 0.983, 0.972)
    assert ab.compare_temporal(full, _temporal(0.015, 0.983, 0.972), ab.SEEDS)["verdict"] == "transfer_better"
    assert ab.compare_temporal(full, _temporal(0.023, 0.970, 0.972), ab.SEEDS)["verdict"] == "transfer_worse"
    assert ab.compare_temporal(full, _temporal(0.015, 0.970, 0.972), ab.SEEDS)["verdict"] == "mixed"
    assert ab.compare_temporal(full, _temporal(0.0235, 0.982, 0.971), ab.SEEDS)["verdict"] == "no_material_change"


def test_protocol_constants_match_code():
    protocol = json.loads((ROOT / "data/protocols/ml-ablation-shortcut.v1.json").read_text(encoding="utf-8"))
    assert protocol["status"] == "declared_before_run"
    assert protocol["seeds"] == list(ab.SEEDS)
    assert list(protocol["configs"]) == list(ab.CONFIG_ORDER)
    assert "0.998" in protocol["pooled_arm"]["t_R_rule"] and ab.T_R_TARGET_V_A == 0.998
    assert "0.995" in protocol["pooled_arm"]["t_R_rule"] and ab.T_R_CONFIRM_V_B == 0.995
    assert "0.0025" in protocol["pooled_arm"]["t_H_rule"] and ab.FPR_ALPHA == 0.0025
    rule = protocol["decision_rule_declared_now"]
    assert "-0.005" in rule["worse"] and "-0.02" in rule["worse"] and "+0.0025" in rule["worse"]
    assert "0.002" in rule["no_material_change"] and "0.001" in rule["no_material_change"]
    assert "2 x" in rule["noise_guard"] and ab.NOISE_FACTOR == 2.0
    assert "0.005" in rule["period_gap"] and ab.GAP_DELTA == 0.005
    assert "temporal-shift.v1" in protocol["temporal_arm"]["rule"]


def _synthetic(rows, period, seed, columns):
    rng = np.random.default_rng(seed)
    frame = {}
    for col in columns:
        if col == "proto":
            frame[col] = rng.choice(["tcp", "udp"], rows)
        elif col == "state":
            frame[col] = rng.choice(["FIN", "CON", "INT"], rows)
        elif col == "service":
            frame[col] = rng.choice(["-", "http", "dns"], rows)
        elif col in ("sport", "dsport"):
            frame[col] = rng.integers(0, 65535, rows).astype(str)
        elif col == "sttl":
            frame[col] = rng.choice([31, 62, 254], rows).astype(float)
        else:
            frame[col] = rng.gamma(2.0, 3.0, rows)
    X = pd.DataFrame(frame, columns=columns)
    label = (rng.uniform(size=rows) < 0.3).astype(int)
    X.loc[label == 1, "dur"] += 25 + (10 if period == "P2" else 0)
    for col in ab.FTP_HTTP_COLUMNS:
        if period == "P2":
            X.loc[rng.uniform(size=rows) < 0.9, col] = np.nan
        else:
            X.loc[rng.uniform(size=rows) < 0.9, col] = 0.0
    ids = [f"{period}-{seed}-{i}" for i in range(rows)]
    info = pd.DataFrame({"record_id": ids, "label": label,
                         "attack_cat": np.where(label == 1, rng.choice(["DoS", "Generic"], rows), "Normal"),
                         "period": period})
    return X, info


class _FakeAdapter:
    def __init__(self, bundle_dir, threshold_override=None):
        from sklearn.ensemble import HistGradientBoostingClassifier

        from ml.preprocess import Preprocessor

        self.event_feature_columns = _feature_columns()
        self.model_feature_columns = list(self.event_feature_columns)
        self.model = HistGradientBoostingClassifier(max_iter=10, random_state=42, class_weight="balanced",
                                                    categorical_features="from_dtype")
        self.model_version = "fake-baseline"
        self.preprocessing_version = "fake-preproc"
        self.threshold = threshold_override
        self.preprocessor = Preprocessor(forbidden_columns=Preprocessor.EVENT_43_FORBIDDEN_COLUMNS)
        X, info = _synthetic(600, "P1", 99, self.event_feature_columns)
        self._pre = ab.fit_preprocessor(X, self.event_feature_columns, self.preprocessor.forbidden_columns)
        self._fitted = ab.fit_model(self.model, ab.to_matrix(self._pre, X, self.event_feature_columns),
                                    info["label"].to_numpy(), 42)

    def predict_proba_df(self, frame):
        return pd.Series(ab.proba(self._fitted, ab.to_matrix(self._pre, frame, self.event_feature_columns)))


def test_run_end_to_end_on_synthetic_data_never_reads_test(tmp_path, monkeypatch):
    columns = _feature_columns()
    tr = [_synthetic(1500, p, s, columns) for p, s in (("P1", 1), ("P2", 2))]
    va = [_synthetic(1200, p, s, columns) for p, s in (("P1", 3), ("P2", 4))]
    va_info = pd.concat([v[1] for v in va], ignore_index=True)
    va_info["half"] = ts.validation_half(va_info["record_id"])
    data = {
        "train_X": pd.concat([t[0] for t in tr], ignore_index=True),
        "train_info": pd.concat([t[1] for t in tr], ignore_index=True),
        "validation_X": pd.concat([v[0] for v in va], ignore_index=True),
        "validation_info": va_info,
    }
    (tmp_path / "ds").mkdir()
    (tmp_path / "ds" / "split_manifest.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(ts, "load_inputs", lambda root: data)
    import ml.adapter

    monkeypatch.setattr(ml.adapter, "PredictionAdapter", _FakeAdapter)
    opened = []
    real_open = Path.open

    def tracking_open(self, *args, **kwargs):
        opened.append(self.name)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracking_open)
    report = ab.run(tmp_path / "ds", tmp_path / "bundle", tmp_path / "out", commit="abc", seeds=(42, 43))
    assert not any(name.startswith("test_") for name in opened)
    assert report["test_split_accessed"] is False
    assert list(report["configs"]) == list(ab.CONFIG_ORDER)
    for name, entry in report["configs"].items():
        pooled = entry["pooled"]
        assert "_scores_seed" not in pooled
        assert set(pooled["seeds"]) == {"42", "43"}
        for seed in pooled["seeds"].values():
            assert seed["sets"]["V_A"]["at_t_R"]["recall"] >= 0.998
            assert set(seed["sets"]) == {"V_A", "V_B", "V_B_P1", "V_B_P2"}
        for seed in entry["temporal"].values():
            assert set(seed["directions"]) == {"train_P1", "train_P2"}
            assert seed["directions"]["train_P1"]["cross_period"]["rows"] == 1200
            assert seed["decision"]["verdict"] in {"robust", "degrades", "not_evaluable"}
        if name != "full":
            assert entry["comparison"]["verdict"] in {"worse", "better", "no_material_change", "unclear"}
            assert entry["temporal_comparison"]["train_P1"]["verdict"] in {
                "transfer_better", "transfer_worse", "mixed", "no_material_change"}
    assert report["configs"]["ftp_http_flag"]["feature_count"] == 46
    blanks = {(r["split"], r["period"], r["column"]): r for r in report["ftp_http_blank_counts"]}
    assert blanks[("train", "P1", "ct_ftp_cmd")]["blank"] == 0
    assert blanks[("train", "P2", "ct_ftp_cmd")]["blank"] > 0
    assert report["sttl_rule_reference"]["sets"]["V_B"]["rows"] == int((va_info["half"] == "V_B").sum())
    assert report["reproduction_checks"]["bundle_vs_full_seed42_on_V_B"] is not None
    summary = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    assert "Kết luận theo luật khai báo trước" in summary and chr(0x2014) not in summary
    json.loads((tmp_path / "out" / "ml-ablation.json").read_text(encoding="utf-8"))
