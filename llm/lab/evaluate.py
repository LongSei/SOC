"""Chạy so sánh variant retrieval của RAG lab trên fixture replay có nhãn (chỉ chạy trong CI).

    python -m llm.lab.evaluate --kb kb.json --fixture data/fixtures/unsw-v2-demo-val --output-dir OUT \\
        [--variants V0,V1,...]

Thứ tự cố định để cô lập nhãn:
1. Đọc replay (không nhãn), chấm score bằng bundle ML, giữ event được flag.
2. Chạy profile + retrieve cho mọi variant (V5/V6 chạy chưa gate abstention). Hàm retrieval chỉ nhận features.
3. Sau đó mới đọc ``evaluator/ground_truth.csv``: chọn ngưỡng abstention trên dev theo protocol, áp cổng lên
   V5/V6, tính chỉ số trên dev và held-out, ghi verdict theo luật khai báo trước.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np

from llm.lab import retrievers, variants as variant_defs
from llm.lab.profiler import check_features, profile

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROTOCOL = Path(__file__).with_name("protocol.v1.json")
DEFAULT_QUANTILES = Path(__file__).parent / "kb" / "train-quantiles.json"
SPLITS = ("dev", "held_out")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def split_of(event_id: str) -> str:
    return "dev" if int(hashlib.sha256(event_id.encode("utf-8")).hexdigest(), 16) % 2 == 0 else "held_out"


def _manifest(fixture: Path) -> dict:
    path = fixture / "runtime" / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def load_replay(fixture: Path) -> list[dict]:
    path = fixture / "runtime" / "replay.jsonl"
    expected = _manifest(fixture).get("replay_sha256")
    if expected and sha256_file(path) != expected:
        raise ValueError("replay.jsonl không khớp sha256 trong manifest")
    events = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                events.append(json.loads(line))
    ids = [e["event_id"] for e in events]
    if len(ids) != len(set(ids)):
        raise ValueError("event_id trùng trong replay")
    return events


def load_ground_truth(fixture: Path) -> dict[str, dict]:
    """Chỉ gọi sau khi retrieval của mọi variant đã xong."""
    path = fixture / "evaluator" / "ground_truth.csv"
    expected = _manifest(fixture).get("ground_truth_sha256")
    if expected and sha256_file(path) != expected:
        raise ValueError("ground_truth.csv không khớp sha256 trong manifest")
    out = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            out[row["event_id"]] = {"label": int(row["label"]), "attack_cat": (row.get("attack_cat") or "").strip()}
    return out


GENERATION_PRIORITY = "Medium"  # app/backend/services/policy_engine.py, mode binary-review


def score_events(events: list[dict], adapter) -> tuple[list[tuple[str, dict]], dict]:
    """Chấm bằng model production. ``counts["score_by_event"]`` giữ score của event được flag (cho generation)."""
    flagged, errors, scores, score_by_event = [], Counter(), [], {}
    for event in events:
        features = event.get("features")
        check_features(features)
        result = adapter.predict(event)
        if result.get("status") != "success" or result.get("score") is None:
            errors[result.get("error_code") or "unknown"] += 1
            continue
        scores.append(float(result["score"]))
        if float(result["score"]) >= float(adapter.threshold):
            flagged.append((event["event_id"], dict(features)))
            score_by_event[event["event_id"]] = float(result["score"])
    counts = {"events": len(events), "scored": len(scores), "scoring_errors": sum(errors.values()),
              "scoring_error_codes": dict(errors), "flagged": len(flagged), "score_by_event": score_by_event}
    return flagged, counts


def run_retrieval(items: list[tuple[str, dict]], variant_ids: Iterable[str], index: retrievers.LabIndex,
                  quantiles: Mapping[str, Any], configs: Mapping[str, dict]) -> tuple[dict, dict]:
    """event_id chỉ làm khóa kết quả; profile/retrieve chỉ nhận features và profile."""
    results: dict[str, dict] = {v: {} for v in variant_ids}
    profiles = {}
    for event_id, features in items:
        started = time.perf_counter()
        prof = profile(features, quantiles)
        profile_ms = (time.perf_counter() - started) * 1000
        profiles[event_id] = prof
        for vid in variant_ids:
            try:
                out = retrievers.retrieve(features, prof, index, configs[vid], index=index)
                out["latency_ms"] = round(profile_ms + out["timings_ms"]["total"], 3)
            except Exception as exc:  # lỗi theo event vẫn giữ trong mẫu số
                out = {"error": type(exc).__name__, "slots": {s: [] for s in retrievers.SLOTS}, "flat": [],
                       "abstained": False, "abstain_score": None, "graph_added": {}}
            results[vid][event_id] = out
    return results, profiles


# --- chỉ số (sau khi đọc nhãn) ----------------------------------------------------------------
def _technique_ids(card: Mapping[str, Any]) -> set[str]:
    ids = set(card.get("tags", {}).get("techniques", []) or [])
    if card["card_id"].startswith("technique:"):
        ids.add(card["card_id"].split(":", 1)[1])
    return ids


def card_hits_category(card: Mapping[str, Any], category: str, mapped: Iterable[str]) -> bool:
    if category in (card.get("tags", {}).get("categories", []) or []) or card["card_id"] == "category:" + category:
        return True
    mapped = list(mapped)
    return any(t == m or t.startswith(m + ".") for t in _technique_ids(card) for m in mapped)


def partners(ids: list[str], labels: Mapping[str, dict]) -> dict[str, str]:
    attacks = [e for e in ids if labels[e]["label"] == 1]
    out = {}
    for eid in attacks:
        candidates = [c for c in attacks if labels[c]["attack_cat"] != labels[eid]["attack_cat"]]
        if candidates:
            out[eid] = min(candidates, key=lambda c: hashlib.sha256(f"{eid}|{c}".encode("utf-8")).hexdigest())
    return out


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _hit(result: Mapping[str, Any], category: str, index: retrievers.LabIndex) -> bool:
    mapped = index.category_map.get(category, [])
    return any(card_hits_category(index.by_id[c], category, mapped) for c in result["slots"]["technique"]
               if c in index.by_id)


def compute_metrics(results: Mapping[str, dict], ids: list[str], labels: Mapping[str, dict],
                    index: retrievers.LabIndex) -> dict:
    attacks = [e for e in ids if labels[e]["label"] == 1]
    normals = [e for e in ids if labels[e]["label"] == 0]
    eligible = [e for e in attacks if index.category_map.get(labels[e]["attack_cat"])]
    excluded = Counter(labels[e]["attack_cat"] for e in attacks if not index.category_map.get(labels[e]["attack_cat"]))
    hits = [e for e in eligible if _hit(results[e], labels[e]["attack_cat"], index)]
    per_cat = {}
    for cat in sorted({labels[e]["attack_cat"] for e in eligible}):
        n = [e for e in eligible if labels[e]["attack_cat"] == cat]
        h = [e for e in hits if labels[e]["attack_cat"] == cat]
        per_cat[cat] = {"hits": len(h), "n": len(n), "rate": _rate(len(h), len(n))}
    false_tech = [e for e in normals if results[e]["slots"]["technique"] and not results[e].get("abstained")]
    covered = [e for e in ids if all(results[e]["slots"][s] for s in retrievers.SLOTS)]
    pairs = partners(ids, labels)
    sims = [retrievers.jaccard(results[a]["flat"], results[b]["flat"]) for a, b in sorted(pairs.items())]
    lat = [results[e]["latency_ms"] for e in ids if "latency_ms" in results[e]]
    errors = Counter(results[e]["error"] for e in ids if "error" in results[e])
    abstained_attack = sum(1 for e in attacks if results[e].get("abstained"))
    abstained_normal = sum(1 for e in normals if results[e].get("abstained"))
    return {
        "n_flagged": len(ids), "n_attack": len(attacks), "n_normal": len(normals),
        "technique_hit": {"hits": len(hits), "n": len(eligible), "rate": _rate(len(hits), len(eligible))},
        "per_category_technique_hit": per_cat,
        "generic_excluded": {"count": sum(excluded.values()), "by_category": dict(sorted(excluded.items()))},
        "false_technique_rate": {"count": len(false_tech), "n": len(normals), "rate": _rate(len(false_tech), len(normals))},
        "slot_coverage": {"count": len(covered), "n": len(ids), "rate": _rate(len(covered), len(ids))},
        "sensitivity": {"mean_jaccard": round(float(np.mean(sims)), 4) if sims else None, "pairs": len(sims)},
        "latency_ms": {"p50": round(float(np.percentile(lat, 50)), 3) if lat else None,
                       "p95": round(float(np.percentile(lat, 95)), 3) if lat else None,
                       "max": round(float(max(lat)), 3) if lat else None, "n": len(lat)},
        "abstained": {"attack": abstained_attack, "normal": abstained_normal},
        "errors": {"count": sum(errors.values()), "by_type": dict(errors)},
    }


def choose_threshold(ungated: Mapping[str, dict], dev_ids: list[str], labels: Mapping[str, dict],
                     index: retrievers.LabIndex, rule: Mapping[str, Any]) -> dict:
    """Luật abstention_threshold_rule của protocol trên kết quả V5 chưa gate (bằng V4)."""
    tolerance = float(rule.get("tolerance_points", 2.0)) / 100
    base = compute_metrics(ungated, dev_ids, labels, index)
    base_hit = base["technique_hit"]["rate"]
    scores = sorted({r["abstain_score"] for e, r in ungated.items() if e in dev_ids and r.get("abstain_score") is not None})
    table = []
    best = {"threshold": None, "hit": base_hit, "normal_abstain_rate": 0.0}
    normals = [e for e in dev_ids if labels[e]["label"] == 0]
    for t in scores:
        gated = {e: retrievers.apply_abstention(ungated[e], t) for e in dev_ids}
        m = compute_metrics(gated, dev_ids, labels, index)
        hit = m["technique_hit"]["rate"]
        abstain_rate = (m["abstained"]["normal"] / len(normals)) if normals else 0.0
        ok = base_hit is None or (hit is not None and hit >= base_hit - tolerance - 1e-12)
        table.append({"threshold": t, "technique_hit": hit, "normal_abstain_rate": round(abstain_rate, 4), "ok": ok})
        # Duyệt ngưỡng tăng dần; chỉ thay khi tốt hơn hẳn nên hòa giữ ngưỡng thấp nhất.
        if ok and abstain_rate > best["normal_abstain_rate"] + 1e-12:
            best = {"threshold": t, "hit": hit, "normal_abstain_rate": round(abstain_rate, 4)}
    return {"chosen": best, "dev_base_technique_hit": base_hit, "candidates": len(scores), "table": table}


def verdict(child: Mapping[str, Any] | None, parent: Mapping[str, Any] | None, rule: Mapping[str, Any]) -> dict:
    if not child or not parent:
        return {"verdict": rule["verdict_not_run"], "reason": "variant hoặc variant gốc chưa chạy"}

    def rate(m, key):
        return m[key]["rate"]

    ch, ph = rate(child, "technique_hit"), rate(parent, "technique_hit")
    d_hit = None if ch is None or ph is None else round((ch - ph) * 100, 2)
    cs, ps = child["sensitivity"]["mean_jaccard"], parent["sensitivity"]["mean_jaccard"]
    d_sens = None if cs is None or ps is None else round(ps - cs, 4)
    cf, pf = rate(child, "false_technique_rate"), rate(parent, "false_technique_rate")
    d_ftr = None if cf is None or pf is None else round((cf - pf) * 100, 2)
    p95 = child["latency_ms"]["p95"]
    # Nhánh cho kỹ thuật từ chối (CRAG): giảm gắn kỹ thuật sai mà không mất hit đáng kể.
    safer = (d_ftr is not None and d_ftr <= -rule.get("false_technique_drop_points", float("inf"))
             and d_hit is not None and d_hit >= -rule.get("max_technique_hit_loss_points", 0.0))
    gain = (d_hit is not None and d_hit >= rule["technique_hit_gain_points"]) or \
           (d_sens is not None and d_sens >= rule["sensitivity_drop"] - 1e-12) or safer
    ftr_ok = d_ftr is None or d_ftr <= rule["max_false_technique_worsening_points"]
    latency_ok = p95 is not None and p95 <= rule["max_p95_latency_ms"]
    adopt = bool(gain and ftr_ok and latency_ok)
    return {"verdict": rule["verdict_yes"] if adopt else rule["verdict_no"], "delta_technique_hit_points": d_hit,
            "delta_sensitivity_drop": d_sens, "delta_false_technique_points": d_ftr, "p95_latency_ms": p95,
            "gain": bool(gain), "safer_abstention": bool(safer), "false_technique_ok": bool(ftr_ok), "latency_ok": bool(latency_ok)}


# --- ghi báo cáo ------------------------------------------------------------------------------
def _fmt(value, pct=False):
    if value is None:
        return "-"
    return f"{value * 100:.1f}%" if pct else f"{value}"


def write_summary(report: dict, path: Path) -> None:
    lines = [f"# RAG lab: so sánh variant retrieval ({report['protocol']['protocol_id']})", ""]
    c = report["counts"]
    lines += [f"- Commit: `{report['git_commit']}`; KB `{report['kb']['kb_version']}` ({report['kb']['cards']} card, "
              f"sha256 `{report['kb']['sha256'][:12]}`); model `{report['model']['model_version']}` ngưỡng "
              f"{report['model']['threshold']}.",
              f"- Event: {c['events']}, chấm được {c['scored']}, lỗi chấm {c['scoring_errors']}, được flag {c['flagged']} "
              f"(dev {c['flagged_by_split']['dev']}, held-out {c['flagged_by_split']['held_out']}).",
              f"- Ngưỡng abstention (chọn trên dev): {report['abstention']['chosen']['threshold']}.", ""]
    lines += ["## Kết quả held-out theo variant", "",
              "| Variant | Kỹ thuật | technique_hit | false_technique_rate | slot_coverage | sensitivity | p50/p95 ms | lỗi | technique_hit dev |",
              "|---|---|---|---|---|---|---|---|---|"]
    for vid, v in report["variants"].items():
        if v["status"] != "ok":
            lines.append(f"| {vid} | {v['technique']} | {v['status']}: {v.get('reason', '')} | | | | | | |")
            continue
        h, d = v["metrics"]["held_out"], v["metrics"]["dev"]
        lines.append(
            f"| {vid} | {v['technique']} | {_fmt(h['technique_hit']['rate'], True)} ({h['technique_hit']['hits']}/{h['technique_hit']['n']}) "
            f"| {_fmt(h['false_technique_rate']['rate'], True)} ({h['false_technique_rate']['count']}/{h['false_technique_rate']['n']}) "
            f"| {_fmt(h['slot_coverage']['rate'], True)} | {_fmt(h['sensitivity']['mean_jaccard'])} "
            f"| {_fmt(h['latency_ms']['p50'])}/{_fmt(h['latency_ms']['p95'])} | {h['errors']['count']} "
            f"| {_fmt(d['technique_hit']['rate'], True)} |")
    lines += ["", "## Verdict theo kỹ thuật (luật khai báo trước, held-out)", "",
              "| Variant | So với | Δ technique_hit (điểm) | Δ sensitivity (giảm) | Δ false_technique (điểm) | p95 ms | Kết luận |",
              "|---|---|---|---|---|---|---|"]
    for vid, v in report["verdicts"].items():
        lines.append(f"| {vid} | {v['extends']} | {_fmt(v.get('delta_technique_hit_points'))} | "
                     f"{_fmt(v.get('delta_sensitivity_drop'))} | {_fmt(v.get('delta_false_technique_points'))} | "
                     f"{_fmt(v.get('p95_latency_ms'))} | {v['verdict']} |")
    ok = [vid for vid, v in report["variants"].items() if v["status"] == "ok"]
    cats = sorted({cat for vid in ok for cat in report["variants"][vid]["metrics"]["held_out"]["per_category_technique_hit"]})
    lines += ["", "## technique_hit held-out theo category", "", "| Category | n | " + " | ".join(ok) + " |",
              "|---|---|" + "---|" * len(ok)]
    for cat in cats:
        n = next((report["variants"][vid]["metrics"]["held_out"]["per_category_technique_hit"][cat]["n"] for vid in ok
                  if cat in report["variants"][vid]["metrics"]["held_out"]["per_category_technique_hit"]), 0)
        row = []
        for vid in ok:
            item = report["variants"][vid]["metrics"]["held_out"]["per_category_technique_hit"].get(cat)
            row.append(f"{item['hits']}/{item['n']}" if item else "-")
        lines.append(f"| {cat} | {n} | " + " | ".join(row) + " |")
    if ok:
        ex = report["variants"][ok[0]]["metrics"]["held_out"]["generic_excluded"]
        lines += ["", f"Attack held-out loại khỏi mẫu số technique_hit (category map rỗng/không có): {ex['count']} "
                      f"{json.dumps(ex['by_category'], ensure_ascii=False)}."]
    lines += ["", "## Giới hạn", ""] + [f"- {item}" for item in report["protocol"]["limits"]]
    lines += ["- Số đo mô tả trên một fixture nhỏ; mẫu số theo category nhỏ, không có khoảng tin cậy.", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def _git_commit() -> str:
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"]
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:
        return "unknown"


def _make_dense(selected, configs, embedder, reranker, statuses):
    needs_dense = any(configs[v].get("dense") for v in selected)
    needs_rerank = any(configs[v].get("rerank") for v in selected)
    if needs_dense and embedder is None:
        try:
            embedder = retrievers.FastEmbedEmbedder()
        except Exception as exc:
            for v in selected:
                if configs[v].get("dense"):
                    statuses[v] = ("error", "không tạo được embedder: " + type(exc).__name__)
    if needs_rerank and reranker is None:
        try:
            reranker = retrievers.FastEmbedReranker()
        except Exception as exc:
            for v in selected:
                if configs[v].get("rerank"):
                    statuses[v] = ("error", "không tạo được reranker: " + type(exc).__name__)
    return embedder, reranker


def run(kb: Mapping[str, Any], fixture: Path, output_dir: Path, variant_ids: list[str], *, adapter=None,
        embedder=None, reranker=None, protocol_path: Path = DEFAULT_PROTOCOL,
        quantiles_path: Path = DEFAULT_QUANTILES, bundle_dir: Path | None = None, kb_sha256: str | None = None,
        label_loader=load_ground_truth) -> dict:
    fixture, output_dir = Path(fixture), Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    protocol = json.loads(Path(protocol_path).read_text(encoding="utf-8"))
    if protocol.get("status") != "declared_before_run":
        raise ValueError("Protocol phải ở trạng thái declared_before_run")
    quantiles = json.loads(Path(quantiles_path).read_text(encoding="utf-8"))
    for vid in variant_ids:
        variant_defs.get(vid)
    configs = {vid: variant_defs.get(vid) for vid in variant_defs.VARIANTS}
    statuses: dict[str, tuple[str, str]] = {}
    for vid in variant_ids:
        if configs[vid].get("declared_only"):
            loader = variant_defs.load_tier2_category_hint()
            if loader is None:
                statuses[vid] = ("not_run", "chưa có bundle Tier-2 trên main, loader không chạy được")
    runnable = [v for v in variant_ids if v not in statuses]
    # V6 cần V5 chưa gate để chọn ngưỡng abstention; chạy thêm nhưng chỉ báo nếu được yêu cầu.
    internal = list(runnable)
    if any(configs[v].get("abstain") for v in runnable) and "V5" not in internal:
        internal.append("V5")

    if adapter is None:
        from ml.adapter import PredictionAdapter
        adapter = PredictionAdapter(bundle_dir=bundle_dir or ROOT / "ml" / "bundle")
    if getattr(adapter, "threshold", None) is None:
        raise RuntimeError("Bundle chưa có ngưỡng production")

    # Pha 1: replay không nhãn, chấm score, giữ alert.
    events = load_replay(fixture)
    flagged, counts = score_events(events, adapter)
    score_by_event = counts.pop("score_by_event")

    # Pha 2: retrieval cho mọi variant chạy được.
    embedder, reranker = _make_dense(internal, configs, embedder, reranker, statuses)
    internal = [v for v in internal if v not in statuses]
    index = retrievers.LabIndex(kb, embedder=embedder, reranker=reranker)
    if any(configs[v].get("dense") for v in internal):
        index.embeddings()
    if any(configs[v].get("rerank") for v in internal) and reranker is not None:
        reranker.score("warm up", ["warm up"])
    started = time.perf_counter()
    results, profiles = run_retrieval(flagged, internal, index, quantiles, configs)
    retrieval_s = round(time.perf_counter() - started, 3)

    # Pha 3: nhãn chỉ đọc từ đây.
    labels = label_loader(fixture)
    missing = [e for e, _ in flagged if e not in labels]
    if missing:
        raise ValueError(f"{len(missing)} event được flag thiếu ground truth")
    ids_by_split = {s: [e for e, _ in flagged if split_of(e) == s] for s in SPLITS}
    counts["flagged_by_split"] = {s: len(v) for s, v in ids_by_split.items()}
    counts["flagged_attack_by_split"] = {s: sum(labels[e]["label"] for e in v) for s, v in ids_by_split.items()}

    rule = protocol["abstention_threshold_rule"]
    abstention = {"chosen": {"threshold": None}, "note": "Không có variant abstention được chạy"}
    if "V5" in internal:
        abstention = choose_threshold(results["V5"], ids_by_split["dev"], labels, index,
                                      rule)
        threshold = abstention["chosen"]["threshold"]
        for vid in internal:
            if configs[vid].get("abstain"):
                results[vid] = {e: (r if "error" in r else {**retrievers.apply_abstention(r, threshold),
                                                            "latency_ms": r["latency_ms"],
                                                            "timings_ms": r["timings_ms"]})
                                for e, r in results[vid].items()}

    report_variants = {}
    for vid in variant_ids:
        cfg = configs[vid]
        entry = {"technique": cfg["technique"], "extends": cfg["extends"], "paper": cfg["paper"],
                 "config": {k: v for k, v in cfg.items() if k not in {"paper", "note", "technique"}}}
        if vid in statuses:
            entry.update(status=statuses[vid][0], reason=statuses[vid][1])
        else:
            entry["status"] = "ok"
            if cfg.get("abstain"):
                entry["config"]["abstain_threshold"] = abstention["chosen"]["threshold"]
            entry["metrics"] = {s: compute_metrics(results[vid], ids_by_split[s], labels, index) for s in SPLITS}
        report_variants[vid] = entry

    adoption = protocol["adoption_rule"]
    verdicts = {}
    for vid in variant_ids:
        parent = configs[vid]["extends"]
        if parent is None:
            continue
        child_m = report_variants[vid].get("metrics", {}).get("held_out")
        parent_m = report_variants.get(parent, {}).get("metrics", {}).get("held_out")
        verdicts[vid] = {"extends": parent, "technique": configs[vid]["technique"], **verdict(child_m, parent_m, adoption)}

    report = {
        "report_version": "rag-lab-report-v1",
        "git_commit": _git_commit(),
        "protocol": {**protocol, "sha256": sha256_file(Path(protocol_path))},
        "kb": {"kb_version": kb.get("kb_version"), "sha256": kb_sha256 or "in-memory",
               "cards": len(kb["cards"]), "by_kind": dict(Counter(c["kind"] for c in kb["cards"])),
               "graph_edges": len(kb.get("graph", {}).get("edges", [])),
               "category_map": kb.get("category_map", {})},
        "fixture": {"path": fixture.as_posix() if not fixture.is_absolute() else fixture.name,
                    "manifest": {k: _manifest(fixture).get(k) for k in ("replay_sha256", "ground_truth_sha256", "run_id")}},
        "model": {"model_version": getattr(adapter, "model_version", "unknown"), "threshold": adapter.threshold,
                  "threshold_source": getattr(adapter, "threshold_source", "unknown")},
        "dense": {"embedder": getattr(embedder, "model_name", type(embedder).__name__ if embedder else None),
                  "reranker": getattr(reranker, "model_name", type(reranker).__name__ if reranker else None)},
        "environment": {"python": platform.python_version(), "platform": platform.system(),
                        "ci": bool(os.environ.get("GITHUB_ACTIONS"))},
        "index_build_ms": index.build_ms,
        "retrieval_wall_s": retrieval_s,
        "counts": counts,
        "split_rule": protocol["split"]["rule"],
        "abstention": abstention,
        "variants": report_variants,
        "verdicts": verdicts,
    }
    (output_dir / "rag-lab-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                    encoding="utf-8")
    with (output_dir / "retrievals.jsonl").open("w", encoding="utf-8") as stream:
        for vid in variant_ids:
            if vid not in results:
                continue
            for event_id, _ in flagged:
                r = results[vid][event_id]
                stream.write(json.dumps({"variant": vid, "event_id": event_id, "split": split_of(event_id),
                                         "slots": r["slots"], "abstained": r.get("abstained", False),
                                         "abstain_score": r.get("abstain_score"), "error": r.get("error"),
                                         "latency_ms": r.get("latency_ms"),
                                         "observations": [o["name"] for o in profiles[event_id]["observations"]]},
                                        ensure_ascii=False) + "\n")
    # Đầu vào cho llm.lab.generation: không nhãn. Priority theo policy binary-review của sản phẩm
    # (flag -> Medium), giống cấu hình chạy online.
    generation_input = []
    for event_id, features in flagged:
        generation_input.append({
            "event_id": event_id, "features": features,
            "prediction": {"status": "success", "binary_prediction": 1, "score": score_by_event[event_id]},
            "priority": GENERATION_PRIORITY, "profile": profiles[event_id],
            "variants": {vid: {"slots": results[vid][event_id]["slots"],
                               "abstained": results[vid][event_id].get("abstained", False)}
                         for vid in variant_ids if vid in results}})
    (output_dir / "generation-input.json").write_text(
        json.dumps({"policy": "binary-review-v1-dev", "events": generation_input}, ensure_ascii=False) + "\n",
        encoding="utf-8")
    write_summary(report, output_dir / "summary.md")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kb", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--variants", default=",".join(variant_defs.DEFAULT_ORDER))
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL)
    parser.add_argument("--quantiles", type=Path, default=DEFAULT_QUANTILES)
    parser.add_argument("--bundle-dir", type=Path, default=ROOT / "ml" / "bundle")
    args = parser.parse_args(argv)
    kb = json.loads(args.kb.read_text(encoding="utf-8"))
    variant_ids = [v.strip() for v in args.variants.split(",") if v.strip()]
    report = run(kb, args.fixture, args.output_dir, variant_ids, protocol_path=args.protocol,
                 quantiles_path=args.quantiles, bundle_dir=args.bundle_dir, kb_sha256=sha256_file(args.kb))
    failed = [v for v, e in report["variants"].items()
              if e["status"] == "error" or (e["status"] == "ok" and any(m["errors"]["count"] for m in e["metrics"].values()))]
    print(f"Đã ghi {args.output_dir}; variant lỗi: {failed or 'không'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
