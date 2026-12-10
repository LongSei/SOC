"""Kiểm guard trên packet đã lưu, không tạo model/provider hoặc sửa packet."""
import argparse
import hashlib
import json
from pathlib import Path
from llm.worker import BriefWorker, summary_context
from llm.input_validation import validate_job
from llm.retrieval import RetrievedPassage

DISCLAIMER = "Corpus nguồn đã pin phiên bản; chưa thay playbook chung hoặc review ngữ nghĩa. "


def replay(packet_path):
    raw = Path(packet_path).read_bytes()
    records = json.loads(raw)
    results = []
    for record in records:
        old = record.get("result")
        row = dict(case_id=record["case_id"], original_state=record["state"],
                   original_status=(old or {}).get("status"))
        if not old or old.get("status") != "success":
            row.update(replay_status="not_replayed", reason="no_successful_candidate")
        else:
            job = validate_job(record["input"])
            # Brief đã lưu trước khi đổi câu core Medium vẫn dùng câu cũ (legacy).
            prefix = next((p for p in (summary_context(job) + " ", summary_context(job, legacy=True) + " ")
                           if old["summary"].startswith(p)), "")
            if not prefix or not old["uncertainty"].startswith(DISCLAIMER):
                raise ValueError("Không xác minh được core prefix; không tự cắt candidate")
            candidate = {key: old[key] for key in ("summary", "uncertainty", "checklist", "source_references")}
            candidate["summary"] = candidate["summary"][len(prefix):]
            candidate["uncertainty"] = candidate["uncertainty"][len(DISCLAIMER):]
            class SavedGenerator:
                model_version = "saved-candidate-offline"
                def generate(self, payload):
                    return json.dumps(candidate, ensure_ascii=False)
            class SavedRetriever:
                corpus_version = old["corpus_version"]
                index_version = old["index_version"]
                disclaimer = DISCLAIMER
                def for_job(self, job):
                    return [RetrievedPassage(s["source_id"], s["text"], 1.0,
                            dict(document_id=s["document_id"]), tuple(s["guidance"]))
                            for s in record["source_chunks"]]
            result = BriefWorker(SavedRetriever(), SavedGenerator()).process(job)
            row.update(replay_status=result.status, error_code=result.error_code,
                       candidate_sha256=hashlib.sha256(json.dumps(candidate, ensure_ascii=False,
                           sort_keys=True).encode()).hexdigest())
        results.append(row)
    return dict(mode="saved-candidate-offline", provider_calls=0,
                packet_sha256=hashlib.sha256(raw).hexdigest(), cases=results,
                semantic_pass_rate=None, live_run_status="INCOMPLETE",
                limitation="Nguồn chỉ gồm citation đã xuất trong packet; không chạy lại retrieval hoặc generation.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = replay(args.packet)
    with args.output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    main()
