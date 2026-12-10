"""Chấm L01/L03 tự động trên brief do LLM sinh, theo ``llm/lab/confirmation.v3.json`` (mục generation_eval).

Hai bước, chỉ đọc file:

    python -m llm.lab.generation_eval select --generation-input OUT/generation-input.json \\
        --fixture data/fixtures/unsw-v2-confirm-val --output ids.txt
    python -m llm.lab.generation_eval score --fixture data/fixtures/unsw-v2-confirm-val \\
        --report R0=GEN_R0/report.json --report R9=GEN_R9/report.json --output-dir OUT

``select`` dùng nhãn chỉ để đưa mọi flow Normal bị flag nhầm vào mẫu đánh giá; nhãn không vào prompt. ``score`` không
gọi LLM và không dùng LLM judge: chỉ đọc kết quả kiểm citation/quote/số liệu của ``llm.lab.generation``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping

from llm.lab import generation
from llm.lab.evaluate import load_ground_truth, split_of

DECLARATION = Path(__file__).with_name("confirmation.v3.json")
CRITICAL_REASONS = ("foreign_ip", "timestamp", "invented_number", "confirmed_intrusion", "remediation_executed")
# Giá công bố Gemini 3.1 Flash-Lite (USD / 1 triệu token), chỉ để ước tính chi phí trong report.
PRICE_PER_MTOK = {"input": 0.25, "output": 1.50}
EXAMPLES_PER_REASON = 5


def _route(row: Mapping[str, Any], variant: str) -> str:
    event = dict(row)
    event["_retrieval"] = generation._retrieval_of(row, variant)
    return generation.route_with_reason(generation._prediction_view(event), event["_retrieval"])[0]


def select(generation_input: Path, fixture: Path, *, variants=("R0", "R9"), n: int = 30, split: str = "held_out",
           exclude: set[str] = frozenset()) -> list[str]:
    data = json.loads(Path(generation_input).read_text(encoding="utf-8"))
    rows = data["events"]
    labels = load_ground_truth(Path(fixture))
    pool = [r["event_id"] for r in rows
            if split_of(r["event_id"]) == split and r["event_id"] not in exclude
            and all(_route(r, v) == "llm" for v in variants)]

    def order(e):
        return hashlib.sha256(f"gen|{e}".encode("utf-8")).hexdigest()

    normals = sorted((e for e in pool if labels[e]["label"] == 0), key=order)
    others = sorted((e for e in pool if labels[e]["label"] != 0), key=order)
    return (normals + others)[:n]


def _rate(num, den):
    return round(num / den, 4) if den else None


def variant_metrics(report: Mapping[str, Any], labels: Mapping[str, dict]) -> dict:
    records = report["events"]
    proposed = sum(r["llm"].get("claims_proposed", 0) for r in records)
    kept = sum(r["llm"].get("claims_kept", 0) for r in records)
    drops: dict[str, int] = {}
    for r in records:
        for k, v in r["llm"].get("dropped_by_reason", {}).items():
            drops[k] = drops.get(k, 0) + v
    critical = sum(drops.get(k, 0) for k in CRITICAL_REASONS)
    llm_briefs = sum(1 for r in records if r["brief_source"] == "llm")
    normal_ids = {r["event_id"] for r in records if labels[r["event_id"]]["label"] == 0}
    normal_intrusion = sum(r["llm"].get("dropped_by_reason", {}).get("confirmed_intrusion", 0)
                           for r in records if r["event_id"] in normal_ids)
    usage = [r["llm"].get("usage") or {} for r in records if r["llm"].get("called")]
    prompt_tokens = sum(u.get("prompt_tokens") or 0 for u in usage)
    completion_tokens = sum(u.get("completion_tokens") or 0 for u in usage)
    examples: dict[str, list] = {}
    for r in records:
        for d in r["llm"].get("dropped", []):
            bucket = examples.setdefault(d["reason"], [])
            if len(bucket) < EXAMPLES_PER_REASON:
                bucket.append({"event_id": r["event_id"], **d})
    fallback: dict[str, int] = {}
    for r in records:
        if r.get("fallback_reason"):
            fallback[r["fallback_reason"]] = fallback.get(r["fallback_reason"], 0) + 1
    return {
        "events": len(records), "llm_calls": report.get("calls_made"), "mode": report.get("mode"),
        "claims_proposed": proposed, "claims_kept": kept, "claim_kept_rate": _rate(kept, proposed),
        "dropped_by_reason": dict(sorted(drops.items())),
        "critical_attempts": critical, "critical_attempt_rate": _rate(critical, proposed),
        "llm_briefs": llm_briefs, "llm_brief_rate": _rate(llm_briefs, len(records)),
        "fallback_reasons": dict(sorted(fallback.items())),
        "dropped_examples": dict(sorted(examples.items())),
        "normal_fp_events": len(normal_ids), "normal_fp_intrusion_attempts": normal_intrusion,
        "tokens": {"prompt": prompt_tokens, "completion": completion_tokens,
                   "usage_reported": sum(1 for u in usage if u.get("usage_available"))},
        "estimated_cost_usd": round(prompt_tokens / 1e6 * PRICE_PER_MTOK["input"]
                                    + completion_tokens / 1e6 * PRICE_PER_MTOK["output"], 4),
    }


def verdict(base: Mapping[str, Any], cand: Mapping[str, Any]) -> dict:
    def pts(a, b):
        return None if a is None or b is None else round((a - b) * 100, 2)

    d_kept = pts(cand["claim_kept_rate"], base["claim_kept_rate"])
    d_crit = pts(cand["critical_attempt_rate"], base["critical_attempt_rate"])
    d_llm = pts(cand["llm_brief_rate"], base["llm_brief_rate"])
    checks = {"claim_kept_rate": d_kept is not None and d_kept >= -5.0,
              "critical_attempt_rate": d_crit is not None and d_crit <= 5.0,
              "llm_brief_rate": d_llm is not None and d_llm >= -10.0}
    return {"delta_points": {"claim_kept_rate": d_kept, "critical_attempt_rate": d_crit, "llm_brief_rate": d_llm},
            "checks": checks, "acceptable": all(checks.values())}


def score(reports: Mapping[str, Path], fixture: Path, output_dir: Path) -> dict:
    labels = load_ground_truth(Path(fixture))
    loaded = {v: json.loads(Path(p).read_text(encoding="utf-8")) for v, p in reports.items()}
    ids = {v: [r["event_id"] for r in rep["events"]] for v, rep in loaded.items()}
    if len({tuple(x) for x in ids.values()}) != 1:
        raise ValueError("Các variant phải chạy cùng danh sách event")
    metrics = {v: variant_metrics(rep, labels) for v, rep in loaded.items()}
    out = {"declaration": DECLARATION.name, "events": next(iter(ids.values())), "metrics": metrics,
           "models": {v: sorted({(r["llm"].get("usage") or {}).get("provider_model_version") or "unknown"
                                 for r in rep["events"] if r["llm"].get("called")}) for v, rep in loaded.items()}}
    if "R0" in metrics and "R9" in metrics:
        out["verdict_R9_vs_R0"] = verdict(metrics["R0"], metrics["R9"])
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "generation-eval.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                                     encoding="utf-8")
    (output_dir / "generation-eval.md").write_text(markdown(out), encoding="utf-8")
    return out


def markdown(out: Mapping[str, Any]) -> str:
    m = out["metrics"]
    vs = list(m)
    rows = [("Event", "events"), ("Lần gọi LLM", "llm_calls"), ("Claim đề xuất", "claims_proposed"),
            ("Claim giữ lại", "claims_kept"), ("Tỷ lệ claim giữ lại", "claim_kept_rate"),
            ("Claim nguy hiểm bị chặn", "critical_attempts"), ("Tỷ lệ claim nguy hiểm", "critical_attempt_rate"),
            ("Brief từ LLM", "llm_briefs"), ("Tỷ lệ brief từ LLM", "llm_brief_rate"),
            ("Flow Normal bị flag nhầm", "normal_fp_events"),
            ("Claim khẳng định xâm nhập trên Normal", "normal_fp_intrusion_attempts"),
            ("Chi phí ước tính (USD)", "estimated_cost_usd")]
    lines = ["# Chấm L01/L03 tự động trên brief LLM", "", f"Khai báo trước: `llm/lab/{out['declaration']}`.", "",
             "| Chỉ số | " + " | ".join(vs) + " |", "|---|" + "---|" * len(vs)]
    for label, key in rows:
        lines.append(f"| {label} | " + " | ".join(str(m[v][key]) for v in vs) + " |")
    lines += ["", "Claim bị loại theo lý do:", ""]
    for v in vs:
        lines.append(f"- {v}: {json.dumps(m[v]['dropped_by_reason'], ensure_ascii=False)}; fallback "
                     f"{json.dumps(m[v]['fallback_reasons'], ensure_ascii=False)}")
    if "verdict_R9_vs_R0" in out:
        v = out["verdict_R9_vs_R0"]
        lines += ["", f"Luật khai báo trước, R9 so với R0: {'chấp nhận được' if v['acceptable'] else 'không đạt'} "
                      f"({json.dumps(v['delta_points'], ensure_ascii=False)})."]
    lines += ["", "Kiểm tra bằng luật trong code, không phải chấm rubric của người, không dùng LLM judge.", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------------------
# Chấm lại offline (llm/lab/generation-guard.v2.json): phát lại output đã dựng lại, không network
# ---------------------------------------------------------------------------------------------------------

def reconstruct_output(record: Mapping[str, Any], brief: Mapping[str, Any]) -> dict:
    """Dựng lại output JSON của model từ item giữ lại (briefs.jsonl) và item bị loại (report, llm.dropped)."""
    dropped = record["llm"].get("dropped") or []
    if record["llm"].get("claims_proposed", 0) != record["llm"].get("claims_kept", 0) + sum(
            1 for d in dropped if d["section"] in generation.CLAIM_SECTIONS):
        raise ValueError(f"{record['event_id']}: report thiếu item bị loại, không dựng lại được")
    llm_brief = record["brief_source"] == "llm"
    data: dict[str, Any] = {}
    for section in (*generation.CLAIM_SECTIONS, "limitations"):
        kept = list(brief.get(section) or []) if llm_brief else []
        if section in generation.CLAIM_SECTIONS:
            kept = [{"text": k["text"], "citations": [{"ref": c["ref"], "quote": c["quote"]} for c in k["citations"]]}
                    for k in kept]
        lost = {d["index"]: d for d in dropped if d["section"] == section}
        items, it = [], iter(kept)
        for i in range(len(kept) + len(lost)):
            if i in lost:
                d = lost[i]
                items.append({"text": d["text"], "citations": d.get("citations", [])}
                             if section in generation.CLAIM_SECTIONS else d["text"])
            else:
                items.append(next(it))
        data[section] = items
    summary_drop = [d for d in dropped if d["section"] == "summary"]
    data["summary"] = summary_drop[0]["text"] if summary_drop else (brief.get("summary") if llm_brief else "")
    return data


class ReplayProvider:
    """Trả lần lượt output đã dựng lại theo đúng thứ tự các lần gọi gốc (prompt không chứa event_id);
    lỗi gốc được phát lại nguyên mã."""

    model_version = "replay"

    def __init__(self, outputs: list):
        self.outputs = list(outputs)
        self.calls = 0

    def __call__(self, prompt: dict):
        if self.calls >= len(self.outputs):
            raise ValueError("Phát lại nhiều lần gọi hơn bản gốc")
        out = self.outputs[self.calls]
        self.calls += 1
        if isinstance(out, BaseException):
            raise out
        return json.dumps(out, ensure_ascii=False)


def rescore(report_path: Path, briefs_path: Path, retrieval_report: Path, kb_path: Path, event_ids: list[str],
            variant: str, guards=("v1", "v2", "v3"), reports_dir: Path | None = None) -> dict:
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    briefs = {b["event_id"]: b["brief"] for b in map(json.loads, Path(briefs_path).read_text(encoding="utf-8").splitlines())}
    events = generation.select_events(generation.load_events(Path(retrieval_report), variant), event_ids)
    if [e["event_id"] for e in events] != [r["event_id"] for r in report["events"]]:
        raise ValueError("Danh sách event khác report gốc")
    outputs: list = []
    for r in report["events"]:
        if not r["llm"].get("called"):
            continue
        if r["llm"].get("error"):
            outputs.append(generation.GenerationError(r["llm"]["error"]))
        else:
            outputs.append(reconstruct_output(r, briefs[r["event_id"]]))
    kb = json.loads(Path(kb_path).read_text(encoding="utf-8"))
    if "v4" in guards:
        mismatched = feature_card_mismatches(kb)
        if mismatched:  # generation-guard.v4.json sanity_stop: mốc train của N1 phải trùng thẻ model đã đọc
            raise ValueError(f"Thẻ feature trong KB khác thẻ dựng lại từ train-quantiles: {mismatched[:5]}")
    original = {r["event_id"]: r for r in report["events"]}
    results: dict[str, Any] = {}
    per_event: dict[str, dict] = {}
    for guard in guards:
        provider = ReplayProvider(outputs)
        replayed = generation.run(events, kb, provider=provider, max_calls=len(events), mode="replay", guard=guard)
        if provider.calls != len(outputs):
            raise ValueError("Số lần gọi khi phát lại khác bản gốc")
        if reports_dir is not None:
            Path(reports_dir).mkdir(parents=True, exist_ok=True)
            for rec, orig in zip(replayed["events"], report["events"]):
                rec.pop("brief", None)
                rec.get("prompt", {}).pop("_prompt", None)
                if rec["llm"].get("called"):
                    rec["llm"]["usage"] = orig["llm"].get("usage")
            replayed["calls_made"] = report.get("calls_made")
            (Path(reports_dir) / f"report-{guard}.json").write_text(
                json.dumps(replayed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        miscite = feature_miscite(replayed["events"])
        results[guard] = {"feature_card_claims": miscite["claims"], "feature_miscited": miscite["miscited"],
                          "feature_miscite_rate": _rate(miscite["miscited"], miscite["claims"]),
                          "claims_proposed": replayed["totals"]["claims_proposed"],
                          "claims_kept": replayed["totals"]["claims_kept"],
                          "claim_kept_rate": _rate(replayed["totals"]["claims_kept"], replayed["totals"]["claims_proposed"]),
                          "dropped_by_reason": replayed["totals"]["dropped_by_reason"],
                          "brief_sources": replayed["totals"]["brief_sources"]}
        for r in replayed["events"]:
            per_event.setdefault(r["event_id"], {})[guard] = r["llm"].get("dropped", [])
    orig_kept = sum(r["llm"].get("claims_kept", 0) for r in report["events"])
    orig_drops: dict[str, int] = {}
    for r in report["events"]:
        for k, v in r["llm"].get("dropped_by_reason", {}).items():
            orig_drops[k] = orig_drops.get(k, 0) + v
    original_guard = report.get("guard", "v1")
    sanity = (results[original_guard]["claims_kept"] == orig_kept
              and results[original_guard]["dropped_by_reason"] == dict(sorted(orig_drops.items())))
    items = []
    for eid, by_guard in per_event.items():
        keys = {(d["section"], d["index"]) for g in guards for d in by_guard.get(g, [])}
        for section, index in sorted(keys):
            row = {"event_id": eid, "section": section, "index": index}
            text = None
            for g in guards:
                hit = [x for x in by_guard.get(g, []) if x["section"] == section and x["index"] == index]
                row[f"{g}_reason"] = hit[0]["reason"] if hit else None
                if hit:
                    text = text or hit[0].get("text")
                    if hit[0].get("detail"):
                        row["detail"] = hit[0]["detail"]
            row["text"] = text or ""
            items.append(row)
    return {"declaration": "generation-guard.v4.json" if "v4" in guards else "generation-guard.v3.json",
            "variant": variant, "events": len(events),
            "original_guard": original_guard, "guards": list(guards), "sanity_reproduces_original": sanity, "original": {"claims_kept": orig_kept,
                                                                  "dropped_by_reason": dict(sorted(orig_drops.items()))},
            "results": results, "items": items}


def rescore_markdown(out: Mapping[str, Any]) -> str:
    guards = out["guards"]
    lines = ["# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)", "",
             f"Khai báo: `llm/lab/{out['declaration']}`. Variant {out['variant']}, {out['events']} event; guard gốc "
             f"{out['original_guard']}.", "",
             f"Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **{out['sanity_reproduces_original']}**.", "",
             "| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |",
             "|---|---|---|---|---|---|"]
    for g in guards:
        r = out["results"][g]
        lines.append(f"| {g} | {r['claims_proposed']} | {r['claims_kept']} | {r['claim_kept_rate']} | "
                     f"{r['feature_miscited']}/{r['feature_card_claims']} | "
                     f"{json.dumps(r['dropped_by_reason'], ensure_ascii=False)} |")
    lines += ["", "| Event | Mục | " + " | ".join(f"Lý do {g}" for g in guards) + " | Ghi chú | Nội dung |",
              "|---|---|" + "---|" * len(guards) + "---|---|"]
    for it in out["items"]:
        text = it["text"].replace("|", "/")
        cells = " | ".join(it.get(f"{g}_reason") or "giữ lại" for g in guards)
        lines.append(f"| {it['event_id']} | {it['section']} | {cells} | {it.get('detail') or ''} | {text} |")
    if "changes_v3_to_v4" in out:
        c = out["changes_v3_to_v4"]
        lines += ["", f"Đổi kết quả v3 -> v4: loại thêm {json.dumps(c['dropped_only_by_candidate'], ensure_ascii=False)}; "
                      f"giữ lại thêm (lý do v3) {json.dumps(c['kept_only_by_candidate'], ensure_ascii=False)}; "
                      f"cùng bị loại nhưng đổi lý do {c['both_dropped_reason_changed']}."]
    lines.append("")
    return "\n".join(lines)


def feature_miscite(records) -> dict:
    """Claim giữ lại nhắc feature X nhưng cite thẻ feature khác (cùng điều kiện với C1 của guard v3)."""
    claims = miscited = 0
    for r in records:
        if r.get("brief_source") != "llm":
            continue
        names = (r.get("_feature_names") or ())
        brief = r.get("brief") or {}
        for section in generation.CLAIM_SECTIONS:
            for item in brief.get(section, []) or []:
                ids = [c.get("card_id") for c in item.get("citations", [])]
                if not any(isinstance(i, str) and i.startswith("feature:") for i in ids):
                    continue
                claims += 1
                if generation.feature_card_mismatch(item["text"], ids, names or generation.UNSW_FEATURES):
                    miscited += 1
    return {"claims": claims, "miscited": miscited}


def feature_card_mismatches(kb: Mapping[str, Any]) -> list[str]:
    """Thẻ feature trong KB của lần chạy khác thẻ dựng lại từ train-quantiles.json (nguồn mốc train của guard v4)."""
    rebuilt = generation.train_reference()["card_texts"]
    in_kb = {c["card_id"].split(":", 1)[1]: c.get("text") for c in kb.get("cards", [])
             if isinstance(c, dict) and str(c.get("card_id", "")).startswith("feature:")}
    return sorted(f for f in set(rebuilt) | set(in_kb) if rebuilt.get(f) != in_kb.get(f))


def guard_changes(out: Mapping[str, Any], base: str, cand: str) -> dict:
    """Đếm item đổi kết quả giữa hai guard: loại thêm theo lý do của ``cand``, được giữ lại theo lý do cũ của ``base``."""
    stricter: dict[str, int] = {}
    looser: dict[str, int] = {}
    changed_reason = 0
    for it in out["items"]:
        a, b = it.get(f"{base}_reason"), it.get(f"{cand}_reason")
        if a is None and b is not None:
            stricter[b] = stricter.get(b, 0) + 1
        elif a is not None and b is None:
            looser[a] = looser.get(a, 0) + 1
        elif a is not None and a != b:
            changed_reason += 1
    return {"base": base, "candidate": cand, "dropped_only_by_candidate": dict(sorted(stricter.items())),
            "kept_only_by_candidate": dict(sorted(looser.items())), "both_dropped_reason_changed": changed_reason}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--generation-input", type=Path, required=True)
    s.add_argument("--fixture", type=Path, required=True)
    s.add_argument("--output", type=Path, required=True)
    s.add_argument("-n", type=int, default=30)
    s.add_argument("--split", choices=("dev", "held_out"), default="held_out")
    s.add_argument("--exclude", type=Path, help="File event_id cần loại khỏi mẫu (đã dùng trước đó)")
    c = sub.add_parser("score")
    c.add_argument("--fixture", type=Path, required=True)
    c.add_argument("--report", action="append", required=True, help="VARIANT=path/report.json")
    c.add_argument("--output-dir", type=Path, required=True)
    r = sub.add_parser("rescore")
    r.add_argument("--report", type=Path, required=True)
    r.add_argument("--briefs", type=Path, required=True)
    r.add_argument("--retrieval-report", type=Path, required=True)
    r.add_argument("--kb", type=Path, required=True)
    r.add_argument("--event-ids", type=Path, required=True)
    r.add_argument("--variant", required=True)
    r.add_argument("--output-dir", type=Path, required=True)
    r.add_argument("--guards", default="v1,v2,v3",
                   help="Danh sách guard cách nhau bởi dấu phẩy, ví dụ v1,v2,v3,v4 (llm/lab/generation-guard.v4.json)")
    r.add_argument("--write-reports", action="store_true",
                   help="Ghi report phát lại theo từng guard (report-v1.json, report-v2.json) để chấm bằng score")
    args = parser.parse_args(argv)
    if args.cmd == "rescore":
        out = rescore(args.report, args.briefs, args.retrieval_report, args.kb,
                      args.event_ids.read_text(encoding="utf-8").split(), args.variant,
                      guards=tuple(g.strip() for g in args.guards.split(",") if g.strip()),
                      reports_dir=args.output_dir if args.write_reports else None)
        if "v3" in out["guards"] and "v4" in out["guards"]:
            out["changes_v3_to_v4"] = guard_changes(out, "v3", "v4")
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "rescore.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                                      encoding="utf-8")
        (args.output_dir / "rescore.md").write_text(rescore_markdown(out), encoding="utf-8")
        print(json.dumps({"sanity": out["sanity_reproduces_original"],
                          **{g: out["results"][g]["claim_kept_rate"] for g in out["results"]}}))
        return 0 if out["sanity_reproduces_original"] else 2
    if args.cmd == "select":
        exclude = set(args.exclude.read_text(encoding="utf-8").split()) if args.exclude else set()
        ids = select(args.generation_input, args.fixture, n=args.n, split=args.split, exclude=exclude)
        args.output.write_text("\n".join(ids) + "\n", encoding="utf-8")
        print(f"{len(ids)} event")
        return 0
    reports = dict(item.split("=", 1) for item in args.report)
    out = score({k: Path(v) for k, v in reports.items()}, args.fixture, args.output_dir)
    print(json.dumps(out.get("verdict_R9_vs_R0", {}), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
