"""Reconcile timestamped observations at a fixed cutoff, without reading C's DB."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path

from evaluation.cohorts import finite, key
from evaluation.evaluate import read_input

PENDING = {"accepted", "processing", "alert", "brief_pending"}
BRIEF = {"brief_ready", "brief_failed", "brief_fallback"}
TERMINAL = BRIEF | {"brief_not_requested", "rejected", "unscored", "not_flagged", "callback_failed", "interrupted", "internal_error"}
NON_ALERT = {"rejected", "unscored", "not_flagged"}
STAGES = ("queue_wait", "retrieval", "provider_api", "callback")


def summary(samples, expected_n, not_applicable=0):
    values = sorted(samples)
    return {"expected_N": expected_n, "measured_N": len(values),
            "not_applicable_N": not_applicable,
            "missing_N": expected_n - len(values) - not_applicable,
            "p50_ms": values[math.ceil(.5 * len(values)) - 1] if values else None,
            "p95_ms": values[math.ceil(.95 * len(values)) - 1] if values else None,
            "max_ms": max(values) if values else None, "quantile_method": "nearest_rank"}


def reconcile(manifest, observations):
    if manifest.get("protocol_version") != "soc-terminal-dev-v1":
        raise ValueError("Unsupported terminal protocol")
    cutoff, clock = manifest.get("cutoff_ms"), manifest.get("clock_id")
    if not finite(cutoff) or cutoff < 0 or not isinstance(clock, str) or not clock.strip():
        raise ValueError("Expected finite cutoff_ms and observer clock_id")
    if manifest.get("clock_kind") != "monotonic_elapsed_ms":
        raise ValueError("Use one observer monotonic clock; no cross-host timestamp subtraction")
    entries = manifest.get("events")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Expected nonempty submitted logical cohort")
    expected = {}
    for row in entries:
        identity = key(row)
        if identity in expected:
            raise ValueError("Duplicate logical event in manifest")
        sent, deadline = row.get("sent_at_ms"), row.get("deadline_ms")
        allowed = row.get("expected_terminal_states")
        if (not finite(sent) or not finite(deadline) or not 0 <= sent <= cutoff
                or deadline < sent or not isinstance(allowed, list) or not allowed
                or any(not isinstance(s, str) or s not in TERMINAL | {"timeout"} for s in allowed)
                or row.get("cohort") not in ("nominal", "fault")):
            raise ValueError("Invalid sent/deadline/expected states/cohort")
        expected[identity] = row
    grouped = defaultdict(list)
    violations = []
    counts = Counter(input_observations=0, late_observations=0, duplicate_observations=0,
                     unexpected_observations=0, invalid_observations=0)
    invalid_keys = set()

    def violation(code, identity=None):
        item = {"code": code}
        if identity:
            item.update(run_id=identity[0], event_id=identity[1])
        if item not in violations:
            violations.append(item)

    for row in observations:
        counts["input_observations"] += 1
        try:
            identity = key(row)
        except ValueError:
            counts["invalid_observations"] += 1; violation("malformed_observation_id")
            continue
        at = row.get("observed_at_ms")
        if not finite(at) or at < 0 or row.get("clock_id") != clock:
            counts["invalid_observations"] += 1; violation("invalid_observer_clock", identity)
            if identity in expected: invalid_keys.add(identity)
            continue
        # Future data never changes the state/latencies frozen at this cutoff.
        if at > cutoff:
            counts["late_observations"] += 1
            continue
        if identity not in expected:
            counts["unexpected_observations"] += 1; violation("unexpected_event", identity)
            continue
        state = row.get("state")
        valid = isinstance(state, str) and state in PENDING | TERMINAL
        valid = valid and at >= expected[identity]["sent_at_ms"] and type(row.get("alert_visible")) is bool
        valid = valid and all(row.get(name) is None or (isinstance(row[name], str) and bool(row[name].strip()))
                              for name in ("alert_id", "job_id"))
        if not valid:
            counts["invalid_observations"] += 1; violation("invalid_observation", identity)
            invalid_keys.add(identity); continue
        grouped[identity].append(row)
    records, buckets, observed_terminal = [], Counter(), Counter()
    alert_samples, brief_samples = [], []
    stage_samples = {stage: [] for stage in STAGES}
    bindings = {"alert_id": {}, "job_id": {}}
    # Cross-event ID reuse is a violation for both owners, regardless of input order.
    for identity, rows in grouped.items():
        for row in rows:
            for field, owners in bindings.items():
                value = row.get(field)
                if value:
                    if value in owners and owners[value] != identity:
                        for affected in (identity, owners[value]):
                            invalid_keys.add(affected); violation("cross_event_" + field, affected)
                    else:
                        owners[value] = identity
    for identity, expected_row in expected.items():
        rows = sorted(grouped[identity], key=lambda row: row["observed_at_ms"])
        seen, by_time, bound = set(), {}, {}
        first_terminal = first_alert = None
        unique = []
        for row in rows:
            # Only normalized fields participate; no features/brief text in report.
            signature = json.dumps({k: row.get(k) for k in ("observed_at_ms", "state", "alert_visible", "alert_id", "job_id", "stage_durations")}, sort_keys=True)
            if signature in seen:
                counts["duplicate_observations"] += 1; continue
            seen.add(signature)
            at = row["observed_at_ms"]
            if at in by_time and by_time[at] != signature:
                invalid_keys.add(identity); violation("conflicting_snapshot_at_same_time", identity)
            by_time[at] = signature
            for field in ("alert_id", "job_id"):
                value = row.get(field)
                planned = expected_row.get(field)
                if ((planned is not None and value is not None and value != planned)
                        or (field in bound and value != bound[field])):
                    invalid_keys.add(identity); violation("changed_" + field, identity)
                if value:
                    bound[field] = value
            if row["state"] == "brief_not_requested" and (not row.get("alert_id") or not row["alert_visible"]):
                violation("terminal_alert_not_readable", identity)
            if row["alert_visible"] and not row.get("alert_id"):
                invalid_keys.add(identity); violation("visible_alert_without_id", identity)
            if row["state"] in BRIEF | {"brief_pending", "callback_failed"} and not (row.get("alert_id") and row.get("job_id")):
                invalid_keys.add(identity); violation("brief_missing_binding", identity)
            if row["state"] in BRIEF | {"callback_failed"} and not row["alert_visible"]:
                violation("terminal_alert_not_readable", identity)
            if first_terminal and row["state"] != first_terminal["state"]:
                invalid_keys.add(identity); violation("terminal_state_changed", identity)
            if row["state"] in TERMINAL and first_terminal is None:
                first_terminal = row
            if row["alert_visible"] and first_alert is None:
                first_alert = row
            unique.append(row)
        deadline = expected_row["deadline_ms"]
        if identity in invalid_keys:
            outcome = "invalid"
        elif first_terminal and first_terminal["observed_at_ms"] <= deadline:
            outcome = first_terminal["state"]
        elif cutoff >= deadline:
            outcome = "timeout"
        elif unique:
            outcome = "pending"
        else:
            outcome = "missing"
        if not unique:
            violation("no_observation", identity)
        if outcome in TERMINAL | {"timeout"} and outcome not in expected_row["expected_terminal_states"]:
            violation("unexpected_terminal_outcome", identity)
        bucket = "terminal" if outcome in TERMINAL else outcome
        buckets[bucket] += 1
        if outcome in TERMINAL: observed_terminal[outcome] += 1
        alert_ms = brief_ms = None
        if identity not in invalid_keys:
            if first_alert and first_alert["observed_at_ms"] <= deadline:
                alert_ms = first_alert["observed_at_ms"] - expected_row["sent_at_ms"]
                alert_samples.append(alert_ms)
            if (first_terminal and first_terminal["state"] in BRIEF | {"callback_failed", "interrupted"}
                    and first_terminal.get("job_id") and first_terminal["observed_at_ms"] <= deadline):
                brief_ms = first_terminal["observed_at_ms"] - expected_row["sent_at_ms"]
                brief_samples.append(brief_ms)
        if outcome in BRIEF | {"callback_failed"} and (first_alert is None or first_alert["observed_at_ms"] > deadline):
            violation("alert_not_observed_readable", identity)
        stages = (first_terminal or {}).get("stage_durations", {})
        if stages is None: stages = {}
        if not isinstance(stages, dict):
            stages = {}; violation("invalid_stage_durations", identity)
        for stage in STAGES:
            duration = stages.get(stage)
            if duration is None: continue
            if (not isinstance(duration, dict) or duration.get("clock_kind") != "monotonic"
                    or not isinstance(duration.get("clock_id"), str) or not duration["clock_id"].strip()
                    or not finite(duration.get("duration_ms")) or duration["duration_ms"] < 0):
                violation("invalid_stage_duration_" + stage, identity)
            elif identity not in invalid_keys and first_terminal["observed_at_ms"] <= deadline:
                stage_samples[stage].append(duration["duration_ms"])
        records.append({"run_id": identity[0], "event_id": identity[1], "cohort": expected_row["cohort"],
                        "outcome": outcome, "bucket": bucket, "observed_states": [r["state"] for r in unique],
                        "alert_id": bound.get("alert_id"), "job_id": bound.get("job_id"),
                        "observations_before_cutoff": len(unique), "deadline_ms": deadline,
                        "terminal_observed_after_deadline": bool(first_terminal and first_terminal["observed_at_ms"] > deadline),
                        "alert_visible_latency_ms": alert_ms, "brief_terminal_latency_ms": brief_ms})
    n = len(expected)
    alert_na = sum(r["outcome"] in NON_ALERT and not r["alert_id"] for r in records)
    brief_na = sum(r["outcome"] in NON_ALERT | {"brief_not_requested"} and not r["job_id"] for r in records)
    ledger = {name: buckets[name] for name in ("terminal", "pending", "timeout", "missing", "invalid")}
    return {"protocol_version": manifest["protocol_version"], "mode": "development",
            "release_acceptance": False, "cutoff_ms": cutoff, "clock_id": clock,
            "status": "violations" if violations else ("in_progress" if buckets["pending"] else "complete"),
            "submitted_logical_events": n, "outcomes": ledger, "terminal_states": dict(observed_terminal),
            "count_equation_holds": sum(ledger.values()) == n,
            "accounted_without_missing_or_invalid": buckets["missing"] == buckets["invalid"] == 0,
            "terminal_completion_rate": buckets["terminal"] / n,
            "timeout_rate": buckets["timeout"] / n, "observation_counts": dict(counts),
            "cohorts": {kind: dict(Counter(r["outcome"] for r in records if r["cohort"] == kind)) for kind in ("nominal", "fault")},
            "latency": {"alert_visible": summary(alert_samples, n, alert_na), "brief_terminal": summary(brief_samples, n, brief_na),
                        "producer_stages": {s: summary(values, n) for s, values in stage_samples.items()}},
            "records": records, "violations": violations,
            "limitations": ["Observed API readability/terminal time includes transport and polling; not browser paint or exact server completion.",
                            "One monotonic observer clock per run; producer stages require explicit local monotonic durations.",
                            "Timeout is an evaluator deadline outcome, not a write to C or proof of successful processing.",
                            "All expected events remain in denominators. Small development runs do not establish load/SLO acceptance."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("manifest", "observations", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args(argv)
    manifest, mh = read_input(args.manifest)
    observations, oh = read_input(args.observations)
    if not isinstance(manifest, dict) or not isinstance(observations, list):
        parser.error("Expected manifest object and observation array/JSONL")
    report = reconcile(manifest, observations)
    report["input_hashes"] = {"manifest": mh, "observations": oh}
    report["source_hashes"] = {p: hashlib.sha256(Path(__file__).with_name(p).read_bytes()).hexdigest()
                               for p in ("terminal.py", "cohorts.py", "evaluate.py")}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    print(json.dumps({"status": report["status"], "outcomes": report["outcomes"], "release_acceptance": False}))
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
