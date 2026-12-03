"""Phiếu relevance ẩn hệ/gold cho development; không gọi provider hoặc tự chấm."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import secrets

from llm.relevance_feedback import FIELDS, read_packet, strict_json, text, validate_forms

SLOTS = ("R1", "R2")
ASSESSMENT = FIELDS - {"case_id", "source_id"}
ROOT = Path(__file__).resolve().parents[1]


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write_new(path, data):
    with path.open("xb") as handle:
        handle.write(data)


def public_unit(uid, case, source):
    # Allowlist: không copy queries, rank, gold, rationale hoặc routing IDs.
    return dict(unit_id=uid, features=case["features"], source_text=source["text"],
                source_metadata={k: source.get("metadata", {}).get(k)
                                 for k in ("document_id", "page", "section", "source_sha256")})


def prepare(packet_path, output, *, root=ROOT):
    packet, cases, pairs, digest = read_packet(packet_path)
    for case in cases.values():
        if not all(text(case.get(k)) for k in ("run_id", "event_id")):
            raise ValueError("Event identity required for correlated projections")
    output = Path(output).resolve()
    artifacts = (Path(root).resolve() / "artifacts").resolve()
    if (output == artifacts or not output.is_relative_to(artifacts)
            or output.is_relative_to(Path(packet_path).resolve().parent)):
        raise ValueError("Use a new workspace under artifacts, outside original packet")
    # OS randomness; IDs and shuffled orders cannot be reconstructed from a public seed.
    keys = list(pairs)
    secrets.SystemRandom().shuffle(keys)
    mapping = {secrets.token_hex(16): list(key) for key in keys}
    workspace_id = secrets.token_hex(16)
    materials, templates, material_pins = {}, {}, {}
    for slot in SLOTS:
        units = [public_unit(uid, *pairs[tuple(key)]) for uid, key in mapping.items()]
        secrets.SystemRandom().shuffle(units)
        # Source-empty cases stay visible; no proposed no-answer label is exposed.
        empty = [dict(context_id=secrets.token_hex(16), features=c["features"])
                 for cid, c in cases.items() if not c["sources"]]
        material = dict(format_version=1, workspace_id=workspace_id, reviewer_slot=slot,
                        partition="dev", units=units, contexts_without_sources=empty)
        materials[slot] = encoded(material)
        material_pins[slot] = sha(materials[slot])
        templates[slot] = encoded(dict(
            format_version=1, workspace_id=workspace_id, reviewer_slot=slot,
            material_sha256=material_pins[slot],
            receipt=dict(reviewer_name=None, saw_ai_draft=None, saw_unblinded_packet=None),
            reviews=[dict(unit_id=u["unit_id"], **{k: None if k not in
                      ("supporting_feature_keys", "missing_context") else [] for k in sorted(ASSESSMENT)})
                     for u in units]))
    private = dict(format_version=1, workspace_id=workspace_id, packet_sha256=digest,
                   unit_map=mapping, material_sha256=material_pins,
                   corpus_version=packet["corpus_version"], index_version=packet["index_version"],
                   protocol_status="proposed_pending_A_review", provider_calls=0, approval=False)
    # All inputs validated and serialized before any output is created.
    output.mkdir(parents=True, exist_ok=False)
    for slot in SLOTS:
        folder = output / slot
        folder.mkdir()
        write_new(folder / "material.json", materials[slot])
        write_new(folder / "submission.json", templates[slot])
    folder = output / "organizer"
    folder.mkdir()
    write_new(folder / "mapping.json", encoded(private))
    return dict(workspace_id=workspace_id, case_count=len(cases), pair_count=len(pairs),
                contexts_without_sources=sum(not c["sources"] for c in cases.values()),
                provider_calls=0, approval=False)


def inspect_workspace(packet_path, workspace):
    packet, cases, pairs, digest = read_packet(packet_path)
    workspace = Path(workspace)
    private = strict_json((workspace / "organizer/mapping.json").read_bytes())
    if (not isinstance(private, dict) or type(private.get("format_version")) is not int
            or private["format_version"] != 1 or private.get("packet_sha256") != digest
            or not text(private.get("workspace_id"))):
        raise ValueError("Workspace packet/version mismatch")
    mapping = private.get("unit_map")
    if not isinstance(mapping, dict) or any(not text(uid) for uid in mapping):
        raise ValueError("Invalid unit map")
    keys = []
    for key in mapping.values():
        if not isinstance(key, list) or len(key) != 2 or not all(text(k) for k in key):
            raise ValueError("Invalid mapped identity")
        keys.append(tuple(key))
    if len(set(keys)) != len(keys) or set(keys) != set(pairs):
        raise ValueError("Unit map must retain exact pair roster")
    for slot in SLOTS:
        raw = (workspace / slot / "material.json").read_bytes()
        if sha(raw) != private.get("material_sha256", {}).get(slot):
            raise ValueError("Reviewer material hash mismatch")
        material = strict_json(raw)
        if (set(material) != {"format_version", "workspace_id", "reviewer_slot", "partition",
                              "units", "contexts_without_sources"}
                or type(material["format_version"]) is not int or material["format_version"] != 1
                or material["workspace_id"] != private["workspace_id"]
                or material["reviewer_slot"] != slot or material["partition"] != "dev"):
            raise ValueError("Reviewer material identity mismatch")
        expected = {uid: public_unit(uid, *pairs[tuple(key)]) for uid, key in mapping.items()}
        units = material["units"]
        if (not isinstance(units, list) or len(units) != len(expected)
                or any(not isinstance(u, dict) or u.get("unit_id") not in expected
                       or u != expected[u["unit_id"]] for u in units)
                or len({u["unit_id"] for u in units}) != len(expected)):
            raise ValueError("Material differs from original observations/sources")
        empty = material["contexts_without_sources"]
        if (not isinstance(empty, list) or any(not isinstance(c, dict) or
                set(c) != {"context_id", "features"} or not text(c["context_id"]) for c in empty)
                or len({c["context_id"] for c in empty}) != len(empty)
                or sorted(encoded(c["features"]) for c in empty) !=
                   sorted(encoded(c["features"]) for c in cases.values() if not c["sources"])):
            raise ValueError("Empty-source context roster mismatch")
    return packet, cases, pairs, private


def load_submission(path, slot, private, pairs):
    raw = Path(path).read_bytes()
    value = strict_json(raw)
    if (not isinstance(value, dict) or set(value) != {"format_version", "workspace_id", "reviewer_slot",
                    "material_sha256", "receipt", "reviews"}
            or type(value["format_version"]) is not int or value["format_version"] != 1
            or value["workspace_id"] != private["workspace_id"] or value["reviewer_slot"] != slot
            or value["material_sha256"] != private["material_sha256"][slot]):
        raise ValueError("Submission workspace/slot/material mismatch")
    receipt = value["receipt"]
    if (not isinstance(receipt, dict) or set(receipt) !=
            {"reviewer_name", "saw_ai_draft", "saw_unblinded_packet"}):
        raise ValueError("Invalid reviewer receipt")
    restored = []
    if not isinstance(value["reviews"], list):
        raise ValueError("Full review list required")
    for row in value["reviews"]:
        if (not isinstance(row, dict) or set(row) != ASSESSMENT | {"unit_id"}
                or not isinstance(row["unit_id"], str) or row["unit_id"] not in private["unit_map"]):
            raise ValueError("Unknown or invalid blind unit")
        cid, sid = private["unit_map"][row["unit_id"]]
        restored.append(dict(case_id=cid, source_id=sid, **{k: row[k] for k in ASSESSMENT}))
    filled = validate_forms(restored, pairs)
    if filled and (not text(receipt["reviewer_name"])
            or any(type(receipt[k]) is not bool for k in ("saw_ai_draft", "saw_unblinded_packet"))
            or any(r["reviewer"].strip() != receipt["reviewer_name"].strip() for r in filled.values())):
        raise ValueError("Filled rows require matching declared reviewer and exposure receipt")
    if not filled and (receipt["reviewer_name"] is not None and not text(receipt["reviewer_name"])
            or any(receipt[k] is not None and type(receipt[k]) is not bool
                   for k in ("saw_ai_draft", "saw_unblinded_packet"))):
        raise ValueError("Invalid blank submission receipt")
    return filled, receipt, sha(raw)


def compare(packet_path, workspace, r1, r2):
    packet, cases, pairs, private = inspect_workspace(packet_path, workspace)
    left, receipt1, hash1 = load_submission(r1, "R1", private, pairs)
    right, receipt2, hash2 = load_submission(r2, "R2", private, pairs)
    if (left and right and receipt1["reviewer_name"].strip().casefold()
            == receipt2["reviewer_name"].strip().casefold()):
        raise ValueError("Two slots cannot declare the same reviewer")
    by_event = defaultdict(list)
    for case in cases.values():
        by_event[(case["run_id"], case["event_id"])]
    for cid, sid in pairs:
        c = cases[cid]
        by_event[(c["run_id"], c["event_id"])].append((cid, sid))
    def counts(keys):
        keys = list(keys)
        both = [key for key in keys if key in left and key in right]
        resolved = [key for key in both if all(rows[key]["relevance"] != "insufficient_context"
                                             for rows in (left, right))]
        equal = sum(left[k]["relevance"] == right[k]["relevance"] for k in both)
        return dict(total_pairs=len(keys), r1_submitted=sum(k in left for k in keys),
                    r2_submitted=sum(k in right for k in keys), paired_submitted=len(both),
                    paired_resolved=len(resolved), label_agreements=equal,
                    label_agreement_rate=equal / len(both) if both else None,
                    missing_either=sum(k not in left or k not in right for k in keys),
                    insufficient_either=sum(any(k in rows and rows[k]["relevance"] == "insufficient_context"
                                               for rows in (left, right)) for k in keys))
    disagreements = [dict(case_id=k[0], source_id=k[1], r1=left[k]["relevance"], r2=right[k]["relevance"],
                          adjudicator=None, adjudicated_relevance=None, reason=None)
                     for k in pairs if k in left and k in right
                     and left[k]["relevance"] != right[k]["relevance"]]
    return dict(format_version=1, status="paired_feedback_not_acceptance",
        packet_sha256=private["packet_sha256"], workspace_id=private["workspace_id"],
        submission_sha256=dict(R1=hash1, R2=hash2), receipts=dict(R1=receipt1, R2=receipt2),
        protocol_status="proposed_pending_A_review", provider_calls=0, approval=False,
        reviewer_identity_verified=False, independence_verified=False,
        case_count=len(cases), totals=counts(pairs), by_case={cid: counts(k for k in pairs if k[0] == cid) for cid in cases},
        by_event=[dict(run_id=k[0], event_id=k[1], **counts(v)) for k, v in by_event.items()],
        unique_events=len({(c["run_id"], c["event_id"]) for c in cases.values()}),
        cases_without_source_pairs=[cid for cid, c in cases.items() if not c["sources"]],
        disagreements=disagreements, retrieval_quality_metrics=None,
        limitations=["Ẩn metadata hệ/gold không bảo đảm mù nếu đã xem hồ sơ cũ hoặc nhận ra nguồn.",
                     "Agreement tính trên nhãn đã nộp; insufficient_context vẫn unresolved.",
                     "By-event gộp số cặp để mô tả, không phải các quan sát độc lập hoặc macro quality.",
                     "Chưa nhận adjudication; không tự chọn gold, winner hoặc kết luận no-answer.",
                     "Chỉ kiểm cấu trúc/hash/quote/features; không xác minh ngữ nghĩa hay danh tính."])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "compare"))
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--r1", type=Path)
    parser.add_argument("--r2", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "prepare":
            if any(x is not None for x in (args.r1, args.r2, args.output)):
                raise ValueError("Prepare takes only packet/workspace")
            result = prepare(args.packet, args.workspace)
        else:
            if any(x is None for x in (args.r1, args.r2, args.output)):
                raise ValueError("Compare needs two submissions and a new output")
            if args.output.exists():
                raise ValueError("No overwrite")
            result = compare(args.packet, args.workspace, args.r1, args.r2)
            write_new(args.output, encoded(result))
    except (ValueError, OSError, KeyError, TypeError):
        print(json.dumps(dict(status="fail", reason="invalid_input_or_output")))
        return 1
    print(json.dumps(dict(status="pass", approval=False, provider_calls=0)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
