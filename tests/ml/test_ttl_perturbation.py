"""Test nhẹ cho ml/experiments/ttl_perturbation.py (dữ liệu giả, không đọc dataset hay bundle thật)."""
import hashlib
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ttl_perturbation_under_test", ROOT / "ml/experiments/ttl_perturbation.py")
tp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tp)


def _frame():
    return pd.DataFrame({"state": ["FIN", "INT", "FIN", "CON"], "sttl": [254, 0, 31, np.nan],
                         "dttl": [252, 3, 29, 250], "ct_state_ttl": [2, 0, 0, 1], "dur": [1.0, 2.0, 3.0, 4.0]})


def test_swap_ttl_replaces_only_ttl_columns_and_keeps_input():
    frame = _frame()
    out = tp.swap_ttl(frame, tp.BENIGN_SWAP_FIXED)
    assert out["sttl"].tolist() == [31] * 4 and out["dttl"].tolist() == [29] * 4
    assert out["ct_state_ttl"].tolist() == [0] * 4
    assert out["dur"].tolist() == frame["dur"].tolist()
    assert frame["sttl"].iloc[0] == 254
    with pytest.raises(ValueError):
        tp.swap_ttl(frame, {"dur": 0})


def test_shift_ttl_clamps_keeps_blank_and_ct_state_ttl():
    frame = _frame()
    up = tp.shift_ttl(frame, 5)
    assert up["sttl"].tolist()[:3] == [255, 5, 36] and np.isnan(up["sttl"].iloc[3])
    assert up["dttl"].tolist() == [255, 8, 34, 255]
    assert up["ct_state_ttl"].tolist() == frame["ct_state_ttl"].tolist()
    down = tp.shift_ttl(frame, -10, ("sttl",))
    assert down["sttl"].tolist()[:3] == [244, 0, 21]
    assert down["dttl"].tolist() == frame["dttl"].tolist()
    with pytest.raises(ValueError):
        tp.shift_ttl(frame, 1, ("ct_state_ttl",))


def test_ct_state_ttl_table_keeps_only_pure_keys_and_applies():
    train = pd.DataFrame({"state": ["FIN", "FIN", "INT", "INT", "CON"], "sttl": [254, 254, 0, 0, 31],
                          "dttl": [252, 252, 0, 0, 29], "ct_state_ttl": [2, 2, 0, 1, 0]})
    table, stats = tp.ct_state_ttl_table(train)
    assert table == {("FIN", 254.0, 252.0): 2.0, ("CON", 31.0, 29.0): 0.0}
    assert stats["keys"] == 3 and stats["pure_keys"] == 2 and stats["row_purity"] == pytest.approx(3 / 5)
    frame = pd.DataFrame({"state": ["FIN", "INT", "CON"], "sttl": [254, 0, 30], "dttl": [252, 0, 29],
                          "ct_state_ttl": [9, 9, 9]})
    out, n = tp.apply_ct_state_ttl_table(frame, table)
    assert n == 1 and out["ct_state_ttl"].tolist() == [2.0, 9.0, 9.0]


def test_build_perturbations_names_and_train_mode_dedup():
    frame = _frame()
    same = tp.build_perturbations(frame, dict(tp.BENIGN_SWAP_FIXED), None)
    names = [i["name"] for i in same]
    assert names[0] == "baseline" and "benign_swap_fixed" in names and "benign_swap_train_mode" not in names
    assert sum(n.startswith("hop_shift_both_") for n in names) == len(tp.HOP_SHIFTS)
    other = tp.build_perturbations(frame, {"sttl": 62, "dttl": 29, "ct_state_ttl": 0}, {})
    names = [i["name"] for i in other]
    assert "benign_swap_train_mode" in names
    assert sum(n.startswith("hop_shift_both_lookup_") for n in names) == len(tp.HOP_SHIFTS)


def test_binary_metrics_and_wilson_report_denominators():
    labels = np.array([1, 1, 1, 0, 0, 0, 0])
    scores = np.array([0.9, 0.7, 0.1, 0.8, 0.2, 0.1, 0.0])
    m = tp.binary_metrics(labels, scores, 0.5)
    assert (m["TP"], m["FN"], m["FP"], m["TN"], m["alerts"]) == (2, 1, 1, 3, 3)
    assert m["recall"] == pytest.approx(2 / 3) and m["fpr"] == pytest.approx(0.25)
    lo, hi = m["recall_wilson_95"]
    assert lo < 2 / 3 < hi
    assert tp.wilson(0, 0) is None
    fam = tp.family_recall(np.array(["A", "A", "B", "-", "-", "-", "-"]), labels, scores, 0.5)
    assert [(r["attack_cat"], r["detected"], r["support"]) for r in fam] == [("A", 2, 2), ("B", 0, 1)]


def _results(dec_drop, no_drop):
    def entry(recall):
        return {"V_B": {"recall": recall}}

    out = {"DEC04": {"baseline": entry(0.998)}, "no_ttl": {"baseline": entry(0.997)}}
    for k in tp.DECISION_SHIFTS:
        out["DEC04"][f"hop_shift_both_{k:+d}"] = entry(0.998 - dec_drop.get(k, 0.0))
        out["no_ttl"][f"hop_shift_both_{k:+d}"] = entry(0.997 - no_drop.get(k, 0.0))
    return out


def test_decide_triggers_only_when_dec04_drops_and_no_ttl_holds():
    hit = tp.decide(_results({1: 0.15}, {}))
    assert hit["triggered"] and hit["verdict"] == tp.REOPEN_TEXT and hit["shifts_meeting_condition"] == [1]
    assert not hit["all_shifts_meet_condition"]
    small = tp.decide(_results({1: 0.09, -5: 0.10}, {}))
    assert not small["triggered"] and small["verdict"] == tp.NO_REOPEN_TEXT
    both = tp.decide(_results({2: 0.2}, {2: 0.03}))
    assert not both["triggered"]


def test_restore_crlf_only_when_hash_matches(tmp_path):
    crlf = b'{\r\n  "a": 1\r\n}\r\n'
    src = tmp_path / "src"
    src.mkdir()
    (src / "metadata.json").write_bytes(crlf.replace(b"\r\n", b"\n"))
    (src / "model.joblib").write_bytes(b"model")
    manifest = {"artifacts": {"metadata.json": {"sha256": hashlib.sha256(crlf).hexdigest()},
                              "model.joblib": {"sha256": hashlib.sha256(b"model").hexdigest()}}}
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    report = tp.restore_crlf_if_matches(src, tmp_path / "out")
    assert report == {"metadata.json": "restored_crlf_match", "model.joblib": "match"}
    assert (tmp_path / "out" / "metadata.json").read_bytes() == crlf
    assert (src / "metadata.json").read_bytes() == crlf.replace(b"\r\n", b"\n")
    (src / "metadata.json").write_bytes(b'{"a": 2}\n')
    with pytest.raises(ValueError, match="metadata.json"):
        tp.restore_crlf_if_matches(src, tmp_path / "out2")


def test_no_ttl_features_and_train_no_ttl_on_synthetic_data():
    from sklearn.ensemble import HistGradientBoostingClassifier

    with pytest.raises(ValueError):
        tp.no_ttl_features(["sttl", "dttl", "ct_state_ttl", "label"])
    features = tp.no_ttl_features(["proto", "sttl", "dttl", "ct_state_ttl", "dur"])
    assert features == ["proto", "dur"]
    rng = np.random.default_rng(0)
    n = 600
    label = (rng.uniform(size=n) < 0.3).astype(int)
    X = pd.DataFrame({"proto": np.where(label == 1, "udp", "tcp"), "sttl": np.where(label == 1, 254, 31),
                      "dttl": 29, "ct_state_ttl": 0, "dur": rng.normal(size=n) + label})
    half = np.where(np.arange(n) % 2 == 0, "V_A", "V_B")
    data = {"train_X": X, "train_info": pd.DataFrame({"label": label}),
            "validation_X": X, "validation_info": pd.DataFrame({"label": label, "half": half})}
    template = HistGradientBoostingClassifier(max_iter=5, categorical_features="from_dtype")
    out = tp.train_no_ttl(data, template, list(tp.FORBIDDEN_FEATURES), features, (42, 43))
    assert set(out["per_seed"]) == {"42", "43"}
    assert out["t_R"] == min(v["t_R_on_V_A"] for v in out["per_seed"].values())
    base = out["score"](X)
    shifted = out["score"](tp.shift_ttl(tp.swap_ttl(X, tp.BENIGN_SWAP_FIXED), 5))
    assert np.max(np.abs(base - shifted)) == 0.0
