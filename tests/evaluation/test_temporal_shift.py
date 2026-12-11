import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from evaluation import temporal_shift as ts

ROOT = Path(__file__).resolve().parents[2]


def test_period_rule_splits_at_february_and_marks_unknown():
    jan = str(int(pd.Timestamp("2015-01-22T10:00:00Z").timestamp()))
    feb = str(int(pd.Timestamp("2015-02-18T03:00:00Z").timestamp()))
    out = ts.period_of(pd.Series([jan, feb, "", "x", f" {feb} "]))
    assert out.tolist() == ["P1", "P2", "unknown", "unknown", "P2"]


def test_validation_half_matches_decision_rule():
    ids = ["unsw-v2-000001", "abc", "record-42"]
    expected = ["V_A" if int(hashlib.sha256(i.encode()).hexdigest(), 16) % 2 == 0 else "V_B" for i in ids]
    assert ts.validation_half(ids).tolist() == expected


def test_threshold_for_recall_is_largest_meeting_target():
    rng = np.random.default_rng(0)
    labels = np.r_[np.ones(1000, dtype=int), np.zeros(500, dtype=int)]
    scores = np.r_[rng.uniform(0.2, 1.0, 1000), rng.uniform(0.0, 0.5, 500)]
    theta = ts.threshold_for_recall(labels, scores, 0.995)
    recall = np.mean(scores[labels == 1] >= theta)
    assert recall >= 0.995
    above = np.sort(scores[labels == 1])
    next_higher = above[above > theta].min()
    assert np.mean(scores[labels == 1] >= next_higher) < 0.995
    with pytest.raises(ValueError):
        ts.threshold_for_recall(np.zeros(3, dtype=int), np.zeros(3))


def test_binary_metrics_counts_and_alpha():
    labels = np.array([1, 1, 1, 0, 0, 0, 0])
    scores = np.array([0.9, 0.7, 0.1, 0.8, 0.2, 0.1, 0.0])
    m = ts.binary_metrics(labels, scores, 0.5)
    assert (m["TP"], m["FN"], m["FP"], m["TN"]) == (2, 1, 1, 3)
    assert m["recall"] == pytest.approx(2 / 3)
    assert m["fpr"] == pytest.approx(0.25)
    assert m["fpr_within_alpha"] is False
    assert m["recall_wilson_95"][0] < 2 / 3 < m["recall_wilson_95"][1]


def test_category_recall_reports_support_per_attack_cat():
    labels = np.array([1, 1, 1, 0])
    cats = np.array(["DoS", "DoS", "Worms", "Normal"])
    scores = np.array([0.9, 0.1, 0.9, 0.9])
    rows = {r["attack_cat"]: r for r in ts.category_recall(cats, labels, scores, 0.5)}
    assert set(rows) == {"DoS", "Worms"}
    assert (rows["DoS"]["support"], rows["DoS"]["detected"]) == (2, 1)


def test_fit_arm_keeps_ports_and_refuses_weak_forbidden_list():
    from sklearn.ensemble import HistGradientBoostingClassifier

    from ml.preprocess import Preprocessor

    columns = _feature_columns()
    X, info = _synthetic(400, "P1", 5, columns)
    model = HistGradientBoostingClassifier(max_iter=5, random_state=0)
    pre, _ = ts.fit_arm(X, info["label"].to_numpy(), model, columns, Preprocessor.EVENT_43_FORBIDDEN_COLUMNS)
    assert {"sport", "dsport"} <= set(pre.feature_columns)
    assert not set(pre.feature_columns) & ts.FORBIDDEN_FEATURES
    with pytest.raises(ValueError, match="Preprocessor"):
        ts.fit_arm(X, info["label"].to_numpy(), model, columns, ["srcip", "dstip"])


def test_feature_list_rejects_label_and_identity_fields():
    with pytest.raises(ValueError, match="attack_cat"):
        ts.feature_columns_ok(["dur", "attack_cat"])
    with pytest.raises(ValueError, match="stime"):
        ts.feature_columns_ok(["stime"])


def _direction(recall, fpr, attacks=1000, selection_attacks=1000):
    return {"selection_attacks": selection_attacks,
            "cross_period": {"recall": recall, "fpr": fpr, "attacks": attacks}}


def test_decision_rule_matches_protocol():
    assert ts.decide({"a": _direction(0.99, 0.001), "b": _direction(0.985, 0.002)})["verdict"] == "robust"
    bad = ts.decide({"a": _direction(0.99, 0.001), "b": _direction(0.90, 0.002)})
    assert bad["verdict"] == "degrades" and "recall" in bad["reasons"][0]
    assert ts.decide({"a": _direction(0.99, 0.01)})["verdict"] == "degrades"
    assert ts.decide({"a": _direction(0.99, 0.001, attacks=10)})["verdict"] == "not_evaluable"


def test_protocol_constants_match_code():
    protocol = json.loads((ROOT / "data/protocols/temporal-shift.v1.json").read_text(encoding="utf-8"))
    assert protocol["status"] == "declared_before_run"
    assert "0.995" in protocol["threshold_rule"]
    assert "0.98" in protocol["decision_rule_declared_now"]["robust"]
    assert "0.0025" in protocol["decision_rule_declared_now"]["robust"]
    assert ts.RECALL_TARGET == 0.995 and ts.ROBUST_RECALL == 0.98 and ts.FPR_MAX_ALPHA == 0.0025
    assert "2015-02-01" in protocol["inputs"]["period_rule"]


def _feature_columns():
    manifest = json.loads((ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json").read_text(encoding="utf-8-sig"))
    return list(manifest["feature_columns"])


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
        else:
            frame[col] = rng.gamma(2.0, 3.0, rows)
    X = pd.DataFrame(frame, columns=columns)
    label = (rng.uniform(size=rows) < 0.3).astype(int)
    X.loc[label == 1, columns[1]] += 25 + (10 if period == "P2" else 0)
    ids = [f"{period}-{seed}-{i}" for i in range(rows)]
    info = pd.DataFrame({"record_id": ids, "label": label,
                         "attack_cat": np.where(label == 1, rng.choice(["DoS", "Exploits"], rows), "Normal"),
                         "period": period})
    return X, info


class _FakeAdapter:
    def __init__(self, bundle_dir, threshold_override=None):
        from sklearn.ensemble import HistGradientBoostingClassifier

        self.event_feature_columns = _feature_columns()
        self.model_feature_columns = list(self.event_feature_columns)
        self.model = HistGradientBoostingClassifier(max_iter=20, random_state=42, class_weight="balanced",
                                                    categorical_features="from_dtype")
        self.model_version = "fake-baseline"
        self.preprocessing_version = "fake-preproc"
        self.threshold = threshold_override
        from ml.preprocess import Preprocessor

        self.preprocessor = Preprocessor(forbidden_columns=Preprocessor.EVENT_43_FORBIDDEN_COLUMNS)
        X, info = _synthetic(600, "P1", 99, self.event_feature_columns)
        self._pre, self._fitted = ts.fit_arm(X, info["label"].to_numpy(), self.model, self.event_feature_columns,
                                             self.preprocessor.forbidden_columns)

    def predict_proba_df(self, frame):
        return pd.Series(ts.score_arm(self._pre, self._fitted, frame, self.event_feature_columns))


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
    report = ts.run(tmp_path / "ds", tmp_path / "bundle", tmp_path / "out", commit="abc")
    assert not any(name.startswith("test_") for name in opened)
    assert report["test_split_accessed"] is False
    assert set(report["directions"]) == {"train_P1", "train_P2"}
    for direction in report["directions"].values():
        assert direction["selection_recall_at_threshold"] >= 0.995
        assert direction["cross_period"]["rows"] == 1200
    assert set(report["pooled_frozen_t_R"]) == {"V_B_P1", "V_B_P2"}
    assert report["decision"]["verdict"] in {"robust", "degrades", "not_evaluable"}
    summary = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    assert "Kết luận theo luật khai báo trước" in summary and "—" not in summary
    json.loads((tmp_path / "out" / "temporal-shift.json").read_text(encoding="utf-8"))
