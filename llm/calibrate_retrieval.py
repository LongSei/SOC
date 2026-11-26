"""Dev-only coverage sweep có protocol; không xem hoặc load eval partition."""
import argparse
import json
from pathlib import Path

from llm.corpus_build import read_json
from llm.evaluate import evaluate


def calibrate(suite_path, corpus_path, protocol_path, output_dir):
    suite, protocol = read_json(suite_path), read_json(protocol_path)
    if suite.get("partition") != "dev" or protocol.get("partition") != "dev":
        raise ValueError("Calibration accepts only dev partition")
    if suite.get("briefs"):
        raise ValueError("Retrieval calibration must not include brief/provider cases")
    candidates = protocol.get("candidate_min_query_coverage", [])
    if not candidates or any(type(x) not in {int, float} or not 0 <= x <= 1 for x in candidates) or sorted(set(candidates)) != candidates:
        raise ValueError("Coverage candidates must be unique sorted ratios")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    (output_dir / "selection-protocol.json").write_bytes((json.dumps(protocol, indent=2) + "\n").encode())
    runs, selected = [], None
    for index, coverage in enumerate(candidates):
        candidate = dict(suite, retrieval_config=dict(min_query_coverage=coverage))
        path = output_dir / f"suite-{index}.json"
        path.write_bytes((json.dumps(candidate, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        result = evaluate(path, corpus_path, output_dir / f"run-{index}")
        runs.append(dict(min_query_coverage=coverage, status=result["status"], metrics=result["metrics"],
                         gates=result["gates"], failures=result["failures"], index_version=result["index_version"]))
        if selected is None and result["status"] == "pass":
            selected = coverage
    result = dict(protocol_id=protocol["protocol_id"], partition="dev", recommended_min_query_coverage=selected,
                  candidates=runs, status="pass" if selected is not None else "fail", eval_used_for_selection=False,
                  note="Development selection only; independent evaluation and semantic sufficiency remain pending.")
    (output_dir / "selection.json").write_bytes((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return result


def main():
    parser = argparse.ArgumentParser(description="Calibrate lexical coverage using only a dev suite")
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    result = calibrate(args.suite, args.corpus, args.protocol, args.output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["status"] == "pass" else 1)


if __name__ == "__main__":
    main()
