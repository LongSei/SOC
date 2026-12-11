"""Test nhỏ cho evaluation/base_rate_precision.py với dữ liệu tổng hợp (không dữ liệu thật)."""
import hashlib

import numpy as np
import pandas as pd
import pytest

from evaluation import base_rate_precision as brp


def test_precision_formula_and_derived_values():
    assert brp.precision_at(0.9, 0.01, 0.5) == pytest.approx(0.9 / 0.91)
    # pi = 1% , TPR 1, FPR 1%: precision = 0.01 / (0.01 + 0.0099)
    assert brp.precision_at(1.0, 0.01, 0.01) == pytest.approx(0.01 / 0.0199)
    assert brp.fp_per_tp(1.0, 0.01, 0.01) == pytest.approx(0.99)
    day = brp.per_day(1.0, 0.01, 0.01, flows=1_000_000)
    assert day["tp"] == pytest.approx(10_000)
    assert day["fp"] == pytest.approx(9_900)
    assert day["alerts"] == pytest.approx(19_900)
    assert brp.precision_at(0.0, 0.0, 0.1) is None


def test_precision_falls_with_base_rate_and_interval_brackets_point():
    tpr, fpr = 0.998, 0.0138
    values = [brp.precision_at(tpr, fpr, pi) for pi in (0.1, 0.01, 0.001, 0.0001)]
    assert values == sorted(values, reverse=True)
    interval = brp.precision_interval([0.997, 0.999], [0.012, 0.016], 0.01)
    assert interval[0] <= brp.precision_at(tpr, fpr, 0.01) <= interval[1]
    assert brp.precision_interval(None, [0.01, 0.02], 0.01) is None


def test_wilson_contains_point_and_handles_zero():
    low, high = brp.wilson(5, 100)
    assert low < 0.05 < high
    assert brp.wilson(0, 0) is None
    assert brp.wilson(0, 10)[0] == 0.0


def test_validation_half_matches_decision_rule():
    ids = ["unsw-v1-1-1", "unsw-v1-2-7", "x"]
    expected = ["V_A" if int(hashlib.sha256(i.encode()).hexdigest(), 16) % 2 == 0 else "V_B" for i in ids]
    assert brp.validation_half(ids).tolist() == expected


def test_period_rule_boundary_and_unknown():
    jan, feb = pd.Timestamp("2015-01-22", tz="UTC").timestamp(), pd.Timestamp("2015-02-18", tz="UTC").timestamp()
    out = brp.period_of(pd.Series([f" {int(jan)}", str(int(feb)), "", "abc"]))
    assert out.tolist() == ["P1", "P2", "unknown", "unknown"]


def _raw_row(srcip, dstip, stime, label):
    row = [""] * 49
    row[0], row[2], row[28], row[48] = srcip, dstip, str(stime), str(label)
    return ",".join(row)


def _write_synthetic(tmp_path, n_files=2):
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    files = [f"F_{i}.csv" for i in range(1, n_files + 1)]
    jan = int(pd.Timestamp("2015-01-22", tz="UTC").timestamp())
    feb = int(pd.Timestamp("2015-02-18", tz="UTC").timestamp())
    rows = {files[0]: [_raw_row("10.0.0.1", "10.0.1.1", jan, 0), _raw_row("10.0.0.2", "10.0.1.1", jan + 30, 1)],
            files[1]: [_raw_row("10.0.0.1", "10.0.1.2", feb, 0), _raw_row("10.0.0.3", "10.0.1.2", feb + 5, 1)]}
    for name, lines in rows.items():
        (raw_root / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    manifest = tmp_path / "manifest.csv"
    pd.DataFrame({"file": files, "sha256": [brp.sha256_file(raw_root / f) for f in files]}).to_csv(manifest, index=False)
    ids = pd.DataFrame({"record_id": ["r2", "r3", "r1"], "source_file": [files[0], files[1], files[0]],
                        "source_row": [2, 1, 1]})
    truth = pd.DataFrame({"record_id": ids.record_id, "label": [1, 0, 0], "attack_cat": ["Exploits", "Normal", "Normal"]})
    scores = pd.DataFrame({"record_id": ids.record_id, "score": [0.9, 0.7, 0.1]})
    for name, frame in (("ids.csv", ids), ("gt.csv", truth), ("scores.csv", scores)):
        frame.to_csv(tmp_path / name, index=False)
    return raw_root, manifest, files


def test_raw_join_by_source_row_and_checksum(tmp_path):
    raw_root, manifest, files = _write_synthetic(tmp_path)
    raw = brp.read_raw_columns(raw_root, manifest_path=manifest, files=files)
    frame = brp.load_validation(tmp_path / "scores.csv", tmp_path / "ids.csv", tmp_path / "gt.csv", raw)
    assert frame.record_id.tolist() == ["r2", "r3", "r1"]
    assert frame.srcip.tolist() == ["10.0.0.2", "10.0.0.1", "10.0.0.1"]
    assert frame.period.tolist() == ["P1", "P2", "P1"]
    (raw_root / files[0]).write_text("tampered\n", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        brp.read_raw_columns(raw_root, manifest_path=manifest, files=files)


def test_raw_join_refuses_missing_rows(tmp_path):
    raw_root, manifest, files = _write_synthetic(tmp_path)
    ids = pd.read_csv(tmp_path / "ids.csv")
    ids.loc[0, "source_row"] = 99
    ids.to_csv(tmp_path / "ids.csv", index=False)
    raw = brp.read_raw_columns(raw_root, manifest_path=manifest, files=files)
    with pytest.raises(ValueError, match="no approximate join"):
        brp.load_validation(tmp_path / "scores.csv", tmp_path / "ids.csv", tmp_path / "gt.csv", raw)


def _k5_stub(points, ci):
    def entry(metric):
        return {"per_seed": {"42": {"point": points[metric], "ci_95": ci[metric]}}}
    metrics = ("recall_tR", "fpr_tR", "fpr_tR_P1", "fpr_tR_P2")
    block = {m: entry(m) for m in metrics}
    return {"settings": {"frozen_dec04": {"t_R": brp.T_R}},
            "summaries": {s: {"full": {"frozen_dec04": block}} for s in ("iid", "time15", "session")}}


def _synthetic_frame():
    rng = np.random.default_rng(0)
    n = 4000
    labels = (rng.random(n) < 0.05).astype(int)
    scores = np.where(labels == 1, 0.9, np.where(rng.random(n) < 0.02, 0.8, 0.1))
    return pd.DataFrame({"record_id": [f"r{i}" for i in range(n)], "score": scores, "label": labels,
                         "half": brp.validation_half([f"r{i}" for i in range(n)]),
                         "period": np.where(np.arange(n) % 2 == 0, "P1", "P2")})


def test_build_table_rows_counts_and_k5_consistency():
    frame = _synthetic_frame()
    vb = frame[frame.half == "V_B"]
    def rate(mask_label, per=None):
        sub = vb if per is None else vb[vb.period == per]
        lab = sub.label.to_numpy()
        alert = sub.score.to_numpy() >= brp.T_R
        return np.sum(alert & (lab == mask_label)) / np.sum(lab == mask_label)
    points = {"recall_tR": rate(1), "fpr_tR": rate(0), "fpr_tR_P1": rate(0, "P1"), "fpr_tR_P2": rate(0, "P2")}
    ci = {k: [max(0.0, v - 0.01), min(1.0, v + 0.01)] for k, v in points.items()}
    cluster = brp.cluster_ci_from_k5(_k5_stub(points, ci))
    table = brp.build_table(frame, cluster)
    assert brp.consistency_check(table["blocks"], cluster)["passed"]
    rows = [r for r in table["rows"] if r["subset"] == "V_B" and r["period"] == "all"]
    assert [r["pi_label"] for r in rows] == [str(p) for p in brp.PI_VALUES]
    observed = rows[0]
    block = table["blocks"]["V_B|all"]
    assert observed["pi"] == pytest.approx(block["attacks"] / block["rows"])
    assert observed["precision"] == pytest.approx(block["tp"] / block["alerts"])
    assert all(r["precision_cluster_95"] is not None for r in rows)
    assert all(r["precision_cluster_95"] is None for r in table["rows"] if r["subset"] != "V_B")
    p1 = [r for r in table["rows"] if r["subset"] == "V_B" and r["period"] == "P1"][0]
    assert p1["precision_cluster_95"] is not None  # FPR cụm, TPR Wilson
    bad = dict(points, fpr_tR=points["fpr_tR"] + 0.001)
    with pytest.raises(ValueError, match="disagree"):
        brp.consistency_check(table["blocks"], brp.cluster_ci_from_k5(_k5_stub(bad, ci)))
    assert "Precision theo" in brp.render_markdown({"blocks": table["blocks"], "rows": table["rows"]})
