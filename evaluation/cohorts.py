"""Development ML/ranking evaluation with an explicit expected cohort.

Ground truth is a separate evaluator input. Missing output is never Normal;
fault records are operational-only, even when someone supplies their old labels.
"""
from collections import Counter, defaultdict
import json
import math


def key(row):
    if not isinstance(row, dict):
        raise ValueError("Expected an object with run_id/event_id")
    result = tuple(row.get(name) for name in ("run_id", "event_id"))
    if any(not isinstance(value, str) or not value.strip() for value in result):
        raise ValueError("Expected nonempty string run_id/event_id")
    return result


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def finite(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def binary(value):
    return type(value) is int and value in (0, 1)


def index_rows(rows, expected):
    """Count every input row; exact repeats count once, conflicting keys not at all."""
    groups = defaultdict(list)
    invalid = unexpected = 0
    for row in rows:
        try:
            identity = key(row)
        except ValueError:
            invalid += 1
            continue
        if identity not in expected:
            unexpected += 1
            continue
        groups[identity].append(row)
    unique, conflicts = {}, set()
    duplicates = 0
    for identity, values in groups.items():
        duplicates += len(values) - 1
        fingerprints = {json.dumps(row, sort_keys=True, separators=(",", ":")) for row in values}
        if len(fingerprints) != 1:
            conflicts.add(identity)
        else:
            unique[identity] = values[0]
    return unique, conflicts, {
        "input_rows": sum(map(len, groups.values())) + invalid + unexpected,
        "duplicate_rows": duplicates,
        "conflicting_keys": len(conflicts),
        "malformed_id_rows": invalid,
        "unexpected_rows": unexpected,
    }


def prediction_state(row):
    if row is None:
        return "missing"
    status = row.get("status")
    if not isinstance(status, str):
        return "invalid_output"
    if any(name in row for name in ("label", "attack_cat", "ground_truth", "target")):
        return "invalid_output"
    if status == "success":
        if (not binary(row.get("binary_prediction")) or not finite(row.get("score"))
                or not 0 <= row["score"] <= 1 or row.get("error_code") is not None):
            return "invalid_output"
        return "scored"
    if status in {"error", "invalid", "timeout"}:
        if (row.get("score") is not None or row.get("binary_prediction") is not None
                or not isinstance(row.get("error_code"), str) or not row["error_code"].strip()):
            return "invalid_output"
        return {"error": "unscored", "invalid": "rejected", "timeout": "timeout"}[status]
    return "invalid_output"


def binary_metrics(rows):
    """Rows are (label, reported binary prediction, score), not re-thresholded."""
    tp = sum(y == 1 and pred == 1 for y, pred, _ in rows)
    fp = sum(y == 0 and pred == 1 for y, pred, _ in rows)
    tn = sum(y == 0 and pred == 0 for y, pred, _ in rows)
    fn = sum(y == 1 and pred == 0 for y, pred, _ in rows)
    positive, negative = tp + fn, tn + fp
    ap = area = None
    if positive:
        # Threshold groups keep AP invariant to ordering within tied scores.
        groups = defaultdict(list)
        for y, _, score in rows:
            groups[score].append(y)
        hits = seen = 0
        previous_recall, previous_precision = 0.0, 1.0
        ap = area = 0.0
        for score in sorted(groups, reverse=True):
            hits += sum(groups[score])
            seen += len(groups[score])
            recall, precision = hits / positive, hits / seen
            delta = recall - previous_recall
            ap += delta * precision
            area += delta * (precision + previous_precision) / 2
            previous_recall, previous_precision = recall, precision
    return {
        "samples": len(rows), "positive_samples": positive, "negative_samples": negative,
        "confusion_matrix": {"TP": tp, "FP": fp, "TN": tn, "FN": fn},
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, positive),
        "f1": ratio(2 * tp, 2 * tp + fp + fn), "fpr": ratio(fp, negative),
        "average_precision": ap, "pr_auc_trapezoid": area,
        "null_rule": "undefined denominator; AP/PR-AUC require at least one positive",
    }


def evaluate(cohort, truth_rows, observations):
    """Pure function: no server access, inference, file writes or target tuning."""
    if cohort.get("protocol_version") != "soc-evaluation-dev-v1":
        raise ValueError("Unsupported evaluator protocol_version")
    entries = cohort.get("events")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Expected nonempty predeclared events")
    expected = {}
    for entry in entries:
        identity = key(entry)
        if identity in expected:
            raise ValueError("Duplicate expected cohort key")
        if not isinstance(entry.get("cohort"), str) or entry["cohort"] not in {"detection", "fault"}:
            raise ValueError("Every expected event needs detection/fault cohort")
        expected[identity] = entry["cohort"]
    detection = {k for k, kind in expected.items() if kind == "detection"}
    n, budget = len(detection), cohort.get("k")
    if type(budget) is not int or not 1 <= budget <= n:
        raise ValueError("Development protocol requires 1 <= K <= detection N")
    priorities = cohort.get("priority_order")
    if (not isinstance(priorities, list) or not priorities
            or any(not isinstance(p, str) or not p.strip() for p in priorities)
            or len(set(priorities)) != len(priorities)):
        raise ValueError("Explicit distinct priority_order required")
    truth, truth_conflicts, truth_counts = index_rows(truth_rows, expected)
    outputs, output_conflicts, output_counts = index_rows(observations, expected)
    ground_truth = {k: row for k, row in truth.items() if binary(row.get("label"))}
    truth_counts.update(
        invalid_label_keys=sum(not binary(row.get("label")) for row in truth.values()),
        missing_detection_keys=sum(k not in ground_truth for k in detection),
        fault_labels_excluded=sum(k in ground_truth for k in expected if k not in detection),
    )
    records, scored, ranked, latency = [], [], [], []
    latency_counts = Counter()
    state_counts = {kind: Counter() for kind in ("detection", "fault")}
    for identity, kind in expected.items():
        output = outputs.get(identity)
        state = "conflict" if identity in output_conflicts else prediction_state(output)
        state_counts[kind][state] += 1
        record = {"run_id": identity[0], "event_id": identity[1], "cohort": kind,
                  "prediction_state": state, "ranking_state": "excluded_fault"}
        if kind == "detection":
            record["ground_truth_state"] = "available" if identity in ground_truth else "missing_or_invalid"
            record["ranking_state"] = "not_scored"
            if state == "scored":
                if identity in ground_truth:
                    scored.append((ground_truth[identity]["label"], output["binary_prediction"], output["score"]))
            if state in {"scored", "unscored"}:
                priority = output.get("priority")
                if priority in priorities:
                    ranked.append((identity, output))
                    record["ranking_state"] = "ranked"
                else:
                    record["ranking_state"] = "missing_or_invalid_priority"
            # Optional elapsed time is diagnostic only, not alert/brief SLO evidence.
            begin = output.get("sent_at_ms") if output else None
            end = output.get("prediction_at_ms") if output else None
            if begin is None or end is None:
                latency_counts["missing"] += 1
            elif not finite(begin) or not finite(end) or begin < 0 or end < begin:
                latency_counts["invalid"] += 1
            else:
                latency.append(end - begin)
                latency_counts["measured"] += 1
        records.append(record)
    ranked.sort(key=lambda item: (priorities.index(item[1]["priority"]), item[1].get("score") is None,
                                  -(item[1].get("score") or 0),
                                  item[0][1], item[0][0]))
    selected = ranked[:budget]
    truth_complete = all(k in ground_truth for k in detection)
    positives = sum(ground_truth[k]["label"] for k in detection) if truth_complete else None
    hits = sum(ground_truth[k]["label"] for k, _ in selected) if truth_complete else None
    successful = state_counts["detection"]["scored"]
    output_issues = any(output_counts[name] for name in ("conflicting_keys", "malformed_id_rows", "unexpected_rows"))
    truth_issues = any(truth_counts[name] for name in ("conflicting_keys", "malformed_id_rows", "unexpected_rows", "invalid_label_keys"))
    all_outputs_present = all(row["prediction_state"] not in {"missing", "conflict", "invalid_output"} for row in records)
    complete = (truth_complete and successful == n and len(ranked) == n and all_outputs_present
                and not output_issues and not truth_issues)
    ranking = {
        "N": n, "K": budget, "ranked_count": len(ranked), "unranked_count": n - len(ranked),
        "selected_count": len(selected), "unused_budget": budget - len(selected),
        "ranked_unscored": sum(row["status"] == "error" for _, row in ranked),
        "positive_count_full_cohort": positives, "positive_in_top_k": hits,
        "precision_at_k": ratio(hits, budget) if hits is not None else None,
        "recall_at_k": ratio(hits, positives) if hits is not None else None,
        "selected_ids": [{"run_id": k[0], "event_id": k[1]} for k, _ in selected],
        "priority_order": priorities, "tie_break": "score DESC, event_id ASC, run_id ASC",
        "complete": len(ranked) == n and truth_complete and not output_issues and not truth_issues,
        "interpretation": "Observed review queue, including explicit Unscored outputs with C priority; fixed K and full-cohort positives. Missing outputs are unranked, not Normal. Partial queue is not a complete ranking benchmark.",
    }
    return {
        "protocol_version": cohort["protocol_version"], "mode": "development",
        "purpose": cohort.get("purpose", "unspecified development cohort"),
        "protocol_status": "proposed_for_review",
        "status": "complete" if complete else "incomplete", "release_acceptance": False,
        "counts": {"expected_total": len(expected), "detection_N": n,
                   "fault_N": len(expected) - n, "scored_detection": successful,
                   "scoring_coverage": ratio(successful, n),
                   "prediction_states": {kind: dict(counts) for kind, counts in state_counts.items()},
                   "observations": output_counts, "ground_truth": truth_counts},
        "conditional_ml": binary_metrics(scored) if truth_complete else None,
        "conditional_ml_scope": "Only valid scored detection events; see scoring_coverage. Missing GT disables metrics.",
        "ranking": ranking, "reconciliation": records,
        "prediction_latency_ms": {"expected_N": n, "counts": dict(latency_counts),
                                  "mean": ratio(sum(latency), len(latency)),
                                  "max": max(latency) if latency else None,
                                  "scope": "Provided clocks only; not alert/brief latency or an SLO verdict"},
        "limitations": ["Development protocol proposed for B/C review; DEC01/DEC04 remain separate decisions.",
                        "Fault labels never contribute to detection metrics.",
                        "No quality targets, human review or release acceptance inferred from completeness."],
    }
