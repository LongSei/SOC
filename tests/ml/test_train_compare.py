import argparse
import numpy as np
import pytest

from ml.train_compare import estimator_pair, parse_seeds, ranking_at_k, threshold_report


def test_estimator_pair_uses_same_seed_and_distinct_candidate_configuration():
    pair = estimator_pair(42, candidate_max_iter=200)
    assert set(pair) == {"baseline", "candidate"}
    assert pair["baseline"].random_state == pair["candidate"].random_state == 42
    assert pair["baseline"].max_iter == 100
    assert pair["candidate"].max_iter == 200
    assert pair["baseline"].class_weight == pair["candidate"].class_weight == "balanced"
    assert pair["baseline"].learning_rate != pair["candidate"].learning_rate


def test_parse_seeds_preserves_all_requested_seeds_and_rejects_duplicates():
    assert parse_seeds("42,43,44") == [42, 43, 44]
    with pytest.raises(argparse.ArgumentTypeError):
        parse_seeds("42,42")
    with pytest.raises(argparse.ArgumentTypeError):
        parse_seeds("")


def test_ranking_at_k_uses_full_n_and_deterministic_record_id_tie_break():
    result = ranking_at_k(
        labels=[1, 0, 1, 0],
        scores=[0.9, 0.9, 0.7, 0.1],
        ids=["b", "a", "c", "d"],
        ks=[1, 2],
    )
    assert result["status"] == "provisional_not_dec04"
    assert result["n"] == 4
    assert result["results"][0] == {
        "k": 1, "n": 4, "positive_total": 2, "positive_in_top_k": 0,
        "precision_at_k": 0.0, "recall_at_k": 0.0, "unused_budget": 0,
    }
    assert result["results"][1]["positive_in_top_k"] == 1
    assert result["results"][1]["precision_at_k"] == 0.5
    assert result["results"][1]["recall_at_k"] == 0.5


def test_ranking_does_not_clamp_k_to_n():
    with pytest.raises(ValueError, match="never clamped"):
        ranking_at_k([0, 1], [0.1, 0.9], ["a", "b"], [3])


def test_ranking_without_k_is_explicitly_blocked():
    result = ranking_at_k([0, 1], [0.1, 0.9], ["a", "b"], [])
    assert result["status"] == "blocked_no_approved_k"
    assert result["results"] == []


def test_threshold_report_includes_fpr_ap_pr_auc_and_rare_slice_denominators():
    rows = threshold_report(
        labels=np.array([0, 0, 1, 1]),
        scores=np.array([0.1, 0.4, 0.35, 0.8]),
        categories=np.array(["Normal", "Normal", "Analysis", "Worms"]),
    )
    assert len(rows) == 17
    metrics = rows[8]["metrics"]  # threshold 0.50
    assert {"recall", "fpr", "precision", "f1", "average_precision", "pr_auc_trapezoid"} <= set(metrics)
    slices = rows[8]["rare_attack_category_slices"]
    assert sum(item["samples"] for item in slices) == 2
    assert all("recall_wilson_95" in item and item["samples"] >= 1 for item in slices)


def test_run_experiment_writes_paired_isolated_bundles_and_comparison(tmp_path, monkeypatch):
    import json
    from pathlib import Path

    import pandas as pd

    from ml import train_compare

    dataset_root = tmp_path / "dataset"
    dataset_root.mkdir()
    (dataset_root / "split_manifest.json").write_text(json.dumps({"dataset_version": "2.0.0"}))
    for name in train_compare.REQUIRED_DATASET_FILES:
        path = dataset_root / name
        if not path.exists():
            path.write_text("fixture-only checksum input\n")

    rng = np.random.default_rng(11)
    feature_columns = [
        "proto", "state", "dur", "sbytes", "dbytes", "sttl", "dttl", "sloss", "dloss",
        "service", "sload", "dload", "spkts", "dpkts", "swin", "dwin", "stcpb", "dtcpb",
        "smeansz", "dmeansz", "trans_depth", "res_bdy_len", "tcprtt", "synack", "ackdat",
        "is_sm_ips_ports", "ct_state_ttl", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd",
        "ct_srv_src", "ct_srv_dst", "ct_dst_ltm", "ct_src_ltm", "ct_src_dport_ltm",
        "ct_dst_sport_ltm", "ct_dst_src_ltm", "sport", "dsport", "sjit", "djit", "sintpkt", "dintpkt",
    ]

    (dataset_root / "split_manifest.json").write_text(
        json.dumps({
            "dataset_version": "2.0.0",
            "feature_columns": feature_columns
        })
    )

    def frame_and_ids(n, prefix):
        frame = pd.DataFrame(index=range(n))
        for column in feature_columns:
            if column == "proto":
                frame[column] = ["tcp", "udp", "icmp"] * (n // 3) + ["tcp"] * (n % 3)
            elif column == "state":
                frame[column] = ["FIN", "CON", "INT"] * (n // 3) + ["FIN"] * (n % 3)
            elif column == "service":
                frame[column] = ["http", "dns", "-"] * (n // 3) + ["http"] * (n % 3)
            else:
                frame[column] = rng.normal(size=n)
        labels = np.array([index % 2 for index in range(n)], dtype=int)
        frame["sbytes"] = frame["sbytes"] + labels * 2.0
        ids = pd.DataFrame({"record_id": [f"{prefix}-{index:03d}" for index in range(n)]})
        return frame, labels, ids

    train_x, train_y, train_ids = frame_and_ids(80, "train")
    val_x, val_y, val_ids = frame_and_ids(20, "validation")
    attack_categories = ["Analysis" if index % 4 == 0 else "Worms" for index in range(20)]
    (pd.DataFrame({"record_id": val_ids["record_id"], "attack_cat": attack_categories})
       .to_csv(dataset_root / "validation_ground_truth.csv", index=False))

    def fake_load_split(_root, split, with_labels=True):
        assert with_labels is True
        return (train_x, train_y, train_ids) if split == "train" else (val_x, val_y, val_ids)

    monkeypatch.setattr(train_compare, "load_split", fake_load_split)
    output_root = tmp_path / "runs"
    run_dir = train_compare.run_experiment(dataset_root, output_root, [42], [], 120)

    summary = json.loads(
        (run_dir / "experiment.json").read_text(encoding="utf-8")
    )
    comparison = json.loads((run_dir / "comparisons/seed-42.json").read_text())
    assert summary["release_acceptance"] is False
    assert summary["run_records"][0]["selection_status"] == "blocked_DEC04"
    assert comparison["winner"] is None
    assert comparison["final_test_accessed"] is False

    for role in ("baseline", "candidate"):
        bundle = run_dir / "bundles" / role / "seed-42"
        manifest = json.loads((bundle / "manifest.json").read_text())
        report = json.loads((run_dir / "reports" / role / "seed-42.json").read_text())
        assert manifest["event_feature_count"] == 43
        assert manifest["model_feature_count"] == 43
        assert manifest["excluded_from_model_features"] == []
        assert manifest["threshold_selection"]["selected_threshold"] is None
        assert set(manifest["artifacts"]) == {
            "model.joblib", "preprocessor.joblib", "metadata.json", "training_receipt.json"
        }
        assert len(report["threshold_sweep"]) == 17
        assert report["ranking"]["status"] == "blocked_no_approved_k"
        assert report["final_test_accessed"] is False
