"""Xuất hồ sơ chấm đôi từ actual evaluation; để trống tên/điểm, không tự chấm human rubric."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

from llm.corpus_build import read_json
from llm.pilot import CRITERIA
from llm.retrieval import Retriever


def export_packet(run_dir, corpus_path, output_dir):
    run_dir, output_dir = Path(run_dir), Path(output_dir)
    protocol = read_json(run_dir / "protocol.json")
    records = [r for r in read_json(run_dir / "cases.json") if r["group"] == "briefs"]
    if not records:
        raise ValueError("Run has no brief cases; cannot fabricate human review material")
    retriever = Retriever(corpus_path, min_query_coverage=protocol["suite"].get("retrieval_config", {}).get("min_query_coverage", 0))
    if protocol["corpus_version"] != retriever.corpus_version or protocol["index_version"] != retriever.index_version:
        raise ValueError("Review corpus/index must match the actual run")
    output_dir.mkdir(parents=True, exist_ok=False)
    source_cases = {c["case_id"]: c for c in protocol["suite"].get("briefs", [])}
    packet = []
    for record in records:
        sources = []
        result = record.get("result")
        for source_id in (result or {}).get("source_references", []):
            try:
                sources.append(retriever.resolve(source_id))
            except KeyError:
                sources.append(dict(source_id=source_id, resolution_error="UNKNOWN_SOURCE"))
        packet.append(dict(case_id=record["case_id"], state=record["state"], result_origin=record.get("result_origin"),
                           input=record.get("input", source_cases[record["case_id"]]["job"]), result=result,
                           automated_checks=record.get("checks"), source_chunks=sources, human_review_status="not_reviewed"))
    (output_dir / "review-material.json").write_bytes((json.dumps(packet, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    with (output_dir / "human-reviews.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["case_id", "reviewer_slot", "reviewer_name", "criterion", "score_0_1_2_or_unresolved", "critical_error", "brief_quote", "reference_evidence", "reason"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for record in packet:
            for slot in ("R1", "R2"):
                for criterion in CRITERIA:
                    writer.writerow(dict(case_id=record["case_id"], reviewer_slot=slot, criterion=criterion))
    manifest = dict(case_count=len(packet), review_rows=len(packet) * 2 * len(CRITERIA), human_reviewed_cases=0,
                    corpus_version=retriever.corpus_version, index_version=retriever.index_version,
                    evaluation_protocol_sha256=hashlib.sha256((run_dir / "protocol.json").read_bytes()).hexdigest(),
                    evaluation_cases_sha256=hashlib.sha256((run_dir / "cases.json").read_bytes()).hexdigest(),
                    note="Blank reviewer slots and scores are not human approval. Review guidance is separate from grading actual briefs.")
    (output_dir / "manifest.json").write_bytes((json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return manifest


def main():
    parser = argparse.ArgumentParser(description="Export input/output/source evidence and blank two-reviewer rubric")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export_packet(args.run_dir, args.corpus, args.output_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
