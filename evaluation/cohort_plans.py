"""Build/check five separate proposed development manifests; never freeze a version."""
import argparse
import hashlib
import json
from pathlib import Path

from evaluation.paired_validation import child, digest, json_file

GROUPS = ("ml_ranking", "retrieval_brief", "user_tasks", "load", "fault")
REPLAY = "data/fixtures/unsw-v2-development/runtime/replay.jsonl"
BOUNDARIES = "data/fixtures/v0.1.0-a-boundaries/cases.json"
FORBIDDEN = {"label", "attack_cat", "ground_truth", "target"}
SETTINGS = {
    "ml_ranking": ["ground_truth_sha256", "K", "policy_sha256"],
    "retrieval_brief": ["corpus_sha256", "query_gold_sha256", "rubric_sha256", "worker_version"],
    "user_tasks": ["participant_N", "answer_key_sha256", "assignment_sha256", "rubric_sha256"],
    "load": ["rate_per_second", "duration_seconds", "hardware_sha256"],
    "fault": ["backend_commit"],
}
DECISIONS = {"ml_ranking": ["DEC01", "DEC04"], "retrieval_brief": ["DEC03", "DEC06"],
             "user_tasks": ["DEC07"], "load": ["DEC05"], "fault": ["DEC02", "DEC05"]}


def no_labels(value):
    if isinstance(value, dict):
        return not FORBIDDEN.intersection(value) and all(no_labels(v) for v in value.values())
    if isinstance(value, list):
        return all(no_labels(v) for v in value)
    return True


def source_cases(root, group, seed):
    if group == "fault":
        body = json_file(root / BOUNDARIES)
        return [{"case_id": r["case_id"], "source_case_id": r["case_id"],
                 "expected_behavior": {k: r[k] for k in ("expected_http_statuses", "inference_allowed", "expected_stored_events", "same_alert_on_retry")}}
                for r in body["cases"]]
    if group == "user_tasks":
        return []  # No matched, reviewed task fixtures/participants have been handed to A.
    events = [json.loads(line) for line in (root / REPLAY).read_text().splitlines() if line.strip()]
    ids = [r["event_id"] for r in events]
    if len(ids) != len(set(ids)) or not ids:
        raise ValueError("Replay logical IDs must be nonempty/unique")
    if group == "retrieval_brief":
        # Selection depends on input IDs + seed only, never on model/brief success.
        ids = sorted(ids, key=lambda i: (hashlib.sha256(f"{seed}:{i}".encode()).hexdigest(), i))[:5]
    expectations = {
        "ml_ranking": "Join every submitted ID; missing/unscored remain in N; score only with separate verified truth.",
        "retrieval_brief": "Readable alert survives missing-source/brief failure; citations match pinned snapshot.",
        "load": "Account for every logical event once; retries do not increase N; observe alert and brief separately.",
    }
    return [{"case_id": i, "source_event_id": i, "expected_behavior": expectations[group]} for i in ids]


def build(root):
    root = Path(root)
    plans = []
    for group in GROUPS:
        source = BOUNDARIES if group == "fault" else REPLAY
        cases = source_cases(root, group, 42)
        settings = {name: None for name in SETTINGS[group]}
        settings.update(cutoff_ms=None, deadline_ms=None)
        plans.append({"protocol_version": "soc-cohort-plan-dev-v1", "task_id": "v0.4.0-A",
                      "group": group, "status": "proposed", "scope": "development_only",
                      "release_acceptance": False, "seed": 42,
                      "sources": [{"path": source, "sha256": digest(root / source)}],
                      "selection_rule": "all_input_cases" if group == "fault" else
                          ("pending_matched_task_selection" if group == "user_tasks" else
                           "sha256_seed_event_id_first_5" if group == "retrieval_brief" else "all_replay_ids"),
                      "expected_N": len(cases), "denominator_unit": "task_cases" if group == "user_tasks" else
                          "fault_scenarios" if group == "fault" else "logical_events",
                      "cases": cases, "detection_metrics_eligible": group == "ml_ranking",
                      "decision_dependencies": DECISIONS[group], "settings": settings,
                      "independent_review": None,
                      "limitations": ["Input fixture has development exposure; cannot silently reuse as blind final cohort.",
                                      "Each group keeps its own denominator; no pooling across event/case/participant units."]})
    return plans


def assess(plan, root):
    root = Path(root)
    if (plan.get("protocol_version") != "soc-cohort-plan-dev-v1" or plan.get("status") != "proposed"
            or plan.get("scope") != "development_only" or plan.get("release_acceptance") is not False):
        raise ValueError("Only proposed development plans supported; not a freeze/acceptance tool")
    group = plan.get("group")
    if group not in GROUPS or type(plan.get("seed")) is not int or plan["seed"] != 42:
        raise ValueError("Unsupported group/selection seed")
    if not no_labels(plan):
        raise ValueError("Labels/answer lookup fields must not be embedded in cases")
    sources = plan.get("sources")
    source = BOUNDARIES if group == "fault" else REPLAY
    if not isinstance(sources, list) or len(sources) != 1 or sources[0].get("path") != source:
        raise ValueError("Expected pinned input source")
    if digest(child(root, source)) != sources[0].get("sha256"):
        raise ValueError("Source hash mismatch")
    expected = source_cases(root, group, plan["seed"])
    if plan.get("cases") != expected or type(plan.get("expected_N")) is not int or plan["expected_N"] != len(expected):
        raise ValueError("Membership/expectations/N differ from predeclared source selection")
    if plan.get("detection_metrics_eligible") is not (group == "ml_ranking"):
        raise ValueError("Fault/load/brief/user cases cannot acquire detection labels")
    # Validate invariant metadata as well as case membership.
    canonical = next(p for p in build(root) if p["group"] == group)
    for name in ("task_id", "selection_rule", "denominator_unit", "decision_dependencies"):
        if plan.get(name) != canonical[name]:
            raise ValueError("Unexpected plan metadata: " + name)
    settings = plan.get("settings")
    required = SETTINGS[group] + ["cutoff_ms", "deadline_ms"]
    if not isinstance(settings, dict) or set(settings) != set(required):
        raise ValueError("Settings keys mismatch")
    for key, value in settings.items():
        if value is None:
            continue
        if key.endswith("sha256"):
            if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
                raise ValueError("Invalid settings digest")
        elif key == "backend_commit":
            if not isinstance(value, str) or len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
                raise ValueError("Pin full backend commit")
        elif key == "worker_version":
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Worker version missing")
        elif type(value) not in (int, float) or not 0 < value < float("inf"):
            raise ValueError("Positive finite numeric setting required")
    if settings.get("K") is not None and (type(settings["K"]) is not int or settings["K"] > len(expected)):
        raise ValueError("K must be integer <= full N")
    if settings.get("participant_N") is not None and type(settings["participant_N"]) is not int:
        raise ValueError("Participant count must be integer")
    blockers = ["pending:" + d for d in plan["decision_dependencies"]]
    blockers += ["missing_setting:" + name for name in required if settings[name] is None]
    if not expected:
        blockers.append("no_reviewed_task_cases")
    if plan.get("independent_review") is None:
        blockers.append("independent_review_missing")
    # Decision references are proposals, not accepted confirmations.
    return {"group": group, "expected_N": len(expected), "integrity": "valid", "readiness": "blocked",
            "blockers": blockers, "release_acceptance": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output-dir", type=Path)
    action.add_argument("--check-dir", type=Path)
    parser.add_argument("--require-ready", action="store_true")
    args = parser.parse_args(argv)
    if args.output_dir:
        plans = build(args.root)
        reports = [assess(p, args.root) for p in plans]
        args.output_dir.mkdir(parents=True, exist_ok=False)
        for p in plans:
            (args.output_dir / (p["group"] + ".json")).write_text(json.dumps(p, ensure_ascii=False, indent=2) + "\n")
    else:
        if {p.name for p in args.check_dir.glob("*.json")} != {g + ".json" for g in GROUPS}:
            raise ValueError("Exactly five group manifests required")
        reports = []
        for group in GROUPS:
            plan = json_file(args.check_dir / (group + ".json"))
            if plan.get("group") != group:
                raise ValueError("Group filename does not match plan")
            reports.append(assess(plan, args.root))
    print(json.dumps({"integrity": "valid", "groups": reports, "release_acceptance": False}, ensure_ascii=False))
    return 2 if args.require_ready else 0


if __name__ == "__main__":
    raise SystemExit(main())
