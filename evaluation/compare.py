"""Compare two development reports only when their cohort/truth/method match."""
import argparse
import hashlib
import json
from pathlib import Path


def compare(baseline, candidate):
    for report in (baseline, candidate):
        if report.get("protocol_version") != "soc-evaluation-dev-v1" or report.get("mode") != "development":
            raise ValueError("Expected development evaluator reports")
    for name in ("cohort", "truth"):
        first = baseline.get("inputs", {}).get(name, {}).get("sha256")
        second = candidate.get("inputs", {}).get(name, {}).get("sha256")
        if not isinstance(first, str) or len(first) != 64 or first != second:
            raise ValueError("Cannot compare different or unpinned " + name)
    if not baseline.get("evaluator_sources") or baseline["evaluator_sources"] != candidate.get("evaluator_sources"):
        raise ValueError("Evaluator sources must match")
    metrics = {}
    for group, fields in {"conditional_ml": ["precision", "recall", "f1", "fpr", "average_precision", "pr_auc_trapezoid"],
                          "ranking": ["precision_at_k", "recall_at_k"]}.items():
        for field in fields:
            before = (baseline.get(group) or {}).get(field)
            after = (candidate.get(group) or {}).get(field)
            metrics[field] = {"baseline": before, "candidate": after,
                              "delta": after - before if before is not None and after is not None else None}
    return {"mode": "development", "release_acceptance": False,
            "status": "complete" if all(r["status"] == "complete" for r in (baseline, candidate)) else "incomplete",
            "counts": {"baseline": baseline["counts"], "candidate": candidate["counts"]},
            "metrics": metrics, "target_verdict": "not_assessed",
            "limitations": ["Conditional ML subsets can differ: compare coverage before interpreting deltas.",
                            "No automatic winner or acceptance; DEC04 targets and independent review are required."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "candidate", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args(argv)
    reports, hashes = {}, {}
    for name in ("baseline", "candidate"):
        raw = getattr(args, name).read_bytes()
        reports[name] = json.loads(raw)
        hashes[name] = hashlib.sha256(raw).hexdigest()
    result = compare(reports["baseline"], reports["candidate"])
    result["report_sha256"] = hashes
    result["comparison_source_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"status": result["status"], "target_verdict": result["target_verdict"]}))
    return 0 if result["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
