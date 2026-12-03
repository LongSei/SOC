"""Nhận phiếu relevance development, kiểm provenance và giữ mẫu số; không gọi LLM."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

LABELS = ("irrelevant", "general_triage", "event_specific", "insufficient_context")
FIELDS = {"case_id", "source_id", "reviewer", "relevance", "rationale",
          "supporting_feature_keys", "missing_context", "source_quote"}


def text(value):
    return isinstance(value, str) and bool(value.strip())


def strict_json(raw):
    def pairs_hook(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result
    def invalid_constant(value):
        raise ValueError("Nonfinite JSON number")
    return json.loads(raw, object_pairs_hook=pairs_hook, parse_constant=invalid_constant)


def read_packet(path):
    raw = Path(path).read_bytes()
    packet = strict_json(raw)
    if (not isinstance(packet, dict) or type(packet.get("format_version")) is not int
            or packet["format_version"] != 1 or packet.get("partition") != "dev"
            or packet.get("approval") is not False
            or not text(packet.get("corpus_version")) or not text(packet.get("index_version"))
            or type(packet.get("k")) is not int or not 1 <= packet["k"] <= 10):
        raise ValueError("Invalid development packet pins")
    cases, pairs = {}, {}
    if not isinstance(packet.get("cases"), list) or not packet["cases"]:
        raise ValueError("Packet roster missing")
    for case in packet["cases"]:
        if (not isinstance(case, dict) or not text(case.get("case_id"))
                or case["case_id"] in cases or not isinstance(case.get("features"), dict)
                or not isinstance(case.get("sources"), list)
                or not isinstance(case.get("proposed_gold"), list)
                or type(case.get("no_answer")) is not bool):
            raise ValueError("Invalid or duplicate packet case")
        cid = case["case_id"]
        cases[cid] = case
        rankings = case.get("rankings")
        if not isinstance(rankings, dict) or set(rankings) != {"runtime", "generic", "focused"}:
            raise ValueError("Packet ranking systems mismatch")
        gold = case["proposed_gold"]
        for ids in [gold, *rankings.values()]:
            if (not isinstance(ids, list) or any(not text(s) for s in ids)
                    or len(set(ids)) != len(ids)):
                raise ValueError("Packet ranking/gold invalid")
        if any(len(ids) > packet["k"] for ids in rankings.values()) or bool(gold) == case["no_answer"]:
            raise ValueError("Packet k/gold/no-answer mismatch")
        expected = set(gold).union(*(set(ids) for ids in rankings.values()))
        source_ids = set()
        for source in case["sources"]:
            if (not isinstance(source, dict) or not text(source.get("source_id"))
                    or not text(source.get("text")) or source["source_id"] in source_ids):
                raise ValueError("Invalid packet source")
            sid = source["source_id"]
            source_ids.add(sid)
            pairs[(cid, sid)] = (case, source)
        if source_ids != expected:
            raise ValueError("Packet source union mismatch")
    # Biểu mẫu gốc phải giữ đúng roster, chưa có điểm hoặc nội dung đã điền.
    validate_forms(packet.get("reviews"), pairs, require_blank=True)
    return packet, cases, pairs, hashlib.sha256(raw).hexdigest()


def validate_forms(forms, pairs, *, require_blank=False):
    if not isinstance(forms, list):
        raise ValueError("Reviews must be a full list")
    seen, filled = set(), {}
    for row in forms:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError("Review fields mismatch")
        cid, sid = row["case_id"], row["source_id"]
        if not isinstance(cid, str) or not isinstance(sid, str):
            raise ValueError("Review identity invalid")
        key = (cid, sid)
        if key not in pairs or key in seen:
            raise ValueError("Duplicate or unknown review pair")
        seen.add(key)
        blank = (all(row[name] is None for name in ("reviewer", "relevance", "rationale", "source_quote"))
                 and row["supporting_feature_keys"] == [] and row["missing_context"] == [])
        if blank:
            continue
        if require_blank:
            raise ValueError("Original packet must retain blank forms")
        if (row["relevance"] not in LABELS or not all(text(row[n]) for n in
                ("reviewer", "rationale", "source_quote"))):
            raise ValueError("Review incomplete or label invalid")
        case, source = pairs[key]
        if row["source_quote"] not in source["text"]:
            raise ValueError("Quote not found in original source")
        for field in ("supporting_feature_keys", "missing_context"):
            values = row[field]
            if (not isinstance(values, list) or any(not text(v) for v in values)
                    or len(set(values)) != len(values)):
                raise ValueError("Invalid review evidence list")
        if not set(row["supporting_feature_keys"]) <= set(case["features"]):
            raise ValueError("Review cites absent feature")
        if row["relevance"] == "event_specific" and not row["supporting_feature_keys"]:
            raise ValueError("Event-specific review needs observed feature keys")
        if row["relevance"] == "insufficient_context" and not row["missing_context"]:
            raise ValueError("Insufficient context needs explicit missing context")
        filled[key] = row
    if seen != set(pairs):
        raise ValueError("Reviews must retain full pair denominator")
    return filled


def template(packet_path):
    packet, _, _, digest = read_packet(packet_path)
    return dict(format_version=1, packet_sha256=digest, reviews=packet["reviews"])


def summarize(packet_path, submission_path):
    packet, cases, pairs, digest = read_packet(packet_path)
    raw = Path(submission_path).read_bytes()
    submission = strict_json(raw)
    if (not isinstance(submission, dict) or set(submission) != {"format_version", "packet_sha256", "reviews"}
            or type(submission["format_version"]) is not int or submission["format_version"] != 1
            or submission["packet_sha256"] != digest):
        raise ValueError("Submission must match original packet SHA256/version")
    filled = validate_forms(submission["reviews"], pairs)
    def counts(keys):
        keys = list(keys)
        labels = Counter(filled[key]["relevance"] for key in keys if key in filled)
        return dict(total_pairs=len(keys), submitted_pairs=sum(labels.values()),
            missing_pairs=sum(key not in filled for key in keys),
            labels={label: labels[label] for label in LABELS},
            unresolved_pairs=sum(key not in filled for key in keys) + labels["insufficient_context"])
    by_case = {cid: counts(key for key in pairs if key[0] == cid) for cid in cases}
    by_system = {name: counts((cid, sid) for cid, case in cases.items() for sid in case["rankings"][name])
                 for name in ("runtime", "generic", "focused")}
    return dict(format_version=1, status="feedback_validated_not_acceptance", partition="dev",
        packet_sha256=digest, submission_sha256=hashlib.sha256(raw).hexdigest(),
        corpus_version=packet["corpus_version"], index_version=packet["index_version"], k=packet["k"],
        provider_calls=0, approval=False, acceptance="not_assessed",
        reviewer_identity_verified=False, declared_reviewers=sorted({r["reviewer"].strip() for r in filled.values()}),
        totals=counts(pairs), case_count=len(cases),
        cases_without_source_pairs=[cid for cid, c in by_case.items() if c["total_pairs"] == 0],
        by_case=by_case, by_system=by_system,
        limitations=["Only validates submitted fields, quote containment and packet provenance, not semantic truth or reviewer identity",
                    "Known-source, unblinded, proposed development gold; no automatic gold change or runtime promotion",
                    "Missing and insufficient-context rows remain unresolved; source-empty cases have no scope judgment",
                    "Event projections are correlated, not independent; packet hash integrity does not authenticate origin",
                    "General triage is separate from event-specific relevance; no final benchmark or independent-review claim"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("template", "summarize"))
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--submission", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.output.exists():
            raise ValueError("Output already exists; use a new file")
        if args.action == "summarize" and args.submission is None:
            raise ValueError("Submission required")
        result = template(args.packet) if args.action == "template" else summarize(args.packet, args.submission)
        # Validate hết trước mở file; exclusive create không ghi đè khi có race.
        with args.output.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    except (ValueError, OSError, KeyError, TypeError):
        print(json.dumps(dict(status="fail", reason="invalid_input_or_output"), ensure_ascii=True))
        return 1
    print(json.dumps(dict(status="pass", action=args.action, approval=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
