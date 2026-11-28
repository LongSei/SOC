"""Compile gold PDF spans → chunk IDs, không chạy retriever hoặc sinh relevance labels."""
import argparse
import hashlib
import json
from pathlib import Path

from llm.corpus_build import load_build, read_json


def prepare(spans_path, corpus_path, output_path, partition):
    if partition not in {"dev", "eval"}:
        raise ValueError("Partition must be dev/eval")
    spans_path, output_path = Path(spans_path), Path(output_path)
    if output_path.exists():
        raise FileExistsError("Use a new suite path")
    annotations, corpus = read_json(spans_path), load_build(corpus_path)
    all_cases = annotations["cases"]
    if len({case["case_id"] for case in all_cases}) != len(all_cases):
        raise ValueError("Duplicate annotation case ID")
    result = []
    for case in all_cases:
        if case["partition"] != partition:
            continue
        ids = set()
        for span in case["spans"]:
            if not isinstance(span.get("quote"), str) or not span["quote"].strip():
                raise ValueError("Gold quote must be nonempty")
            matches = [chunk["source_id"] for chunk in corpus["chunks"] if chunk["document_id"] == span["document_id"]
                       and chunk["page"] == span["page"] and span["quote"] in chunk["text"]]
            if not matches:
                raise ValueError("Gold span missing in chunks: " + case["case_id"])
            ids.update(matches)
        if not ids and case.get("out_of_scope") is not True:
            raise ValueError("Empty gold requires explicit out_of_scope")
        result.append(dict(case_id=case["case_id"], query=case["query"], relevant_source_ids=sorted(ids),
                           out_of_scope=case.get("out_of_scope", False), annotated_spans=case["spans"]))
    if not result:
        raise ValueError("Partition has no cases")
    body = dict(suite_id=annotations["suite_id"] + "-" + partition, partition=partition,
                annotation_status=annotations["annotation_status"], split_note=annotations["split_note"],
                annotations_sha256=hashlib.sha256(spans_path.read_bytes()).hexdigest(),
                corpus_version="source-sha256:" + corpus["corpus_sha256"], k=annotations["k"],
                targets=annotations["targets"], retrieval=result, briefs=[])
    if "retrieval_config" in annotations:
        body["retrieval_config"] = annotations["retrieval_config"]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes((json.dumps(body, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return body


def main():
    parser = argparse.ArgumentParser(description="Map annotated source spans to exact corpus chunk IDs")
    parser.add_argument("--spans", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--partition", choices=("dev", "eval"), required=True)
    args = parser.parse_args()
    body = prepare(args.spans, args.corpus, args.output, args.partition)
    print(json.dumps(dict(suite_id=body["suite_id"], cases=len(body["retrieval"]),
                          corpus_version=body["corpus_version"])))


if __name__ == "__main__":
    main()
