"""Chấm L01/L03 tự động trên brief do LLM sinh, theo ``llm/lab/confirmation.v3.json`` (mục generation_eval).

Hai bước, chỉ đọc file:

    python -m llm.lab.generation_eval select --generation-input OUT/generation-input.json \\
        --fixture data/fixtures/unsw-v2-confirm-val --output ids.txt
    python -m llm.lab.generation_eval score --fixture data/fixtures/unsw-v2-confirm-val \\
        --report R0=GEN_R0/report.json --report R9=GEN_R9/report.json --output-dir OUT

    python -m llm.lab.generation_eval compare --spec comparisons.json --root RUNS --output-dir OUT

``compare`` (khai báo ``llm/lab/generation-eval.v2.json``) so sánh cặp theo event, bootstrap theo cụm event, CI 95%.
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

from llm.lab import generation, stats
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


def _is_v4_pre_drop(d: Mapping[str, Any]) -> bool:
    """Item bị loại ở bước prompt v4 (trước guard): claim có khóa ``features``, summary/limitations có ``detail``."""
    return "features" in d if d["section"] in generation.CLAIM_SECTIONS else "detail" in d


def encode_placeholders(text: str, features: Mapping[str, Any], train_ref: Mapping[str, Mapping[str, str]],
                        declared: list[str] | None = None) -> tuple[str, list[str]]:
    """Mã hóa lại số đã điền của prompt v4 thành placeholder trỏ tới đúng chuỗi đã điền (generation-guard.v5.json,
    offline_rescore). Prompt v4 cấm chữ số viết tay, nên mọi số còn lại trong text đã qua bước v4 đều do code điền.

    Chọn placeholder đầu tiên (theo thứ tự tên feature) có chuỗi điền trùng nguyên văn; ưu tiên feature đã khai.
    Số không khớp placeholder nào được giữ nguyên (khi phát lại sẽ bị loại, và kiểm tra tái tạo sẽ báo khác).
    Trả (text đã mã hóa, các feature đã dùng).
    """
    refs = [(m.start(), m.end()) for m in generation._REF_IN_TEXT.finditer(text)]
    names = sorted(f for f in features if isinstance(f, str))
    if declared is not None:
        names = [f for f in names if f in declared]
    out, used, last = [], [], 0
    for m in generation._NUMBER.finditer(text):
        if any(a <= m.start() < b for a, b in refs):
            continue
        raw, token = m.group(0), None
        for f in names:
            value = features.get(f)
            if value is not None and not isinstance(value, (bool, dict, list)) \
                    and generation.fmt_event_value(value) == raw:
                token = (f, None)
                break
            hit = next((k for k in generation.QUANTILE_KEYS if (train_ref.get(f) or {}).get(k) == raw), None)
            if hit:
                token = (f, hit)
                break
        if token is None:
            continue
        out.append(text[last:m.start()])
        out.append("{" + token[0] + ("." + token[1] if token[1] else "") + "}")
        used.append(token[0])
        last = m.end()
    out.append(text[last:])
    return "".join(out), list(dict.fromkeys(used))


def reconstruct_output_v4(record: Mapping[str, Any], brief: Mapping[str, Any], features: Mapping[str, Any],
                          train_ref: Mapping[str, Mapping[str, str]]) -> dict:
    """Như ``reconstruct_output`` cho lần chạy prompt v4: item loại ở bước v4 giữ nguyên text gốc của model,
    item còn lại (giữ hoặc bị guard loại) được mã hóa lại số thành placeholder."""
    data = reconstruct_output(record, brief)
    dropped = record["llm"].get("dropped") or []
    llm_brief = record["brief_source"] == "llm"
    for section in generation.CLAIM_SECTIONS:
        kept = iter(list(brief.get(section) or []) if llm_brief else [])
        lost = {d["index"]: d for d in dropped if d["section"] == section}
        items = []
        for i, item in enumerate(data[section]):
            if i in lost and _is_v4_pre_drop(lost[i]):
                items.append({"text": item["text"], "features": list(lost[i].get("features") or []),
                              "citations": item["citations"]})
                continue
            declared = None if i in lost else list(next(kept).get("features") or [])
            text, used = encode_placeholders(item["text"], features, train_ref, declared)
            items.append({"text": text, "features": declared if declared is not None else used,
                          "citations": item["citations"]})
        data[section] = items
    pre = {(d["section"], d["index"]) for d in dropped if _is_v4_pre_drop(d)}
    lims = []
    for i, text in enumerate(data["limitations"]):
        lims.append(text if ("limitations", i) in pre else encode_placeholders(text, features, train_ref)[0])
    data["limitations"] = lims
    if data.get("summary") and ("summary", 0) not in pre:
        data["summary"] = encode_placeholders(data["summary"], features, train_ref)[0]
    return data


def prompt_variant_of(report: Mapping[str, Any]) -> str:
    version = report.get("prompt_version")
    return next((k for k, v in generation.PROMPT_VARIANTS.items() if v == version), generation.DEFAULT_PROMPT)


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
    # Lần chạy prompt v4 phát lại qua đúng đường prompt v4 (generation-guard.v5.json); prompt khác giữ cách cũ.
    prompt_v4 = prompt_variant_of(report) == "v4"
    by_id = {e["event_id"]: e for e in events}
    quantiles = generation.load_quantiles() if prompt_v4 else None
    outputs: list = []
    for r in report["events"]:
        if not r["llm"].get("called"):
            continue
        if r["llm"].get("error"):
            outputs.append(generation.GenerationError(r["llm"]["error"]))
        elif prompt_v4:
            feats = generation.filter_features(by_id[r["event_id"]].get("features"))
            outputs.append(reconstruct_output_v4(r, briefs[r["event_id"]], feats,
                                                 generation.event_train_reference(feats, quantiles)))
        else:
            outputs.append(reconstruct_output(r, briefs[r["event_id"]]))
    kb = json.loads(Path(kb_path).read_text(encoding="utf-8"))
    if "v4" in guards or "v5" in guards:
        mismatched = feature_card_mismatches(kb)
        if mismatched:  # generation-guard.v4/v5.json sanity_stop: mốc train của N1 phải trùng thẻ model đã đọc
            raise ValueError(f"Thẻ feature trong KB khác thẻ dựng lại từ train-quantiles: {mismatched[:5]}")
    original = {r["event_id"]: r for r in report["events"]}
    results: dict[str, Any] = {}
    per_event: dict[str, dict] = {}
    for guard in guards:
        provider = ReplayProvider(outputs)
        replayed = generation.run(events, kb, provider=provider, max_calls=len(events), mode="replay", guard=guard,
                                  **({"prompt_variant": "v4"} if prompt_v4 else {}))
        if provider.calls != len(outputs):
            raise ValueError("Số lần gọi khi phát lại khác bản gốc")
        miscite = feature_miscite(replayed["events"])  # trước khi bỏ brief khỏi record khi ghi report
        if reports_dir is not None:
            Path(reports_dir).mkdir(parents=True, exist_ok=True)
            brief_lines = []
            for rec, orig in zip(replayed["events"], report["events"]):
                brief_lines.append(json.dumps({"event_id": rec["event_id"], "route": rec["route"],
                                               "brief_source": rec["brief_source"], "brief": rec.get("brief")},
                                              ensure_ascii=False))
                rec.pop("brief", None)
                rec.get("prompt", {}).pop("_prompt", None)
                if rec["llm"].get("called"):
                    rec["llm"]["usage"] = orig["llm"].get("usage")
            replayed["calls_made"] = report.get("calls_made")
            (Path(reports_dir) / f"report-{guard}.json").write_text(
                json.dumps(replayed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (Path(reports_dir) / f"briefs-{guard}.jsonl").write_text("\n".join(brief_lines) + "\n", encoding="utf-8")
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
    declaration = ("generation-guard.v5.json" if "v5" in guards else
                   "generation-guard.v4.json" if "v4" in guards else "generation-guard.v3.json")
    return {"declaration": declaration, "prompt_variant": prompt_variant_of(report),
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
    for cand in ("v4", "v5"):
        if f"changes_v3_to_{cand}" in out:
            c = out[f"changes_v3_to_{cand}"]
            lines += ["", f"Đổi kết quả v3 -> {cand}: loại thêm "
                          f"{json.dumps(c['dropped_only_by_candidate'], ensure_ascii=False)}; "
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
    rebuilt = generation.guard_train_reference()["card_texts"]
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


# ---------------------------------------------------------------------------------------------------------
# Chấm vòng lặp sinh brief v2 (llm/lab/generation-loop.v2.json): prompt v3 so với v4, chỉ đọc file
# ---------------------------------------------------------------------------------------------------------

LOOP2_DECLARATION = "generation-loop.v2.json"


def _norm_ref(ref) -> str:
    return str(ref or "").strip().strip("[]").strip().upper()


def loop2_run_metrics(report: Mapping[str, Any], briefs: Mapping[str, dict], features_by_id: Mapping[str, dict],
                      labels: Mapping[str, dict], quantiles: Mapping[str, Any]) -> dict:
    """Chỉ số của một lần chạy theo mục ``metrics`` của khai báo; không chứa text brief hay prompt."""
    records = report["events"]
    n = len(records)
    proposed = kept = with_output = with_drop = 0
    feature_claims = c1 = 0
    c1_detail: dict[str, int] = {}
    drops: dict[str, int] = {}
    normal_intrusion = 0
    kept_claims = mis_claims = checked = mis_numbers = unmatched = 0
    all_claims = all_mis_claims = all_checked = all_mis_numbers = 0
    examples = []
    v4 = {"placeholders_filled": 0, "kept_claims_naming_undeclared_feature": 0}
    for r in records:
        llm = r["llm"]
        eid = r["event_id"]
        feats = features_by_id.get(eid, {})
        if not llm.get("called") or "dropped" not in llm:
            continue
        with_output += 1
        proposed += llm.get("claims_proposed", 0)
        kept += llm.get("claims_kept", 0)
        claim_drops = [d for d in llm["dropped"] if d["section"] in generation.CLAIM_SECTIONS]
        if claim_drops:
            with_drop += 1
        for k, v in llm.get("dropped_by_reason", {}).items():
            drops[k] = drops.get(k, 0) + v
        if labels.get(eid, {}).get("label") == 0:
            normal_intrusion += llm.get("dropped_by_reason", {}).get("confirmed_intrusion", 0)
        for k in v4:
            v4[k] += (llm.get("v4") or {}).get(k, 0)
        ref_map = (r.get("context") or {}).get("ref_map") or {}
        brief = briefs.get(eid) or {}
        kept_items = [item for s in generation.CLAIM_SECTIONS for item in (brief.get(s) or [])] \
            if r.get("brief_source") == "llm" else []
        for item in kept_items:
            ids = [c.get("card_id") for c in item.get("citations", [])]
            if any(isinstance(i, str) and i.startswith("feature:") for i in ids):
                feature_claims += 1
            att = generation.number_attribution(item["text"], feats, quantiles)
            kept_claims += 1
            all_claims += 1
            checked += att["checked"]
            all_checked += att["checked"]
            mis_numbers += att["misattributed"]
            all_mis_numbers += att["misattributed"]
            unmatched += att["unmatched"]
            if att["misattributed"]:
                mis_claims += 1
                all_mis_claims += 1
                examples += [{"event_id": eid, **x} for x in att["items"]]
        for d in claim_drops:
            ids = [ref_map.get(_norm_ref(c.get("ref"))) for c in d.get("citations") or []]
            if any(isinstance(i, str) and i.startswith("feature:") for i in ids):
                feature_claims += 1
            if d["reason"] == "feature_card_mismatch":
                c1 += 1
                key = d.get("detail") or "unknown"
                c1_detail[key] = c1_detail.get(key, 0) + 1
            att = generation.number_attribution(d.get("text") or "", feats, quantiles)
            all_claims += 1
            all_checked += att["checked"]
            all_mis_numbers += att["misattributed"]
            all_mis_claims += 1 if att["misattributed"] else 0
    usage = [r["llm"].get("usage") or {} for r in records if r["llm"].get("called")]
    pt = sum(u.get("prompt_tokens") or 0 for u in usage)
    ct = sum(u.get("completion_tokens") or 0 for u in usage)
    call_costs = [(u.get("prompt_tokens") or 0) / 1e6 * PRICE_PER_MTOK["input"]
                  + (u.get("completion_tokens") or 0) / 1e6 * PRICE_PER_MTOK["output"] for u in usage]
    fallback: dict[str, int] = {}
    for r in records:
        if r.get("fallback_reason"):
            fallback[r["fallback_reason"]] = fallback.get(r["fallback_reason"], 0) + 1
    llm_briefs = sum(1 for r in records if r.get("brief_source") == "llm")
    return {
        "prompt_version": report.get("prompt_version"), "guard": report.get("guard"), "events": n,
        "llm_calls": report.get("calls_made"), "events_with_output": with_output,
        "claims_proposed": proposed, "claims_kept": kept,
        "claim_drop_rate": _rate(proposed - kept, proposed),
        "events_with_claim_drop": with_drop, "event_drop_rate": _rate(with_drop, with_output),
        "dropped_by_reason": dict(sorted(drops.items())),
        "feature_card_claims": feature_claims, "feature_card_mismatch": c1, "feature_card_mismatch_detail": c1_detail,
        "feature_miscite_rate": _rate(c1, feature_claims),
        "claims_per_event": round(proposed / n, 2) if n else None,
        "llm_briefs": llm_briefs, "llm_brief_rate": _rate(llm_briefs, n),
        "fallback_reasons": dict(sorted(fallback.items())),
        "misattribution_kept": {"claims": kept_claims, "claims_with_misattributed": mis_claims,
                                "misattributed_claim_rate": _rate(mis_claims, kept_claims),
                                "numbers_checked": checked, "numbers_misattributed": mis_numbers,
                                "numbers_unmatched": unmatched},
        "misattribution_proposed": {"claims": all_claims, "claims_with_misattributed": all_mis_claims,
                                    "numbers_checked": all_checked, "numbers_misattributed": all_mis_numbers},
        "misattributed_examples": examples,
        "normal_fp_events": sum(1 for r in records if labels.get(r["event_id"], {}).get("label") == 0),
        "normal_fp_intrusion_drops": normal_intrusion,
        "v4": v4 if report.get("prompt_version") == generation.PROMPT_VARIANTS["v4"] else None,
        "tokens": {"prompt": pt, "completion": ct, "usage_reported": sum(1 for u in usage if u.get("usage_available"))},
        "cost_usd": round(sum(call_costs), 5), "max_call_cost_usd": round(max(call_costs), 5) if call_costs else None,
    }


def _mean(values):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 4) if values else None


def loop2_decision(runs: Mapping[str, Mapping[str, Any]]) -> dict:
    """Luật chọn (a)-(f) của ``selection_rule`` trong khai báo; runs có khóa v3-a, v3-b, v4-a, v4-b."""
    def get(prefix, key, sub=None):
        out = []
        for rid in sorted(runs):
            if rid.startswith(prefix):
                m = runs[rid]
                out.append(m[sub][key] if sub else m[key])
        return out

    mis3 = get("v3", "misattributed_claim_rate", "misattribution_kept")
    mis4 = get("v4", "misattributed_claim_rate", "misattribution_kept")
    means = {}
    for key in ("claim_drop_rate", "llm_brief_rate", "claims_per_event", "feature_miscite_rate", "event_drop_rate"):
        means[key] = {"v3": _mean(get("v3", key)), "v4": _mean(get("v4", key))}
    means["misattributed_claim_rate"] = {"v3": _mean(mis3), "v4": _mean(mis4)}

    def pts(key):
        a, b = means[key]["v3"], means[key]["v4"]
        return None if a is None or b is None else round((b - a) * 100, 2)

    complete = len(mis3) == 2 and len(mis4) == 2 and None not in mis3 + mis4
    separated = complete and max(mis4) < min(mis3)
    checks = {
        "a_misattribution_separated": separated,
        "b_claim_drop_rate_within_3pts": pts("claim_drop_rate") is not None and pts("claim_drop_rate") <= 3.0,
        "c_llm_brief_rate_within_10pts": pts("llm_brief_rate") is not None and pts("llm_brief_rate") >= -10.0,
        "d_claims_per_event_at_least_80pct": (means["claims_per_event"]["v4"] is not None
                                              and means["claims_per_event"]["v3"] is not None
                                              and means["claims_per_event"]["v4"] >= 0.8 * means["claims_per_event"]["v3"]),
        "e_feature_miscite_within_5pts": pts("feature_miscite_rate") is not None and pts("feature_miscite_rate") <= 5.0,
        "f_no_normal_fp_intrusion_v4": all(v == 0 for v in get("v4", "normal_fp_intrusion_drops")),
    }
    chosen = "v4" if complete and all(checks.values()) else "v3"
    if not complete:
        status = "thiếu lần chạy"
    elif not separated:
        status = "chưa phân định" if mis4 and mis3 and min(mis4) < max(mis3) else "v4 không tốt hơn"
    else:
        status = "v4 đạt" if chosen == "v4" else "v4 tách được nhưng vi phạm ràng buộc"
    return {"means": means, "delta_points_v4_minus_v3": {k: pts(k) for k in means if k != "claims_per_event"},
            "misattributed_claim_rate_runs": {"v3": mis3, "v4": mis4}, "checks": checks,
            "status": status, "chosen": chosen, "final_confirmation": "chờ"}


def loop2(runs: Mapping[str, Path], retrieval_report: Path, fixture: Path, variant: str = "R9",
          quantiles_path: Path | None = None) -> dict:
    events = generation.load_events(Path(retrieval_report), variant)
    features_by_id = {e["event_id"]: generation.filter_features(e.get("features")) for e in events}
    labels = load_ground_truth(Path(fixture))
    quantiles = generation.load_quantiles(quantiles_path or generation.QUANTILES_PATH)
    out_runs, ids = {}, set()
    for rid, run_dir in runs.items():
        run_dir = Path(run_dir)
        report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
        briefs = {b["event_id"]: b["brief"] for b in map(json.loads,
                  (run_dir / "briefs.jsonl").read_text(encoding="utf-8").splitlines())}
        ids.add(tuple(r["event_id"] for r in report["events"]))
        out_runs[rid] = loop2_run_metrics(report, briefs, features_by_id, labels, quantiles)
    if len(ids) > 1:
        raise ValueError("Các lần chạy phải cùng danh sách event")
    total = round(sum(m["cost_usd"] for m in out_runs.values()), 5)
    return {"declaration": LOOP2_DECLARATION, "events": len(next(iter(ids))) if ids else 0,
            "runs": out_runs, "decision": loop2_decision(out_runs),
            "cost_usd_total": total,
            "llm_calls_total": sum(m["llm_calls"] or 0 for m in out_runs.values())}


# ---------------------------------------------------------------------------------------------------------
# Báo lại vòng lặp sinh brief v2 theo chỉ số number_attribution_v2 (generation-guard.v5.json), chỉ đọc file.
# Phân tích sau khi đã thấy kết quả: không đổi kết luận của generation-loop.v2.json.
# ---------------------------------------------------------------------------------------------------------

def _claim_texts(record: Mapping[str, Any], brief: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    kept = ([item["text"] for s in generation.CLAIM_SECTIONS for item in (brief.get(s) or [])]
            if record.get("brief_source") == "llm" else [])
    dropped = [d.get("text") or "" for d in record["llm"].get("dropped") or []
               if d["section"] in generation.CLAIM_SECTIONS]
    return kept, dropped


def attribution_counts(texts: list[str], features: Mapping[str, Any], quantiles: Mapping[str, Any], metric) -> dict:
    claims = flagged = checked = mis = unmatched = 0
    items = []
    for text in texts:
        att = metric(text, features, quantiles)
        claims += 1
        checked += att["checked"]
        mis += att["misattributed"]
        unmatched += att["unmatched"]
        if att["misattributed"]:
            flagged += 1
            items += att["items"]
    return {"claims": claims, "claims_with_misattributed": flagged, "misattributed_claim_rate": _rate(flagged, claims),
            "numbers_checked": checked, "numbers_misattributed": mis, "numbers_unmatched": unmatched, "items": items}


def loop2_attribution_v2(runs: Mapping[str, Path], retrieval_report: Path, variant: str = "R9",
                         quantiles_path: Path | None = None) -> dict:
    """Chỉ số số-gán-sai cũ (number_attribution) và bản 2 (number_attribution_v2) trên claim giữ lại và claim đề
    xuất của các lần chạy loop-gen-v2; áp lại điều kiện (a) của selection_rule chỉ để mô tả."""
    events = generation.load_events(Path(retrieval_report), variant)
    features_by_id = {e["event_id"]: generation.filter_features(e.get("features")) for e in events}
    quantiles = generation.load_quantiles(quantiles_path or generation.QUANTILES_PATH)
    metrics = {"number_attribution": generation.number_attribution,
               "number_attribution_v2": generation.number_attribution_v2}
    out_runs: dict[str, dict] = {}
    for rid, run_dir in runs.items():
        run_dir = Path(run_dir)
        report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
        briefs = {b["event_id"]: b["brief"] for b in map(json.loads,
                  (run_dir / "briefs.jsonl").read_text(encoding="utf-8").splitlines())}
        row: dict[str, Any] = {"prompt_version": report.get("prompt_version"), "guard": report.get("guard")}
        for name, fn in metrics.items():
            kept_all = {"kept": [], "proposed": []}
            per = {"kept": [], "proposed": []}
            for r in report["events"]:
                if not r["llm"].get("called") or "dropped" not in r["llm"]:
                    continue
                kept, dropped = _claim_texts(r, briefs.get(r["event_id"]) or {})
                feats = features_by_id.get(r["event_id"], {})
                for scope, texts in (("kept", kept), ("proposed", kept + dropped)):
                    c = attribution_counts(texts, feats, quantiles, fn)
                    c["items"] = [{"event_id": r["event_id"], **x} for x in c["items"]]
                    per[scope].append(c)
            for scope in per:
                agg = {k: sum(c[k] for c in per[scope]) for k in
                       ("claims", "claims_with_misattributed", "numbers_checked", "numbers_misattributed",
                        "numbers_unmatched")}
                agg["misattributed_claim_rate"] = _rate(agg["claims_with_misattributed"], agg["claims"])
                agg["items"] = [x for c in per[scope] for x in c["items"]]
                kept_all[scope] = agg
            row[name] = kept_all
        out_runs[rid] = row
    decision = {}
    for name in metrics:
        v3 = [out_runs[r][name]["kept"]["misattributed_claim_rate"] for r in sorted(out_runs) if r.startswith("v3")]
        v4 = [out_runs[r][name]["kept"]["misattributed_claim_rate"] for r in sorted(out_runs) if r.startswith("v4")]
        complete = len(v3) == 2 and len(v4) == 2 and None not in v3 + v4
        separated = complete and max(v4) < min(v3)
        status = ("thiếu lần chạy" if not complete else "v4 tách được (thấp hơn mọi lần v3)" if separated
                  else "chưa phân định" if min(v4) < max(v3) else "v4 không tốt hơn")
        decision[name] = {"v3": v3, "v4": v4, "a_misattribution_separated": separated, "status": status}
    return {"declaration": "generation-guard.v5.json", "loop_declaration": LOOP2_DECLARATION,
            "note": "Phân tích sau khi đã thấy kết quả; không đổi kết luận giữ prompt v3 của generation-loop.v2.json.",
            "runs": out_runs, "condition_a": decision}

# ---------------------------------------------------------------------------------------------------------
# Chấm v2 (llm/lab/generation-eval.v2.json): chỉ số mức event, so sánh cặp, bootstrap theo cụm event, CI
# ---------------------------------------------------------------------------------------------------------

DECLARATION_V2 = Path(__file__).with_name("generation-eval.v2.json")
DUPLICATE_THRESHOLD = 0.8
DUPLICATE_SENSITIVITY = 0.6
COVERAGE_EXCLUDED = frozenset({"missing_ftp_http_fields"})
PRACTICAL = {"rates_points": 2.0, "claims_kept_per_event": 0.5}
# (tên, chiều tốt: True = cao hơn tốt hơn, False = thấp hơn tốt hơn, None = chỉ mô tả; là tỷ lệ -> đổi sang điểm %)
EVENT_METRICS = (
    ("claim_kept_rate", True, True),
    ("critical_attempt_rate", False, True),
    ("llm_brief", True, True),
    ("any_drop", False, True),
    ("claims_kept", None, False),
    ("duplicate_claim_rate", False, True),
    ("duplicate_claim_rate_0.6", False, True),
    ("observation_coverage", True, True),
    ("observation_coverage_cited", True, True),
    ("observation_coverage_all", True, True),
    ("feature_citation_precision", True, True),
)
# Tỷ lệ gộp (micro) tương ứng: tử, mẫu trong từng event
MICRO = {"claim_kept_rate": ("_kept", "_proposed"), "critical_attempt_rate": ("_critical", "_proposed"),
         "duplicate_claim_rate": ("_dup", "_dup_den"), "observation_coverage": ("_covered", "_activated"),
         "feature_citation_precision": ("_prec_ok", "_prec_den")}
NON_INFERIORITY = (("claim_kept_rate", -5.0, True), ("critical_attempt_rate", 5.0, False), ("llm_brief", -10.0, True))
BINARY_METRICS = ("llm_brief", "any_drop")


def load_briefs(path: Path) -> dict[str, dict]:
    return {b["event_id"]: b for b in map(json.loads, Path(path).read_text(encoding="utf-8").splitlines()) if b}


def load_profiles(generation_input: Path) -> dict[str, dict]:
    data = json.loads(Path(generation_input).read_text(encoding="utf-8"))
    return {e["event_id"]: (e.get("profile") or {}) for e in data["events"]}


def _claims(brief: Mapping[str, Any] | None):
    for section in generation.CLAIM_SECTIONS:
        for item in (brief or {}).get(section) or []:
            if isinstance(item, Mapping):
                yield section, item


def _cited(item: Mapping[str, Any]) -> list[str]:
    seen: list[str] = []
    for c in item.get("citations") or []:
        cid = c.get("card_id") if isinstance(c, Mapping) else None
        if isinstance(cid, str) and cid not in seen:
            seen.append(cid)
    return seen


def observation_coverage(brief: Mapping[str, Any], observations, *, cited_only: bool = False,
                         excluded=COVERAGE_EXCLUDED) -> dict:
    """Quan sát đã kích hoạt được claim mục observations nêu tên feature evidence hoặc cite thẻ evidence."""
    obs_claims = [item for section, item in _claims(brief) if section == "observations"]
    per_obs = {}
    for obs in observations or []:
        name = obs.get("name") if isinstance(obs, Mapping) else None
        if not isinstance(name, str) or name in excluded:
            continue
        evidence = [f for f in (obs.get("evidence") or {}) if isinstance(f, str)]
        cards = {f"feature:{f}" for f in evidence} | {f"observation:{name}"}
        covered = False
        for item in obs_claims:
            if cards & set(_cited(item)):
                covered = True
            elif not cited_only and generation.mentioned_features(item.get("text") or "", evidence):
                covered = True
            if covered:
                break
        per_obs[name] = covered
    return {"activated": len(per_obs), "covered": sum(per_obs.values()), "per_observation": per_obs}


def feature_citation_precision(brief: Mapping[str, Any], feature_names=None) -> dict:
    """Thẻ feature được cite (một lần mỗi claim) có feature nằm trong tập feature claim nêu tên."""
    names = feature_names or generation.UNSW_FEATURES
    ok = den = 0
    for _, item in _claims(brief):
        cited = [c.split(":", 1)[1] for c in _cited(item) if c.startswith("feature:")]
        if not cited:
            continue
        named = generation.mentioned_features(item.get("text") or "", names)
        if not named:
            continue
        den += len(cited)
        ok += sum(1 for f in cited if f in named)
    return {"correct": ok, "cited": den}


def event_metrics(report: Mapping[str, Any], briefs: Mapping[str, Mapping], profiles: Mapping[str, Mapping]) -> list[dict]:
    """Giá trị từng chỉ số mức event (None khi chỉ số không được định nghĩa cho event đó)."""
    rows = []
    for r in report["events"]:
        eid = r["event_id"]
        llm = r.get("llm") or {}
        proposed = llm.get("claims_proposed", 0) if llm.get("called") else 0
        kept = llm.get("claims_kept", 0)
        drops = llm.get("dropped_by_reason") or {}
        critical = sum(drops.get(k, 0) for k in CRITICAL_REASONS)
        row: dict[str, Any] = {"event_id": eid, "brief_source": r.get("brief_source"),
                               "llm_brief": 1.0 if r.get("brief_source") == "llm" else 0.0}
        if proposed > 0:
            row.update(claim_kept_rate=kept / proposed, critical_attempt_rate=critical / proposed,
                       any_drop=1.0 if kept < proposed else 0.0, claims_kept=float(kept),
                       _kept=kept, _proposed=proposed, _critical=critical)
        if r.get("brief_source") == "llm":
            if eid not in briefs:
                raise ValueError(f"{eid}: thiếu brief trong briefs.jsonl")
            brief = briefs[eid].get("brief") or {}
            texts = [item.get("text") or "" for _, item in _claims(brief)]
            if len(texts) >= 2:
                dup, n = stats.duplicates(texts, DUPLICATE_THRESHOLD)
                dup6, n6 = stats.duplicates(texts, DUPLICATE_SENSITIVITY)
                if n:
                    row.update({"duplicate_claim_rate": dup / n, "_dup": dup, "_dup_den": n,
                                "duplicate_claim_rate_0.6": dup6 / n6})
            observations = (profiles.get(eid) or {}).get("observations") or []
            cov = observation_coverage(brief, observations)
            if cov["activated"]:
                strict = observation_coverage(brief, observations, cited_only=True)
                row.update(observation_coverage=cov["covered"] / cov["activated"],
                           observation_coverage_cited=strict["covered"] / strict["activated"],
                           _covered=cov["covered"], _activated=cov["activated"], _per_observation=cov["per_observation"])
            cov_all = observation_coverage(brief, observations, excluded=frozenset())
            if cov_all["activated"]:
                row["observation_coverage_all"] = cov_all["covered"] / cov_all["activated"]
            prec = feature_citation_precision(brief)
            if prec["cited"]:
                row.update(feature_citation_precision=prec["correct"] / prec["cited"],
                           _prec_ok=prec["correct"], _prec_den=prec["cited"])
        rows.append(row)
    return rows


def _scale(name: str, rate: bool, value):
    """Tỷ lệ đổi sang điểm phần trăm; ``name`` giữ để đọc lời gọi dễ hơn."""
    if value is None:
        return None
    return value * 100 if rate else value


def summarize_run(rows: list[dict], *, resamples: int = stats.RESAMPLES, seed: int = stats.SEED) -> dict:
    out: dict[str, Any] = {"events": len(rows)}
    for name, _, rate in EVENT_METRICS:
        values = [_scale(name, rate, r[name]) for r in rows if r.get(name) is not None]
        entry = stats.bootstrap_mean(values, resamples=resamples, seed=seed) or {"n": 0, "mean": None, "ci95": None}
        if name in BINARY_METRICS and values:
            k = sum(1 for r in rows if r.get(name) == 1.0)
            entry["wilson95"] = [x * 100 for x in stats.wilson(k, len(values))]
            entry["k"] = k
        if name in MICRO:
            num, den = MICRO[name]
            d = sum(r.get(den, 0) for r in rows)
            entry["micro"] = {"num": sum(r.get(num, 0) for r in rows), "den": d,
                              "rate": (sum(r.get(num, 0) for r in rows) / d * 100) if d else None}
        out[name] = entry
    per_obs: dict[str, list[int]] = {}
    for r in rows:
        for o, cov in (r.get("_per_observation") or {}).items():
            per_obs.setdefault(o, [0, 0])
            per_obs[o][0] += int(cov)
            per_obs[o][1] += 1
    out["coverage_by_observation"] = {o: {"covered": c, "activated": n} for o, (c, n) in sorted(per_obs.items())}
    return out


def compare_rows(base: list[dict], cand: list[dict], *, resamples: int = stats.RESAMPLES,
                 seed: int = stats.SEED) -> dict:
    """So sánh cặp theo event (cand - base) cho mọi chỉ số, kèm nhãn và kiểm không kém hơn."""
    if [r["event_id"] for r in base] != [r["event_id"] for r in cand]:
        raise ValueError("Hai lần chạy phải cùng danh sách event, cùng thứ tự")
    metrics: dict[str, Any] = {}
    for name, higher, rate in EVENT_METRICS:
        pairs = [(b, c) for b, c in zip(base, cand) if b.get(name) is not None and c.get(name) is not None]
        entry: dict[str, Any] = {"n_base": sum(1 for b in base if b.get(name) is not None),
                                 "n_cand": sum(1 for c in cand if c.get(name) is not None)}
        res = stats.paired_bootstrap([_scale(name, rate, b[name]) for b, _ in pairs],
                                     [_scale(name, rate, c[name]) for _, c in pairs], resamples=resamples, seed=seed)
        if res is None:
            entry.update(n_pairs=0, diff=None, ci95=None, label="không có cặp")
        else:
            entry.update(res)
            entry["base_mean"] = stats.mean([_scale(name, rate, b[name]) for b, _ in pairs])
            entry["cand_mean"] = stats.mean([_scale(name, rate, c[name]) for _, c in pairs])
            practical = PRACTICAL["rates_points"] if rate else PRACTICAL["claims_kept_per_event"]
            entry["label"] = ("mô tả" if higher is None else
                              stats.classify(res["diff"], res["ci95"], higher_is_better=higher, practical=practical))
        if name in MICRO and pairs:
            num, den = MICRO[name]
            micro = stats.paired_ratio_bootstrap([b.get(num, 0) for b, _ in pairs], [b.get(den, 0) for b, _ in pairs],
                                                 [c.get(num, 0) for _, c in pairs], [c.get(den, 0) for _, c in pairs],
                                                 resamples=resamples, seed=seed)
            if micro:
                entry["micro"] = {k: (v * 100 if k in ("base", "cand", "diff") else
                                      [x * 100 for x in v] if k == "ci95" else v) for k, v in micro.items()}
        metrics[name] = entry
    checks = {}
    for name, margin, higher in NON_INFERIORITY:
        ci = metrics[name].get("ci95")
        checks[name] = "chưa kết luận" if ci is None else stats.non_inferiority(ci, margin, higher_is_better=higher)
    overall = ("đạt" if all(v == "đạt" for v in checks.values()) else
               "không đạt" if any(v == "không đạt" for v in checks.values()) else "chưa kết luận")
    sd_kept = metrics["claim_kept_rate"].get("sd_diff")
    kept_label = metrics["claim_kept_rate"].get("label")
    constraint_worse = [n for n in ("llm_brief", "critical_attempt_rate")
                        if str(metrics[n].get("label", "")).startswith("kém hơn")]
    return {"metrics": metrics,
            "non_inferiority": {"checks": checks, "overall": overall},
            "better_than_base": kept_label == "tốt hơn" and not constraint_worse,
            "sample_size_claim_kept": {f"delta_{int(d)}pts": stats.sample_size_paired(sd_kept, d) for d in (2.0, 5.0)},
            "sd_diff_claim_kept_points": sd_kept}


def load_run(report: Path, briefs: Path, profiles: Mapping[str, Mapping]) -> list[dict]:
    rep = json.loads(Path(report).read_text(encoding="utf-8"))
    return event_metrics(rep, load_briefs(briefs), profiles)


def compare(base: tuple[Path, Path], cand: tuple[Path, Path], generation_input: Path, *,
            resamples: int = stats.RESAMPLES, seed: int = stats.SEED) -> dict:
    profiles = load_profiles(generation_input)
    b, c = load_run(*base, profiles), load_run(*cand, profiles)
    out = compare_rows(b, c, resamples=resamples, seed=seed)
    out.update(declaration=DECLARATION_V2.name, events=len(b), resamples=resamples, seed=seed,
               base_summary=summarize_run(b, resamples=resamples, seed=seed),
               cand_summary=summarize_run(c, resamples=resamples, seed=seed))
    return out


def compare_spec(spec: Mapping[str, Any], root: Path, *, resamples: int = stats.RESAMPLES,
                 seed: int = stats.SEED) -> dict:
    """Chạy danh sách so sánh trong spec (đường dẫn tương đối với ``root``)."""
    root = Path(root)
    profiles = load_profiles(root / spec["generation_input"])
    cache: dict[tuple[str, str], list[dict]] = {}

    def run_rows(entry):
        key = (entry["report"], entry["briefs"])
        if key not in cache:
            cache[key] = load_run(root / entry["report"], root / entry["briefs"], profiles)
        return cache[key]

    results = []
    for comp in spec["comparisons"]:
        b, c = run_rows(comp["base"]), run_rows(comp["cand"])
        res = compare_rows(b, c, resamples=resamples, seed=seed)
        res.update(name=comp["name"], guard=comp.get("guard"), kind=comp.get("kind", "so sánh"),
                   old_conclusion=comp.get("old_conclusion"), events=len(b),
                   base_summary=summarize_run(b, resamples=resamples, seed=seed),
                   cand_summary=summarize_run(c, resamples=resamples, seed=seed))
        results.append(res)
    return {"declaration": DECLARATION_V2.name, "resamples": resamples, "seed": seed, "comparisons": results}


def _fmt(x, nd=2):
    return "-" if x is None else f"{x:.{nd}f}"


def _ci_text(ci, nd=2):
    return "-" if not ci else f"[{_fmt(ci[0], nd)}; {_fmt(ci[1], nd)}]"


def compare_markdown(out: Mapping[str, Any]) -> str:
    comps = out["comparisons"] if "comparisons" in out else [dict(out, name="so sánh")]
    lines = ["# So sánh cặp theo event (generation-eval v2)", "",
             f"Khai báo trước: `llm/lab/{out['declaration']}`. Bootstrap theo cụm event, {out['resamples']} lần, "
             f"seed {out['seed']}. Hiệu số = ứng viên - gốc, điểm phần trăm (claims_kept: claim/event).", ""]
    for c in comps:
        m = c["metrics"]
        lines += [f"## {c['name']}" + (f" (guard {c['guard']})" if c.get("guard") else ""), "",
                  f"{c['events']} event. Không kém hơn (luật v2): {c['non_inferiority']['overall']} "
                  f"({json.dumps(c['non_inferiority']['checks'], ensure_ascii=False)}). "
                  f"Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: "
                  f"{c['sample_size_claim_kept']['delta_2pts']}/{c['sample_size_claim_kept']['delta_5pts']}.", "",
                  "| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |",
                  "|---|---|---|---|---|---|---|---|"]
        for name, _, _ in EVENT_METRICS:
            e = m[name]
            micro = e.get("micro")
            mtxt = f"{_fmt(micro['diff'])} {_ci_text(micro['ci95'])}" if micro else ""
            lines.append(f"| {name} | {e.get('n_pairs', 0)} | {_fmt(e.get('base_mean'))} | {_fmt(e.get('cand_mean'))} | "
                         f"{_fmt(e.get('diff'))} | {_ci_text(e.get('ci95'))} | {e.get('label')} | {mtxt} |")
        lines.append("")
    return "\n".join(lines)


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
                   help="Danh sách guard cách nhau bởi dấu phẩy, ví dụ v1,v2,v3,v4,v5 (llm/lab/generation-guard.v5.json)")
    r.add_argument("--write-reports", action="store_true",
                   help="Ghi report phát lại theo từng guard (report-v1.json, report-v2.json) để chấm bằng score")
    l2 = sub.add_parser("loop2", help="Chấm các lần chạy của generation-loop.v2 (prompt v3 so với v4)")
    l2.add_argument("--run", action="append", required=True, help="RUN_ID=thư mục có report.json và briefs.jsonl")
    l2.add_argument("--retrieval-report", type=Path, required=True)
    l2.add_argument("--fixture", type=Path, required=True)
    l2.add_argument("--variant", default="R9")
    l2.add_argument("--output", type=Path, required=True)
    la = sub.add_parser("loop2-attribution",
                        help="Chỉ số số-gán-sai cũ và bản 2 cho các lần chạy loop-gen-v2 (generation-guard.v5.json)")
    la.add_argument("--run", action="append", required=True, help="RUN_ID=thư mục có report.json và briefs.jsonl")
    la.add_argument("--retrieval-report", type=Path, required=True)
    la.add_argument("--variant", default="R9")
    la.add_argument("--output", type=Path, required=True)
    k = sub.add_parser("compare", help="So sánh cặp theo event, bootstrap theo cụm (generation-eval.v2.json)")
    k.add_argument("--spec", type=Path, help="JSON danh sách so sánh (đường dẫn tương đối với --root)")
    k.add_argument("--root", type=Path, default=Path("."))
    k.add_argument("--generation-input", type=Path, help="generation-input.json (lấy profile quan sát)")
    k.add_argument("--base-report", type=Path)
    k.add_argument("--base-briefs", type=Path)
    k.add_argument("--cand-report", type=Path)
    k.add_argument("--cand-briefs", type=Path)
    k.add_argument("--resamples", type=int, default=stats.RESAMPLES)
    k.add_argument("--seed", type=int, default=stats.SEED)
    k.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "loop2-attribution":
        out = loop2_attribution_v2({k: Path(v) for k, v in (item.split("=", 1) for item in args.run)},
                                   args.retrieval_report, args.variant)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: v["status"] for k, v in out["condition_a"].items()}, ensure_ascii=False))
        return 0
    if args.cmd == "loop2":
        out = loop2({k: Path(v) for k, v in (item.split("=", 1) for item in args.run)}, args.retrieval_report,
                    args.fixture, args.variant)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"cost_usd_total": out["cost_usd_total"], "status": out["decision"]["status"],
                          "chosen": out["decision"]["chosen"]}, ensure_ascii=False))
        return 0
    if args.cmd == "compare":
        if args.spec:
            out = compare_spec(json.loads(args.spec.read_text(encoding="utf-8")), args.root,
                               resamples=args.resamples, seed=args.seed)
        else:
            needed = (args.generation_input, args.base_report, args.base_briefs, args.cand_report, args.cand_briefs)
            if any(x is None for x in needed):
                parser.error("compare cần --spec hoặc đủ --generation-input, --base-report/briefs, --cand-report/briefs")
            out = compare((args.base_report, args.base_briefs), (args.cand_report, args.cand_briefs),
                          args.generation_input, resamples=args.resamples, seed=args.seed)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "compare.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                                      encoding="utf-8")
        (args.output_dir / "compare.md").write_text(compare_markdown(out), encoding="utf-8")
        items = out.get("comparisons") or [out]
        for c in items:
            e = c["metrics"]["claim_kept_rate"]
            print(json.dumps({"name": c.get("name"), "guard": c.get("guard"), "kept_diff": e.get("diff"),
                              "ci95": e.get("ci95"), "label": e.get("label"),
                              "non_inferiority": c["non_inferiority"]["overall"]}, ensure_ascii=False))
        return 0
    if args.cmd == "rescore":
        out = rescore(args.report, args.briefs, args.retrieval_report, args.kb,
                      args.event_ids.read_text(encoding="utf-8").split(), args.variant,
                      guards=tuple(g.strip() for g in args.guards.split(",") if g.strip()),
                      reports_dir=args.output_dir if args.write_reports else None)
        for cand in ("v4", "v5"):
            if "v3" in out["guards"] and cand in out["guards"]:
                out[f"changes_v3_to_{cand}"] = guard_changes(out, "v3", cand)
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
