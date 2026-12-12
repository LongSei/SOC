"""Test nhẹ cho ml/experiments/ttl_ablation/ttl_ablation_recal.py.

Chỉ dùng dữ liệu tổng hợp nhỏ (không đọc dataset, bundle hay file test_* thật). Đây là kiểm code, không phải thí nghiệm.
"""
import importlib.util
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "ttl_ablation_recal_under_test", ROOT / "ml/experiments/ttl_ablation/ttl_ablation_recal.py")
tar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tar)

from ml.experiments.threshold_sweep_b2 import max_recall_threshold  # noqa: E402


def test_ttl_to_hops_examples_from_protocol():
    values = pd.Series([254, 62, 31, 29, 252, 0, np.nan, 64, 65, 128, 255, 61.7, -3, 300])
    out = tar.ttl_to_hops(values).tolist()
    expected = [1, 2, 1, 3, 3, -1, None, 0, 63, 0, 0, 3, -1, 0]
    for got, want in zip(out, expected):
        if want is None:
            assert math.isnan(got)
        else:
            assert got == want
    protocol = json.loads((ROOT / tar.PROTOCOL_PATH).read_text(encoding="utf-8"))
    examples = protocol["hop_feature"]["examples"]
    assert tar.ttl_to_hops(pd.Series([int(k) for k in examples])).tolist() == list(examples.values())
    assert list(protocol["hop_feature"]["initial_ttls"]) == list(tar.INITIAL_TTLS)


def test_variant_specs_feature_lists():
    base = list(tar.FEATURES_V2)
    specs = tar.variant_specs(base)
    assert [len(specs[v]["features"]) for v in tar.VARIANTS] == [43, 41, 43, 40, 42]
    assert specs["V0"]["features"] == base
    assert not set(tar.TTL_ALL) & set(specs["V3"]["features"])
    assert "ct_state_ttl" in specs["V1"]["features"] and "ct_state_ttl" in specs["V2"]["features"]
    v2 = specs["V2"]["features"]
    assert v2.index("s_hops") == base.index("sttl") and v2.index("d_hops") == base.index("dttl")
    assert not {"sttl", "dttl"} & set(v2)
    assert specs["V4"]["features"][-2:] == ["s_hops", "d_hops"]
    with pytest.raises(ValueError):
        tar.variant_specs(base + ["label"])
    with pytest.raises(ValueError):
        tar.variant_specs([c for c in base if c != "ct_state_ttl"])


def test_variant_frame_derives_hops_after_perturbation():
    raw = pd.DataFrame({c: [1.0, 2.0] for c in tar.FEATURES_V2})
    raw["sttl"], raw["dttl"] = [254, 62], [252, 0]
    spec = tar.variant_specs(list(tar.FEATURES_V2))["V2"]
    frame = tar.variant_frame(raw, spec)
    assert frame["s_hops"].tolist() == [1, 2] and frame["d_hops"].tolist() == [3, -1]
    shifted = tar.variant_frame(tar.tp.shift_ttl(raw, -1), spec)
    assert shifted["s_hops"].tolist() == [2, 3]
    assert "sttl" not in frame.columns and raw["sttl"].tolist() == [254, 62]


def _stream(n=40, va_every=2):
    info = pd.DataFrame({"record_id": [f"r{i:03d}" for i in range(n)], "stime": np.arange(n, dtype=float)[::-1],
                         "half": ["V_A" if i % va_every == 0 else "V_B" for i in range(n)],
                         "period": ["P1"] * (n // 2) + ["P2"] * (n - n // 2)})
    return info


def test_stream_order_sorts_by_time_and_respects_keep():
    info = _stream(10)
    keep = np.ones(10, dtype=bool)
    keep[3] = False
    order = tar.stream_order(info, keep)
    assert 3 not in order.tolist()
    assert order.tolist() == [9, 8, 7, 6, 5, 4, 2, 1, 0]


def test_window_thresholds_rules():
    n = 12
    order = np.arange(n)
    is_va = np.array([True, False] * 6)
    labels = np.array([1, 0, 0, 0, 1, 0, 1, 1, 0, 0, 1, 0])
    scores = np.linspace(0.05, 0.95, n)
    res = tar.window_thresholds(order, is_va, labels, scores, t_fixed=0.5, block=4, window=3, min_attacks=1,
                                target=0.998)
    blocks = res["blocks"]
    assert [b["status"] for b in blocks] == ["fixed_block0", "recalibrated", "recalibrated"]
    assert blocks[0]["threshold"] == 0.5
    # khối 1: V_A trước vị trí 4 là 0, 2 -> 2 dòng, 1 attack (vị trí 0).
    assert blocks[1]["window_rows"] == 2 and blocks[1]["window_attacks"] == 1
    assert blocks[1]["threshold"] == pytest.approx(max_recall_threshold(scores[[0, 2]], labels[[0, 2]], 0.998))
    # khối 2: 3 dòng V_A cuối trước vị trí 8 là 2, 4, 6.
    assert blocks[2]["window_rows"] == 3
    assert blocks[2]["threshold"] == pytest.approx(max_recall_threshold(scores[[2, 4, 6]], labels[[2, 4, 6]], 0.998))
    assert res["block_of"].tolist() == [0] * 4 + [1] * 4 + [2] * 4
    carried = tar.window_thresholds(order, is_va, labels, scores, 0.5, 4, 3, min_attacks=5, target=0.998)
    assert [b["status"] for b in carried["blocks"]][1:] == ["carried", "carried"]
    assert all(b["threshold"] == 0.5 for b in carried["blocks"]) and carried["carried_blocks"] == 2
    delayed = tar.window_thresholds(order, is_va, labels, scores, 0.5, 4, 3, 1, 0.998, delay_blocks=1)
    assert delayed["blocks"][1]["status"] == "carried" and delayed["blocks"][1]["window_rows"] == 0


def _fake_results(recalls, fprs, seed_recalls, hop_drop, swap_recall, features):
    out = {}
    for name in ("V0",) + tar.CANDIDATES:
        out[name] = {
            "features": ["f"] * features[name],
            "seed_metrics": {s: {"V_B": {"recall": r, "fpr": fprs[name]}}
                             for s, r in zip(("42", "43"), (recalls[name], seed_recalls[name]))},
            "ttl_dependence": {"perturbations": {"hop_shift_both_-1": {"recall_drop": hop_drop[name]},
                                                 "benign_swap_fixed": {"recall": swap_recall[name]}}},
        }
    return out


def test_select_variant_rule_and_ranking():
    cfg = tar.config(False)
    names = ("V0",) + tar.CANDIDATES
    results = _fake_results(
        recalls=dict(zip(names, (0.998, 0.997, 0.997, 0.997, 0.994))),
        fprs=dict(zip(names, (0.0138, 0.0140, 0.0160, 0.0150, 0.0100))),
        seed_recalls=dict(zip(names, (0.998, 0.996, 0.996, 0.996, 0.996))),
        hop_drop=dict(zip(names, (0.20, 0.0, 0.001, 0.0, 0.0))),
        swap_recall=dict(zip(names, (0.0, 0.1, 0.5, 0.997, 0.997))),
        features=dict(zip(names, (43, 41, 43, 40, 42))),
    )
    sel = tar.select_variant(results, cfg)
    rows = {r["variant"]: r for r in sel["rows"]}
    assert rows["V4"]["checks"]["E1_recall"] is False
    assert rows["V3"]["eligible"] and rows["V1"]["eligible"] and rows["V2"]["eligible"]
    assert sel["eligible_ranked"] == ["V3", "V2", "V1"] and sel["chosen"] == "V3"
    results["V3"]["seed_metrics"]["43"]["V_B"]["recall"] = 0.99
    results["V2"]["ttl_dependence"]["perturbations"]["hop_shift_both_-1"]["recall_drop"] = 0.03
    results["V1"]["seed_metrics"]["42"]["V_B"]["fpr"] = 0.0164
    sel = tar.select_variant(results, cfg)
    assert sel["chosen"] is None and "giữ DEC04" in sel["verdict"]


def _recal(fixed, window):
    return {"policies": {"fixed": {"all": fixed}, "window_primary": {"all": window}}}


def test_recal_decision_rule():
    cfg = tar.config(False)
    fx = {"recall": 0.998, "fpr": 0.014}
    assert tar.recal_decision(_recal(fx, {"recall": 0.996, "fpr": 0.011}), cfg)["recommend"] is True
    assert tar.recal_decision(_recal(fx, {"recall": 0.994, "fpr": 0.005}), cfg)["recommend"] is False
    assert tar.recal_decision(_recal(fx, {"recall": 0.997, "fpr": 0.013}), cfg)["recommend"] is False
    low = {"recall": 0.990, "fpr": 0.010}
    assert tar.recal_decision(_recal(low, {"recall": 0.996, "fpr": 0.012}), cfg)["recommend"] is True
    assert tar.recal_decision(_recal(low, {"recall": 0.996, "fpr": 0.013}), cfg)["recommend"] is False
    assert tar.recal_decision(_recal(fx, {"recall": None, "fpr": None}), cfg)["recommend"] is False


def test_protocol_constants_match_code():
    protocol = json.loads((ROOT / tar.PROTOCOL_PATH).read_text(encoding="utf-8"))
    cfg = tar.config(False)
    assert protocol["status"] == "declared_before_run"
    assert list(cfg["seeds"]) == protocol["recipe"]["seeds"]
    assert list(cfg["threshold_seeds"]) == protocol["recipe"]["threshold_seeds"]
    assert cfg["eval_seed"] == protocol["recipe"]["eval_seed"]
    assert set(protocol["variants"]) - {"ttl_derived_note"} == set(tar.VARIANTS)
    assert protocol["tool"] == "ml/experiments/ttl_ablation/ttl_ablation_recal.py"


@pytest.fixture(scope="module")
def smoke_report(tmp_path_factory):
    out = tmp_path_factory.mktemp("smoke")
    cfg = tar.config(True)
    with threadpool_limits(limits=1):
        report = tar.run_core(tar.make_synthetic(n_train=1200, n_val=1600), cfg, out, meta={"code_commit": "test"})
    return report, out


def test_smoke_end_to_end_outputs(smoke_report):
    report, out = smoke_report
    assert report["smoke"] is True and report["test_split_accessed"] is False
    for name in ("ttl-ablation-recal.json", "summary.md", "recal-blocks.csv", "progress.log"):
        assert (out / name).is_file()
    loaded = json.loads((out / "ttl-ablation-recal.json").read_text(encoding="utf-8"))
    assert set(loaded["variants"]) == set(tar.VARIANTS)
    assert loaded["threshold_recalibration"]["V0"]["blocks"][0]["status"] == "fixed_block0"
    assert set(loaded["shift_arm_S1"]) == set(tar.VARIANTS)
    assert "không phải kết quả" in (out / "summary.md").read_text(encoding="utf-8")


def test_smoke_ttl_invariance_by_construction(smoke_report):
    report, _ = smoke_report
    v3 = report["variants"]["V3"]["ttl_dependence"]["perturbations"]
    assert all(v3[k]["max_abs_score_change"] == 0.0 for k in v3)
    v1 = report["variants"]["V1"]["ttl_dependence"]["perturbations"]
    assert v1["hop_shift_both_-1"]["max_abs_score_change"] == 0.0
    assert v1["hop_shift_both_+1"]["max_abs_score_change"] == 0.0
    for name, r in report["variants"].items():
        assert r["t_R"] == min(v for v in r["t_R_per_seed_on_V_A"].values() if v is not None)
        assert set(r["seed_metrics"]) == {str(s) for s in tar.config(True)["seeds"]}
