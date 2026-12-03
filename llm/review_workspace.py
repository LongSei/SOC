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
from llm.run_ledger import context_provenance, provenance_summary
from llm.brief_units import build_units, columns, worksheet_rows, encode, audit_worksheets
from llm.relevance_feedback import strict_json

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
        flags = context_provenance(record)
        for key, value in flags.items():
            if key in row and (type(row[key]) is not type(value) or row[key] != value):
                raise ValueError("Packet provenance conflicts with saved ledger")
        roster.append({**flags, "case_id": case_id, "state": row["state"], "output_present": result is not None,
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
            "provenance": provenance_summary([dict(records[r["case_id"]], **context_provenance(records[r["case_id"]])) for r in roster]),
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
    material_path = local_path(root, PINNED_PATHS["material"])
    material_raw = material_path.read_bytes()
    if hashlib.sha256(material_raw).hexdigest() != report["original_packet_hashes"][PINNED_PATHS["material"]]:
        raise ValueError("Material changed after audit")
    unit_packet = build_units(json.loads(material_raw), report["roster"], report["original_packet_hashes"])
    unit_raw = encode(unit_packet)
    report.update(unit_list_sha256=hashlib.sha256(unit_raw).hexdigest(),
                  unit_counts={k: len(v) for k, v in unit_packet["units"].items()},
                  algorithm_version=unit_packet["algorithm_version"])
    output.mkdir(parents=True, exist_ok=False)
    (output / "unit-list.json").write_bytes(unit_raw)
    for slot in ("R1", "R2"):
        folder = output / slot
        folder.mkdir()
        _write_csv(folder / "rubric.csv", FORM_FIELDS, [row for row in form if row["reviewer_slot"] == slot])
        for name in unit_packet["units"]:
            _write_csv(folder / f"{name}.csv", columns(name), worksheet_rows(unit_packet, name, slot))
        (folder / "case-roster.json").write_bytes(encode(report["roster"]))
        (folder / "receipt.json").write_text(json.dumps({
            "reviewer_slot": slot, "reviewer_name": None, "received_at": None,
            "source_commit": None, "independence_confirmed_by_reviewer": None, "verdict": None,
            "saw_ai_draft": None, "unit_list_sha256": report["unit_list_sha256"],
            "original_packet_hashes": report["original_packet_hashes"],
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    text = """# Workspace development — protocol pending A review

R1/R2 dùng cùng unit-list.json đã pin hash, không thêm/xóa hoặc sửa unit IDs/quotes.
Đơn vị câu là candidates, không tự là factual claims. Required/core/applicable chưa khóa.
Đọc llm/evaluation/REVIEW_WORKFLOW.md trước chấm. Không mở AI_DRAFT trước khi cả
hai người nộp. Đã xem thì khai thật saw_ai_draft trong receipt.

Mỗi người giữ đủ rows; proposed_missing_unit là đề xuất, không tự đổi mẫu số.
Case-roster giữ cả failure/not_run và provenance_incomplete. Không có output thì
không bịa textual units. flow-1 thiếu saved context không được tự tái query.
Đọc input/output/citation chunks trong packet gốc theo quyền; chunks được cite
không tự là toàn bộ context đã gửi model. Unit list có raw quotes: chỉ giữ local.

Receipt/phiếu vẫn trống; tách thư mục không xác minh độc lập. Người tổ chức giao
riêng và đối soát sau khi nộp, không tự gửi hoặc điền dưới tên người khác.
"""
    (output / "README.md").write_text(text, encoding="utf-8")
    report["generated_files"] = {p.relative_to(output).as_posix(): sha256(p)
                                 for p in sorted(output.rglob("*")) if p.is_file()}
    (output / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def audit_workspace(output_dir, *, root=ROOT, verification_path=DEFAULT_VERIFICATION):
    output = Path(output_dir).resolve()
    root = Path(root).resolve()
    if not output.is_relative_to(root / "artifacts") or output.is_relative_to(local_path(root, RUN)):
        raise ValueError("Audit workspace must be separate from original run under artifacts")
    report, _ = inspect_packet(root, verification_path)
    raw = local_path(root, PINNED_PATHS["material"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != report["original_packet_hashes"][PINNED_PATHS["material"]]:
        raise ValueError("Material changed after audit")
    expected = build_units(json.loads(raw), report["roster"], report["original_packet_hashes"])
    units_raw = (output / "unit-list.json").read_bytes()
    if units_raw != encode(expected):
        raise ValueError("Unit list differs from deterministic original packet")
    digest = hashlib.sha256(units_raw).hexdigest()
    report["worksheet_audits"] = {}
    names = []
    for slot in ("R1", "R2"):
        receipt = strict_json((output / slot / "receipt.json").read_bytes())
        if not isinstance(receipt, dict):
            raise ValueError("Invalid reviewer receipt")
        if receipt.get("unit_list_sha256") != digest or receipt.get("reviewer_slot") != slot:
            raise ValueError("Receipt unit hash/slot mismatch")
        if (output / slot / "case-roster.json").read_bytes() != encode(report["roster"]):
            raise ValueError("Case roster or provenance flag changed")
        report["worksheet_audits"][slot] = audit_worksheets(output / slot, expected, slot)
        if receipt.get("reviewer_name"):
            names.append(receipt["reviewer_name"].strip().casefold())
    if len(names) == 2 and names[0] == names[1]:
        raise ValueError("Two slots cannot declare the same reviewer")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "prepare", "audit-worksheets"))
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.action != "audit" and args.output_dir is None:
        parser.error("prepare cần --output-dir mới dưới artifacts/")
    try:
        report = (prepare_workspace(args.output_dir) if args.action == "prepare" else
                  audit_workspace(args.output_dir) if args.action == "audit-worksheets" else inspect_packet()[0])
    except (ValueError, OSError, KeyError, TypeError):
        print(json.dumps({"status": "blocked_invalid_or_missing_packet", "provider_calls": 0, "acceptance": False}))
        return 1
    print(json.dumps({key: report[key] for key in
                      ("status", "case_count", "review_rows", "provider_calls", "acceptance", "human_review_status")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
