"""Đơn vị chấm xác định, không chứa verdict AI; chưa khóa mẫu số semantic."""
import csv
import hashlib
import json
import re
from llm.relevance_feedback import strict_json

VERSION = "brief-unit-candidates-v1"
YES_NO = ("yes", "no", "unresolved", "not_checkable")
SUPPORT = ("supported", "contradicted", "unresolved", "not_checkable")
GRADES = {
    "claims": {"is_factual": YES_NO, "supported": SUPPORT},
    "fields": {"required": YES_NO, "core": YES_NO, "applicable": YES_NO,
               "correct": ("correct", "incorrect", "unresolved", "not_checkable")},
    "citations": {"exists": YES_NO, "supports": SUPPORT},
    "steps": {"supported": SUPPORT, "applicable": YES_NO},
}
IDENTITY = ("case_id", "unit_id", "unit_basis", "field_path", "brief_quote",
            "char_start", "char_end", "source_id", "provenance_incomplete")
NOTES = ("reviewer_name", "reference_evidence", "reason", "proposed_missing_unit")


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def spans(value):
    # Sentence candidates, not an assertion that each is one factual claim.
    start = 0
    for match in re.finditer(r"(?<=[.!?])\s+(?=[A-ZÀ-Ỹ])|\n+", value):
        left, right = start, match.start()
        while left < right and value[left].isspace():
            left += 1
        while right > left and value[right - 1].isspace():
            right -= 1
        if left < right:
            yield left, right
        start = match.end()
    left, right = start, len(value)
    while left < right and value[left].isspace():
        left += 1
    while right > left and value[right - 1].isspace():
        right -= 1
    if left < right:
        yield left, right


def build_units(material, roster, packet_hashes):
    if (len({r["case_id"] for r in material}) != len(material)
            or len({r["case_id"] for r in roster}) != len(roster)
            or len(material) != len(roster)
            or {r["case_id"] for r in material} != {r["case_id"] for r in roster}):
        raise ValueError("Unitization must retain full unique case roster")
    flags = {r["case_id"]: r["provenance_incomplete"] for r in roster}
    units = {name: [] for name in GRADES}
    def add(kind, cid, path, quote, start=None, end=None, source_id="", basis="text_span"):
        row = dict(case_id=cid, unit_basis=basis, field_path=path, brief_quote=quote,
                   char_start=start, char_end=end, source_id=source_id,
                   provenance_incomplete=flags[cid])
        row["unit_id"] = hashlib.sha256(encode(dict(version=VERSION, worksheet=kind, **row))).hexdigest()
        units[kind].append(row)
    for case in sorted(material, key=lambda r: r["case_id"]):
        result = case.get("result")
        if case["state"] != "completed" or not result or result["status"] != "success":
            continue
        cid = case["case_id"]
        texts = [("summary", result["summary"]), ("uncertainty", result.get("uncertainty") or "")]
        texts += [(f"checklist[{i}]", item) for i, item in enumerate(result.get("checklist", []))]
        for path, value in texts:
            for start, end in spans(value):
                add("claims", cid, path, value[start:end], start, end)
            for match in re.finditer(r"\[([^\[\]\n]+)\]", value):
                add("citations", cid, path, value[match.start():match.end()],
                    match.start(), match.end(), match[1], basis="citation_occurrence")
        # Observed JSON fields are candidates. Required/core/applicable remain ungraded.
        for field, value in sorted(result.items()):
            add("fields", cid, field, json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False),
                basis="observed_json_field")
        for i, item in enumerate(result.get("checklist", [])):
            add("steps", cid, f"checklist[{i}]", item, 0, len(item), basis="checklist_item")
    return dict(format_version=1, algorithm_version=VERSION,
                source="deterministic_rules_no_AI_verdicts", protocol_status="proposed_pending_A_review",
                original_packet_hashes=packet_hashes, roster=roster, units=units,
                semantic_denominators=None, approval=False,
                limitations=["Sentence candidates may contain multiple claims or nonfactual prose.",
                             "Observed fields are not a locked list of required/core/applicable fields.",
                             "Citation units are textual occurrences; source-reference lists remain field candidates.",
                             "A reviews units before grading; missing-unit proposals require adjudication.",
                             "Failure/not_run stay in case roster without fabricated textual units."])


def columns(kind):
    return (*IDENTITY, "reviewer_slot", *NOTES, *GRADES[kind])


def worksheet_rows(packet, kind, slot):
    return [dict(unit, reviewer_slot=slot, **{k: "" for k in (*NOTES, *GRADES[kind])})
            for unit in packet["units"][kind]]


def audit_worksheets(folder, packet, slot):
    """Validate same immutable units/enums. Incomplete rows remain draft, not scores."""
    if slot not in ("R1", "R2") or packet.get("algorithm_version") != VERSION:
        raise ValueError("Unsupported unit version/slot")
    totals = {}
    names = set()
    for kind in GRADES:
        path = folder / f"{kind}.csv"
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != list(columns(kind)):
                raise ValueError("Worksheet columns mismatch")
            rows = list(reader)
        expected = {r["unit_id"]: r for r in worksheet_rows(packet, kind, slot)}
        seen, complete, draft, missing_proposals = set(), 0, 0, 0
        for row in rows:
            uid = row.get("unit_id")
            if uid not in expected or uid in seen or None in row or any(v is None for v in row.values()):
                raise ValueError("Missing/duplicate/unknown worksheet unit")
            seen.add(uid)
            for key in (*IDENTITY, "reviewer_slot"):
                value = expected[uid][key]
                rendered = "" if value is None else str(value)
                if row[key] != rendered:
                    raise ValueError("Immutable worksheet unit changed")
            for field, values in GRADES[kind].items():
                if row[field] and row[field] not in values:
                    raise ValueError("Unknown worksheet verdict")
            filled = any(row[key] for key in (*NOTES, *GRADES[kind]))
            if filled:
                if not row["reviewer_name"].strip():
                    raise ValueError("Edited worksheet needs declared reviewer")
                names.add(row["reviewer_name"].strip())
                is_complete = all(row[key] for key in GRADES[kind]) and bool(row["reason"].strip())
                complete += bool(is_complete)
                draft += not is_complete
            missing_proposals += bool(row["proposed_missing_unit"].strip())
        if seen != set(expected):
            raise ValueError("Worksheet must retain full unit roster")
        totals[kind] = dict(total_units=len(expected), completed_rows=complete, draft_rows=draft,
                            missing_unit_proposals=missing_proposals)
    if len(names) > 1:
        raise ValueError("One slot must declare one reviewer")
    receipt = strict_json((folder / "receipt.json").read_bytes())
    if not isinstance(receipt, dict):
        raise ValueError("Invalid reviewer receipt")
    name = receipt.get("reviewer_name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise ValueError("Invalid declared reviewer")
    if receipt.get("saw_ai_draft") is not None and type(receipt["saw_ai_draft"]) is not bool:
        raise ValueError("Exposure declaration must be boolean or blank")
    if names and (name not in names or
                  type(receipt.get("saw_ai_draft")) is not bool):
        raise ValueError("Filled worksheets require matching receipt/exposure")
    return dict(worksheet_counts=totals, semantic_metrics=None, approval=False)
