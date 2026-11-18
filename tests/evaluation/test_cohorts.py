import copy
import json

import pytest

from evaluation.cohorts import binary_metrics, evaluate
from evaluation.evaluate import main


def example():
    cohort = {"protocol_version": "soc-evaluation-dev-v1", "k": 2,
              "priority_order": ["Critical", "High", "Medium", "Low", "Unscored"],
              "events": [{"run_id": "r", "event_id": str(i), "cohort": "detection"} for i in range(4)]}
    truth = [{"run_id": "r", "event_id": str(i), "label": y} for i, y in enumerate([1, 0, 1, 0])]
    outputs = [{"run_id": "r", "event_id": str(i), "status": "success",
                "binary_prediction": pred, "score": score, "priority": priority}
               for i, (pred, score, priority) in enumerate([(1, .9, "High"), (1, .8, "High"),
                                                           (0, .4, "Low"), (0, .1, "Low")])]
    return cohort, truth, outputs


def test_hand_computed_confusion_ap_auc_and_full_cohort_ranking():
    report = evaluate(*example())
    metrics = report["conditional_ml"]
    assert metrics["confusion_matrix"] == {"TP": 1, "FP": 1, "TN": 1, "FN": 1}
    for name in ("precision", "recall", "f1", "fpr"):
        assert metrics[name] == .5
    assert metrics["average_precision"] == pytest.approx(5 / 6)
    assert metrics["pr_auc_trapezoid"] == pytest.approx(19 / 24)
    assert report["ranking"]["precision_at_k"] == .5
    assert report["ranking"]["recall_at_k"] == .5
    assert report["status"] == "complete"
    assert report["release_acceptance"] is False


def test_priority_then_score_then_event_id_even_at_k_boundary():
    c, t, o = example()
    o[2].update(priority="Critical", score=.01)
    o[0]["score"] = o[1]["score"] = .8
    report = evaluate(c, t, list(reversed(o)))
    assert [r["event_id"] for r in report["ranking"]["selected_ids"]] == ["2", "0"]
    assert report["ranking"]["recall_at_k"] == 1


def test_ap_ties_grouped_and_distinct_from_trapezoid():
    rows = [(1, 1, .5), (0, 1, .5)]
    assert binary_metrics(rows)["average_precision"] == .5
    assert binary_metrics(rows)["pr_auc_trapezoid"] == .75
    assert binary_metrics(rows) == binary_metrics(rows[::-1])


@pytest.mark.parametrize("seed", [0, 7, 42])
def test_ap_and_auc_agree_with_independent_sklearn_reference(seed):
    import random
    from sklearn.metrics import average_precision_score, auc, precision_recall_curve
    rng = random.Random(seed)
    y = [0, 1] + [rng.randrange(2) for _ in range(30)]
    scores = [rng.choice([.1, .3, .5, .9]) for _ in y]
    metrics = binary_metrics([(a, int(s >= .5), s) for a, s in zip(y, scores)])
    precision, recall, _ = precision_recall_curve(y, scores)
    assert metrics["average_precision"] == pytest.approx(average_precision_score(y, scores))
    assert metrics["pr_auc_trapezoid"] == pytest.approx(auc(recall, precision))


def test_missing_keeps_N_positive_denominator_and_unused_budget():
    c, t, o = example()
    report = evaluate(c, t, o[:1])
    assert report["counts"]["detection_N"] == 4
    assert report["counts"]["scoring_coverage"] == .25
    assert report["counts"]["prediction_states"]["detection"] == {"scored": 1, "missing": 3}
    assert report["conditional_ml"]["recall"] == 1
    assert report["ranking"]["positive_count_full_cohort"] == 2
    assert report["ranking"]["precision_at_k"] == .5
    assert report["ranking"]["recall_at_k"] == .5
    assert report["ranking"]["unused_budget"] == 1
    assert report["ranking"]["complete"] is False
    assert report["status"] == "incomplete"


def test_identical_retries_do_not_inflate_denominator_or_metrics():
    c, t, o = example()
    report = evaluate(c, t * 2, o + [dict(o[0])] * 5)
    assert report["conditional_ml"] == evaluate(c, t, o)["conditional_ml"]
    assert report["counts"]["observations"]["duplicate_rows"] == 5
    assert report["counts"]["ground_truth"]["duplicate_rows"] == 4
    assert report["counts"]["detection_N"] == 4


def test_conflicting_duplicate_excludes_key_without_selecting_best():
    c, t, o = example()
    report = evaluate(c, t, o + [dict(o[0], score=.2)])
    assert report["counts"]["observations"]["conflicting_keys"] == 1
    assert report["counts"]["prediction_states"]["detection"]["conflict"] == 1
    assert report["conditional_ml"]["samples"] == 3
    assert report["ranking"]["positive_count_full_cohort"] == 2
    assert report["status"] == "incomplete"


def test_boolean_duplicate_not_equal_to_integer_target_or_prediction():
    c, t, o = example()
    report = evaluate(c, t + [dict(t[0], label=True)], o)
    assert report["conditional_ml"] is None
    assert report["counts"]["ground_truth"]["conflicting_keys"] == 1
    report = evaluate(c, t, o + [dict(o[0], binary_prediction=True)])
    assert report["counts"]["observations"]["conflicting_keys"] == 1


def test_fault_truth_and_perfect_fault_scores_cannot_improve_detection():
    c, t, o = example()
    baseline = evaluate(c, t, o)
    c["events"].append({"run_id": "fault", "event_id": "0", "cohort": "fault"})
    t.append({"run_id": "fault", "event_id": "0", "label": 1})
    o.append(dict(o[0], run_id="fault", score=1, priority="Critical"))
    report = evaluate(c, t, o)
    assert report["conditional_ml"] == baseline["conditional_ml"]
    assert report["ranking"] == baseline["ranking"]
    assert report["counts"]["fault_N"] == 1
    assert report["counts"]["ground_truth"]["fault_labels_excluded"] == 1
    assert report["reconciliation"][-1]["ranking_state"] == "excluded_fault"


def test_missing_fault_output_is_reported_even_when_detection_complete():
    c, t, o = example()
    c["events"].append({"run_id": "fault", "event_id": "0", "cohort": "fault"})
    report = evaluate(c, t, o)
    assert report["status"] == "incomplete"
    assert report["counts"]["prediction_states"]["fault"] == {"missing": 1}


@pytest.mark.parametrize("changes", [{"score": float("nan")}, {"score": True}, {"score": 1.1},
                                     {"score": 10 ** 400}, {"status": []}, {"status": {}},
                                     {"score": None}, {"binary_prediction": True},
                                     {"binary_prediction": 1.0}, {"status": "pending"},
                                     {"label": 1}, {"error_code": "ERR"}])
def test_invalid_outputs_never_become_normal(changes):
    c, t, o = example()
    o[0].update(changes)
    report = evaluate(c, t, o)
    assert report["counts"]["prediction_states"]["detection"]["invalid_output"] == 1
    assert report["conditional_ml"]["samples"] == 3
    assert report["status"] == "incomplete"


@pytest.mark.parametrize("status,state", [("error", "unscored"), ("invalid", "rejected"), ("timeout", "timeout")])
def test_operational_failure_counts_keep_detection_denominator(status, state):
    c, t, o = example()
    o[0].update(status=status, score=None, binary_prediction=None, error_code="ERR_TEST")
    report = evaluate(c, t, o)
    assert report["counts"]["prediction_states"]["detection"][state] == 1
    assert report["counts"]["detection_N"] == 4
    assert report["conditional_ml"]["samples"] == 3
    o[0]["binary_prediction"] = 0
    assert evaluate(c, t, o)["counts"]["prediction_states"]["detection"]["invalid_output"] == 1


def test_unknown_ids_and_malformed_rows_visible_not_joined_by_event_id_only():
    c, t, o = example()
    wrong = dict(o.pop(0), run_id="another-run")
    report = evaluate(c, t, o + [wrong, {"event_id": "0"}, None])
    assert report["counts"]["observations"]["unexpected_rows"] == 1
    assert report["counts"]["observations"]["malformed_id_rows"] == 2
    assert report["counts"]["prediction_states"]["detection"]["missing"] == 1


@pytest.mark.parametrize("kind", ["missing", "conflict", "invalid"])
def test_incomplete_truth_disables_metrics_instead_of_shrinking_N(kind):
    c, t, o = example()
    if kind == "missing": t.pop()
    if kind == "conflict": t.append(dict(t[0], label=0))
    if kind == "invalid": t[0]["label"] = "1"
    report = evaluate(c, t, o)
    assert report["conditional_ml"] is None
    assert report["ranking"]["precision_at_k"] is None
    assert report["ranking"]["recall_at_k"] is None
    assert report["ranking"]["N"] == 4


def test_zero_positive_and_zero_negative_denominators_are_null():
    c, t, o = example()
    for row in t: row["label"] = 0
    report = evaluate(c, t, o)
    for field in ("recall", "average_precision", "pr_auc_trapezoid"):
        assert report["conditional_ml"][field] is None
    assert report["ranking"]["recall_at_k"] is None
    assert report["ranking"]["precision_at_k"] == 0
    for row in t: row["label"] = 1
    assert evaluate(c, t, o)["conditional_ml"]["fpr"] is None


@pytest.mark.parametrize("k", [0, 5, -1, True, 2.5])
def test_invalid_K_rejected_without_clamping(k):
    c, t, o = example(); c["k"] = k
    with pytest.raises(ValueError, match="K"):
        evaluate(c, t, o)


def test_missing_priority_does_not_remove_event_from_ml_or_cohort():
    c, t, o = example(); del o[0]["priority"]
    report = evaluate(c, t, o)
    assert report["conditional_ml"]["samples"] == 4
    assert report["ranking"]["unranked_count"] == 1
    assert report["status"] == "incomplete"


def test_unscored_review_queue_preserves_C_priority_with_null_score_last():
    c, t, o = example(); c["k"] = 4
    o[0].update(status="error", binary_prediction=None, score=None, error_code="ERR_ML", priority="Unscored")
    report = evaluate(c, t, o)
    assert [r["event_id"] for r in report["ranking"]["selected_ids"]] == ["1", "2", "3", "0"]
    assert report["conditional_ml"]["samples"] == 3
    assert report["ranking"]["ranked_unscored"] == 1
    assert report["ranking"]["recall_at_k"] == 1
    assert report["status"] == "incomplete"


def test_latency_has_its_own_missing_invalid_denominators():
    c, t, o = example()
    o[0].update(sent_at_ms=100, prediction_at_ms=130)
    o[1].update(sent_at_ms=100, prediction_at_ms=90)
    o[2].update(sent_at_ms=False, prediction_at_ms=1)
    report = evaluate(c, t, o)
    assert report["prediction_latency_ms"]["counts"] == {"measured": 1, "invalid": 2, "missing": 1}
    assert report["prediction_latency_ms"]["mean"] == 30


def test_cli_pins_inputs_and_source_refuses_overwrite_and_reports_incomplete(tmp_path):
    c, t, o = example()
    for name, value in [("cohort", c), ("truth", t), ("observations", o)]:
        (tmp_path / f"{name}.json").write_text(json.dumps(value))
    args = [part for name in ("cohort", "truth", "observations")
            for part in ("--" + name, str(tmp_path / f"{name}.json"))]
    output = tmp_path / "report.json"
    assert main(args + ["--output", str(output)]) == 0
    report = json.loads(output.read_text())
    assert all(len(v["sha256"]) == 64 for v in report["inputs"].values())
    assert len(report["evaluator_sources"]) == 2
    with pytest.raises(SystemExit): main(args + ["--output", str(output)])
    (tmp_path / "observations.json").write_text("[]")
    assert main(args + ["--output", str(tmp_path / "missing.json")]) == 2
    (tmp_path / "truth.csv").write_text("run_id,event_id,label\nr,0,1\nr,1,0\nr,2,1\nr,3,0\n")
    args[3] = str(tmp_path / "truth.csv")
    assert main(args + ["--output", str(tmp_path / "csv.json")]) == 2


def test_invalid_expected_cohort_fails_without_guessing_membership():
    c, t, o = example()
    for change in (lambda x: x["events"].append(dict(x["events"][0])),
                   lambda x: x["events"][0].pop("cohort"),
                   lambda x: x.update(priority_order=["High", "High"])):
        bad = copy.deepcopy(c); change(bad)
        with pytest.raises(ValueError): evaluate(bad, t, o)


def test_comparison_refuses_different_cohort_truth_or_evaluator():
    from evaluation.compare import compare
    report = evaluate(*example())
    report["inputs"] = {"cohort": {"sha256": "a" * 64}, "truth": {"sha256": "b" * 64}}
    report["evaluator_sources"] = {"cohorts.py": "c" * 64}
    result = compare(report, copy.deepcopy(report))
    assert result["target_verdict"] == "not_assessed"
    assert result["metrics"]["recall"]["delta"] == 0
    for name in ("cohort", "truth"):
        other = copy.deepcopy(report); other["inputs"][name]["sha256"] = "d" * 64
        with pytest.raises(ValueError, match=name): compare(report, other)
    other = copy.deepcopy(report); other["evaluator_sources"] = {}
    with pytest.raises(ValueError, match="sources"): compare(report, other)
    other = copy.deepcopy(report); other["status"] = "incomplete"
    assert compare(report, other)["status"] == "incomplete"


def test_proposed_input_pins_match_repository_without_claiming_approval():
    import hashlib
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    proposal = json.loads((root / "data/protocols/v0.2-evaluation-inputs.proposed.json").read_text())
    assert proposal["status"] == "proposed_for_B_C_review"
    assert proposal["peer_approval"] is None
    assert set(proposal["required_protocol_keys"]) == {"dataset_files_and_checksums", "split_protocol", "feature_allowlist_and_units"}
    for pin in proposal["pins"].values():
        assert hashlib.sha256((root / pin["path"]).read_bytes()).hexdigest() == pin["sha256"]
