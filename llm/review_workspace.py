"""Chuẩn bị phiếu R1/R2 offline từ packet đã pin; không chấm điểm hoặc gọi provider."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

from app.backend.models.contracts import BriefResultInput
from llm.corpus_build import read_json
from llm.evaluation_rules import CRITERIA
from llm.handoff_bundle import ROOT, local_path
from llm.input_validation import validate_job

RUN = "artifacts/issue33-flash-lite-20261130"
PINNED_PATHS = {
    "protocol": f"{RUN}/combined/protocol.json",
    "cases": f"{RUN}/combined/cases.json",
    "manifest": f"{RUN}/combined-human-review/manifest.json",
    "material": f"{RUN}/combined-human-review/review-material.json",
    "form": f"{RUN}/combined-human-review/human-reviews.csv",
}
DEFAULT_VERIFICATION = "llm/reports/v0.3.0-D-review-packet-20261130/verification.json"
FORM_FIELDS = (
    "case_id", "reviewer_slot", "reviewer_name", "criterion", "score_0_1_2_or_unresolved",
    "critical_error", "brief_quote", "reference_evidence", "reason",
)
WORKSHEETS = {
    "claims": ("claim_id", "brief_quote", "reference_evidence", "supported", "reason"),
    "fields": ("field_name", "core", "applicable", "expected", "observed", "correct", "reason"),
    "citations": ("claim_id", "citation_id", "brief_quote", "source_version", "exists", "supports", "reason"),
    "steps": ("step_id", "brief_quote", "source_id", "precondition", "supported", "applicable", "reason"),
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cases(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Roster trống hoặc sai cấu trúc")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("case_id"), str) or not row["case_id"].strip():
            raise ValueError("Case ID không hợp lệ")
        if row["case_id"] in result:
            raise ValueError("Case ID trùng")
        result[row["case_id"]] = row
    return result


def inspect_packet(root=ROOT, verification_path=DEFAULT_VERIFICATION):
    """Kiểm bytes gốc, roster, input/result và form trống; không đọc .env/PDF."""
    root = Path(root).resolve()
    verification = local_path(root, verification_path)
    receipt = read_json(verification)
    if not isinstance(receipt, dict):
        raise ValueError("Verification sai cấu trúc")
    pins = receipt.get("packet_hashes_verified")
    if not isinstance(pins, dict) or set(pins) != set(PINNED_PATHS.values()):
        raise ValueError("Verification cần pin đúng năm file packet hiện hành")
    paths = {key: local_path(root, name) for key, name in PINNED_PATHS.items()}
    for name, expected in pins.items():
        if not isinstance(expected, str) or len(expected) != 64 or sha256(local_path(root, name)) != expected:
            raise ValueError("File packet thiếu hoặc không khớp raw SHA256")
    protocol, manifest = read_json(paths["protocol"]), read_json(paths["manifest"])
    if (not isinstance(protocol, dict) or not isinstance(protocol.get("suite"), dict)
            or not isinstance(manifest, dict)):
        raise ValueError("Protocol/manifest sai cấu trúc")
    material = _cases(read_json(paths["material"]))
    ledger = read_json(paths["cases"])
    if not isinstance(ledger, list) or any(not isinstance(row, dict) for row in ledger):
        raise ValueError("Ledger sai cấu trúc")
    records = _cases([row for row in ledger if row.get("group") == "briefs"])
    source = _cases(protocol["suite"]["briefs"])
    if set(material) != set(records) or set(material) != set(source):
        raise ValueError("Packet phải giữ toàn bộ roster protocol/ledger")
    if (manifest.get("case_count") != len(material)
            or manifest.get("review_rows") != len(material) * 2 * len(CRITERIA)
            or manifest.get("human_reviewed_cases") != 0
            or manifest.get("evaluation_protocol_sha256") != pins[PINNED_PATHS["protocol"]]
            or manifest.get("evaluation_cases_sha256") != pins[PINNED_PATHS["cases"]]):
        raise ValueError("Manifest không khớp roster hoặc protocol/ledger hashes")
    for key in ("corpus_version", "index_version"):
        if manifest.get(key) != protocol.get(key) or not manifest.get(key):
            raise ValueError("Phiên bản manifest/protocol không khớp")
    roster = []
    for case_id, row in material.items():
        record = records[case_id]
        job = validate_job(row["input"])
        if (job != validate_job(source[case_id]["job"])
                or ("input" in record and job != validate_job(record["input"]))
                or row.get("state") != record.get("state")
                or row.get("result") != record.get("result")
                or row.get("human_review_status") != "not_reviewed"):
            raise ValueError("Input/state/result packet không khớp ledger/protocol")
        result = row.get("result")
        if row.get("state") not in ("completed", "not_run", "error") or (row["state"] == "not_run" and result is not None):
            raise ValueError("State/result không nhất quán")
        if result is not None:
            checked = BriefResultInput.model_validate(result)
            if any(getattr(checked, key) != getattr(job, key)
                   for key in ("job_id", "run_id", "event_id", "alert_id")):
                raise ValueError("Result không thuộc job trong packet")
            for key in ("corpus_version", "index_version", "prompt_version"):
                if getattr(checked, key) != protocol.get(key):
                    raise ValueError("Result không khớp phiên bản run")
            sources = row.get("source_chunks", [])
            if not isinstance(sources, list) or any(not isinstance(s, dict) for s in sources):
                raise ValueError("Source chunks sai cấu trúc")
            ids = [s.get("source_id") for s in sources]
            if (any(not isinstance(source_id, str) or not source_id for source_id in ids)
                    or len(set(ids)) != len(ids) or set(ids) != set(checked.source_references)
                    or any(not isinstance(s.get("text"), str) or not s["text"].strip() for s in sources)):
                raise ValueError("Citation thiếu đoạn nguồn; cần bổ sung evidence, không tự chấm")
        roster.append({"case_id": case_id, "state": row["state"], "output_present": result is not None,
                       "result_status": result.get("status") if result else None})
    reader = csv.DictReader(io.StringIO(paths["form"].read_text(encoding="utf-8-sig")))
    if reader.fieldnames != list(FORM_FIELDS):
        raise ValueError("Form rubric sai columns")
    form = list(reader)
    expected = {(case, slot, criterion) for case in material for slot in ("R1", "R2") for criterion in CRITERIA}
    observed = []
    for row in form:
        observed.append((row.get("case_id"), row.get("reviewer_slot"), row.get("criterion")))
        if any(row.get(field) != "" for field in FORM_FIELDS if field not in ("case_id", "reviewer_slot", "criterion")) or None in row:
            raise ValueError("Form gốc phải còn trống; không chuyển điểm/attribution cũ")
    if len(observed) != len(expected) or set(observed) != expected:
        raise ValueError("Form thiếu/trùng case, reviewer slot hoặc criterion")
    return {"status": "integrity_verified_not_quality_approved", "provider_calls": 0, "acceptance": False,
            "case_count": len(roster), "review_rows": len(form), "roster": roster,
            "original_packet_hashes": pins, "verification_sha256": sha256(verification),
            "human_review_status": "pending", "semantic_pass_rate": None}, form


def _write_csv(path, fields, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def prepare_workspace(output_dir, *, root=ROOT, verification_path=DEFAULT_VERIFICATION):
    root, output = Path(root).resolve(), Path(output_dir).resolve()
    original_run = local_path(root, RUN)
    if (not output.is_relative_to(root / "artifacts") or output == root / "artifacts"
            or output.is_relative_to(original_run) or original_run.is_relative_to(output)):
        raise ValueError("Dùng thư mục mới dưới artifacts/, tách khỏi run/packet gốc")
    if output.exists():
        raise FileExistsError("Workspace đã tồn tại; không ghi đè phiếu chấm")
    report, form = inspect_packet(root, verification_path)
    output.mkdir(parents=True, exist_ok=False)
    for slot in ("R1", "R2"):
        folder = output / slot
        folder.mkdir()
        _write_csv(folder / "rubric.csv", FORM_FIELDS, [row for row in form if row["reviewer_slot"] == slot])
        for name, fields in WORKSHEETS.items():
            columns = ("case_id", "reviewer_slot", "reviewer_name", "state", "output_present", *fields)
            rows = [{key: row[key] for key in ("case_id", "state", "output_present")} | {"reviewer_slot": slot}
                    for row in report["roster"]]
            _write_csv(folder / f"{name}.csv", columns, rows)
        (folder / "receipt.json").write_text(json.dumps({
            "reviewer_slot": slot, "reviewer_name": None, "received_at": None,
            "source_commit": None, "independence_confirmed_by_reviewer": None, "verdict": None,
            "original_packet_hashes": report["original_packet_hashes"],
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    text = """# Workspace chấm development — chưa có human review

Không gọi provider, không sửa packet gốc. Integrity đúng không là chất lượng đạt.
Đọc llm/evaluation/REVIEW_WORKFLOW.md trước khi chấm. Nhóm xác nhận rubric và
phạm vi chấm trước khi điền; template không tự khóa protocol hay target.

R1 và R2 dùng rubric.csv và bốn worksheets riêng. Các worksheets có một dòng
khởi đầu mỗi case; nhân thêm dòng cho từng claim/field/citation/step cần kiểm.
Không coi số dòng template là denominator đánh giá. Không có output thì không
bịa câu trích/điểm; ghi missing/not_run và lý do theo hướng dẫn đã thống nhất.
Tên/ngày/độc lập/điểm đều chưa có. Receipt do chính người nhận điền.

Đọc material/input/output/source từ packet gốc đã pin trong verification.json.
Workspace không sao chép raw features, brief, PDF hoặc key. Cùng máy không bảo đảm
độc lập: người tổ chức phải giao riêng từng form và kiểm quyền truy cập, không
để hai người xem điểm nhau. Không tự gửi file cho người khác.
Giữ phiếu gốc và đối soát mọi bất đồng ở tài liệu riêng sau khi nhận hai phiếu.
Không dùng kết quả development này thay final evaluation hoặc user study.
"""
    (output / "README.md").write_text(text, encoding="utf-8")
    report["generated_files"] = {p.relative_to(output).as_posix(): sha256(p)
                                 for p in sorted(output.rglob("*")) if p.is_file()}
    (output / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "prepare"))
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.action == "prepare" and args.output_dir is None:
        parser.error("prepare cần --output-dir mới dưới artifacts/")
    try:
        report = (prepare_workspace(args.output_dir) if args.action == "prepare" else inspect_packet()[0])
    except (ValueError, OSError, KeyError, TypeError):
        print(json.dumps({"status": "blocked_invalid_or_missing_packet", "provider_calls": 0, "acceptance": False}))
        return 1
    print(json.dumps({key: report[key] for key in
                      ("status", "case_count", "review_rows", "provider_calls", "acceptance", "human_review_status")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
