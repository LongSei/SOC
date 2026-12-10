"""Chạy so sánh variant retrieval của RAG lab trên fixture replay có nhãn (chỉ chạy trong CI).

    python -m llm.lab.evaluate --kb kb.json --fixture data/fixtures/unsw-v2-demo-val --output-dir OUT \\
        [--protocol llm/lab/protocol.v2.json] [--variants R0,R1,...]

Mặc định chạy ``variant_order`` của protocol (v1: V0..V7). Protocol v2 thêm chỉ số ``specific_hit``, mốc tham chiếu
(câu trả lời cố định, trần theo profile, vector feature trùng giữa các nhóm), ngưỡng abstention riêng từng variant và
luật đề xuất so với cả variant gốc lẫn R0.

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
import itertools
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
                  quantiles: Mapping[str, Any], configs: Mapping[str, dict], *,
                  with_tail_rarity: bool = False) -> tuple[dict, dict]:
    """event_id chỉ làm khóa kết quả; profile/retrieve chỉ nhận features và profile.

    ``with_tail_rarity`` (protocol v4) chỉ thêm khóa ``tail_rarity`` vào feature lệch của profile."""
    results: dict[str, dict] = {v: {} for v in variant_ids}
    profiles = {}
    for event_id, features in items:
        started = time.perf_counter()
        prof = profile(features, quantiles, with_tail_rarity=True) if with_tail_rarity else profile(features, quantiles)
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


def implied_categories(card: Mapping[str, Any], index: retrievers.LabIndex) -> set[str]:
    """Category mà một card ngụ ý (protocol v2). Card ``category:X`` chỉ ngụ ý X; card khác ngụ ý mọi category có
    mapping khác rỗng mà card trúng theo ``card_hits_category``."""
    if card["card_id"].startswith("category:"):
        return {card["card_id"].split(":", 1)[1]}
    return {cat for cat, mapped in index.category_map.items() if mapped and card_hits_category(card, cat, mapped)}


def slot_categories(card_ids: Iterable[str], index: retrievers.LabIndex) -> set[str]:
    out: set[str] = set()
    for card_id in card_ids:
        if card_id in index.by_id:
            out |= implied_categories(index.by_id[card_id], index)
    return out


def specific_credit(implied: set[str], category: str) -> float:
    """1/|tập category ngụ ý| nếu category thật nằm trong tập, ngược lại 0. Ô trả lời rộng bị chia điểm."""
    return 1.0 / len(implied) if category in implied else 0.0


def profile_key(prof: Mapping[str, Any]) -> tuple:
    return (tuple(sorted(o["name"] for o in prof.get("observations", []))),
            tuple((d["feature"], d["band"]) for d in prof.get("deviating_features", [])))


def reference_ceilings(ids: list[str], labels: Mapping[str, dict], index: retrievers.LabIndex,
                       profiles: Mapping[str, Mapping[str, Any]], per_slot: int = 2) -> dict:
    """Mốc tham chiếu cho specific_hit (dùng nhãn, chỉ để đọc kết quả, không phải hệ thống).

    - constant: điểm tốt nhất của một ô technique CỐ ĐỊNH (1..per_slot card technique/category) cho mọi event.
    - profile_oracle: với mỗi nhóm event có profile giống hệt, chọn ô cố định tốt nhất cho nhóm. Mọi variant chỉ
      nhìn profile (R1-R7) không thể vượt mức này với ô per_slot card.
    """
    eligible = [e for e in ids if labels[e]["label"] == 1 and index.category_map.get(labels[e]["attack_cat"])]
    if not eligible:
        return {"n": 0, "constant": None, "profile_oracle": None, "profile_groups": 0}
    cards = sorted(c for c in index.ids if index.by_id[c]["kind"] in ("technique", "category"))
    implied = {c: implied_categories(index.by_id[c], index) for c in cards}
    answers = []
    for size in range(1, per_slot + 1):
        for combo in itertools.combinations(cards, size):
            answers.append((combo, set().union(*(implied[c] for c in combo))))

    def best(events):
        top, choice = -1.0, None
        for combo, cats in answers:
            value = sum(specific_credit(cats, labels[e]["attack_cat"]) for e in events)
            if value > top + 1e-12:
                top, choice = value, combo
        return top, choice

    constant_total, constant_choice = best(eligible)
    groups: dict[tuple, list[str]] = {}
    for e in eligible:
        groups.setdefault(profile_key(profiles[e]), []).append(e)
    oracle_total = sum(best(events)[0] for events in groups.values())
    n = len(eligible)
    return {"n": n, "constant": round(constant_total / n, 4), "constant_answer": list(constant_choice),
            "profile_oracle": round(oracle_total / n, 4), "profile_groups": len(groups)}


def feature_conflicts(items: list[tuple[str, dict]], labels: Mapping[str, dict],
                      index: retrievers.LabIndex) -> dict:
    """Attack được tính điểm có vector feature GIỐNG HỆT một event được flag thuộc nhóm khác (kể cả Normal/Generic).

    Với các event này không hàm nào của features (retrieval, profile hay model) phân biệt được category.
    """
    def cat(e):
        return labels[e]["attack_cat"] if labels[e]["label"] == 1 else "Normal"

    by_vector: dict[str, set[str]] = {}
    keys = {}
    for event_id, features in items:
        key = json.dumps(features, sort_keys=True, default=str)
        keys[event_id] = key
        by_vector.setdefault(key, set()).add(cat(event_id))
    eligible = [e for e, _ in items if labels[e]["label"] == 1 and index.category_map.get(labels[e]["attack_cat"])]
    conflicted = [e for e in eligible if len(by_vector[keys[e]]) > 1]
    return {"eligible_attacks": len(eligible), "identical_vector_other_category": len(conflicted),
            "rate": _rate(len(conflicted), len(eligible)),
            "by_category": dict(sorted(Counter(labels[e]["attack_cat"] for e in conflicted).items()))}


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
    credit = {e: (0.0 if results[e].get("abstained") else
                  specific_credit(slot_categories(results[e]["slots"]["technique"], index), labels[e]["attack_cat"]))
              for e in eligible}
    per_cat, per_cat_specific = {}, {}
    for cat in sorted({labels[e]["attack_cat"] for e in eligible}):
        n = [e for e in eligible if labels[e]["attack_cat"] == cat]
        h = [e for e in hits if labels[e]["attack_cat"] == cat]
        per_cat[cat] = {"hits": len(h), "n": len(n), "rate": _rate(len(h), len(n))}
        total = sum(credit[e] for e in n)
        per_cat_specific[cat] = {"credit": round(total, 4), "n": len(n), "rate": round(total / len(n), 4)}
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
        "specific_hit": {"credit": round(sum(credit.values()), 4), "n": len(eligible),
                         "rate": round(sum(credit.values()) / len(eligible), 4) if eligible else None},
        "per_category_specific_hit": per_cat_specific,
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


# --- protocol v3: căn cứ, độ phủ, bước xử lý (không dùng category) ---------------------------------------------
FEATURE_FACTS = 3
RESPONSE_PHASE = "detection_analysis"


def _observation_neighbors(index: retrievers.LabIndex) -> dict[str, set[str]]:
    """observation -> card giải thích nó: card gắn tag observation, card feature evidence_for, card technique suggests."""
    if getattr(index, "_obs_neighbors", None) is None:
        out: dict[str, set[str]] = {}
        for card in index.cards:
            for name in card.get("tags", {}).get("observations", []) or []:
                out.setdefault(name, set()).add(card["card_id"])
        for edge in index.kb.get("graph", {}).get("edges", []):
            src, dst, rel = edge.get("src", ""), edge.get("dst", ""), edge.get("rel", "")
            if rel == "evidence_for" and dst.startswith("observation:") and src in index.by_id:
                out.setdefault(dst.split(":", 1)[1], set()).add(src)
            if rel == "suggests" and src.startswith("observation:") and dst in index.by_id:
                out.setdefault(src.split(":", 1)[1], set()).add(dst)
        index._obs_neighbors = out
    return index._obs_neighbors


def grounding_event(result: Mapping[str, Any], prof: Mapping[str, Any], index: retrievers.LabIndex) -> dict:
    """Số đếm theo event cho protocol v3; chỉ dùng kết quả retrieval, profile và KB."""
    context = set(result.get("flat") or [c for s in retrievers.SLOTS for c in result["slots"][s]])
    facts = [d["feature"] for d in prof.get("deviating_features", []) if "feature:" + d["feature"] in index.by_id]
    facts = facts[:FEATURE_FACTS]
    neighbors = _observation_neighbors(index)
    observations = [o["name"] for o in prof.get("observations", [])]
    supported = retrievers.supported_technique_ids(prof, index)
    technique = [c for c in result["slots"]["technique"] if c in index.by_id]
    unsupported = [c for c in technique if not retrievers.is_supported_card(c, supported, index)]
    response = [index.by_id[c] for c in result["slots"]["response"] if c in index.by_id]
    return {
        "feature_facts": len(facts),
        "feature_covered": sum(1 for f in facts if "feature:" + f in context),
        "observations": len(observations),
        "observations_covered": sum(1 for o in observations if neighbors.get(o, set()) & context),
        "technique_cards": len(technique),
        "unsupported_cards": len(unsupported),
        "technique_eligible": bool(supported),
        "supported_present": any(retrievers.is_supported_card(c, supported, index) for c in technique),
        "response_detection_analysis": any(c["kind"] == "playbook" and RESPONSE_PHASE in c.get("tags", {}).get("phases", [])
                                           for c in response),
        "error": "error" in result,
    }


def compute_grounding(results: Mapping[str, dict], ids: list[str], profiles: Mapping[str, Mapping[str, Any]],
                      index: retrievers.LabIndex) -> dict:
    rows = [grounding_event(results[e], profiles[e], index) for e in ids]

    def ratio(num_key, den_key):
        num, den = sum(r[num_key] for r in rows), sum(r[den_key] for r in rows)
        return {"count": num, "n": den, "rate": _rate(num, den)}

    eligible = [r for r in rows if r["technique_eligible"]]
    with_unsupported = sum(1 for r in rows if r["unsupported_cards"])
    resp = sum(1 for r in rows if r["response_detection_analysis"])
    return {
        "feature_coverage": ratio("feature_covered", "feature_facts"),
        "observation_coverage": ratio("observations_covered", "observations"),
        "unsupported_technique_rate": ratio("unsupported_cards", "technique_cards"),
        "events_with_unsupported_technique": {"count": with_unsupported, "n": len(rows),
                                              "rate": _rate(with_unsupported, len(rows))},
        "supported_technique_recall": {"count": sum(1 for r in eligible if r["supported_present"]),
                                       "n": len(eligible),
                                       "rate": _rate(sum(1 for r in eligible if r["supported_present"]), len(eligible))},
        "response_detection_analysis": {"count": resp, "n": len(rows), "rate": _rate(resp, len(rows))},
        "technique_empty": sum(1 for r in rows if r["technique_cards"] == 0),
        "errors": sum(1 for r in rows if r["error"]),
    }


def choose_threshold_grounding(ungated: Mapping[str, dict], dev_ids: list[str],
                               profiles: Mapping[str, Mapping[str, Any]], index: retrievers.LabIndex,
                               rule: Mapping[str, Any]) -> dict:
    """Luật abstention v3, không dùng nhãn: tối thiểu unsupported_technique_rate trên dev với điều kiện
    supported_technique_recall dev không giảm quá tolerance; hòa giữ ngưỡng thấp nhất."""
    tolerance = float(rule.get("tolerance_points", 2.0)) / 100
    base = compute_grounding(ungated, dev_ids, profiles, index)
    base_recall = base["supported_technique_recall"]["rate"]
    base_unsup = base["unsupported_technique_rate"]["rate"]
    scores = sorted({r["abstain_score"] for e, r in ungated.items() if e in dev_ids and r.get("abstain_score") is not None})
    best = {"threshold": None, "unsupported": base_unsup, "recall": base_recall}
    table = []
    for t in scores:
        gated = {e: retrievers.apply_abstention(ungated[e], t) for e in dev_ids}
        g = compute_grounding(gated, dev_ids, profiles, index)
        unsup, recall = g["unsupported_technique_rate"]["rate"], g["supported_technique_recall"]["rate"]
        ok = base_recall is None or (recall is not None and recall >= base_recall - tolerance - 1e-12)
        table.append({"threshold": t, "unsupported_technique_rate": unsup, "supported_technique_recall": recall, "ok": ok})
        current = 1.0 if best["unsupported"] is None else best["unsupported"]
        value = 0.0 if unsup is None else unsup  # mọi ô technique rỗng: không còn card không căn cứ
        if ok and value < current - 1e-12:
            best = {"threshold": t, "unsupported": unsup, "recall": recall}
    return {"chosen": best, "metric": "supported_technique_recall", "dev_base": {"unsupported": base_unsup,
            "recall": base_recall}, "candidates": len(scores), "table": table}


def choose_threshold(ungated: Mapping[str, dict], dev_ids: list[str], labels: Mapping[str, dict],
                     index: retrievers.LabIndex, rule: Mapping[str, Any]) -> dict:
    """Luật abstention_threshold_rule của protocol trên kết quả chưa gate của variant abstention.

    v1: kết quả V5 chưa gate (bằng V4), chỉ số technique_hit. v2: ``rule["metric"]`` (specific_hit), chọn riêng
    cho từng variant abstention trên kết quả chưa gate của chính nó.
    """
    tolerance = float(rule.get("tolerance_points", 2.0)) / 100
    metric = rule.get("metric", "technique_hit")
    base = compute_metrics(ungated, dev_ids, labels, index)
    base_hit = base[metric]["rate"]
    scores = sorted({r["abstain_score"] for e, r in ungated.items() if e in dev_ids and r.get("abstain_score") is not None})
    table = []
    best = {"threshold": None, "hit": base_hit, "normal_abstain_rate": 0.0}
    normals = [e for e in dev_ids if labels[e]["label"] == 0]
    for t in scores:
        gated = {e: retrievers.apply_abstention(ungated[e], t) for e in dev_ids}
        m = compute_metrics(gated, dev_ids, labels, index)
        hit = m[metric]["rate"]
        abstain_rate = (m["abstained"]["normal"] / len(normals)) if normals else 0.0
        ok = base_hit is None or (hit is not None and hit >= base_hit - tolerance - 1e-12)
        table.append({"threshold": t, "technique_hit": hit, "normal_abstain_rate": round(abstain_rate, 4), "ok": ok})
        # Duyệt ngưỡng tăng dần; chỉ thay khi tốt hơn hẳn nên hòa giữ ngưỡng thấp nhất.
        if ok and abstain_rate > best["normal_abstain_rate"] + 1e-12:
            best = {"threshold": t, "hit": hit, "normal_abstain_rate": round(abstain_rate, 4)}
    return {"chosen": best, "metric": metric, "dev_base_technique_hit": base_hit, "candidates": len(scores),
            "table": table}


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


def verdict_v2(child: Mapping[str, Any] | None, parent: Mapping[str, Any] | None,
               baseline: Mapping[str, Any] | None, rule: Mapping[str, Any],
               reference: Mapping[str, Any] | None = None) -> dict:
    """Luật adoption_rule của protocol v2: specific_hit so với variant gốc VÀ không kém R0 quá 2 điểm."""
    if not child or not parent or not baseline:
        return {"verdict": rule["verdict_not_run"], "reason": "variant, variant gốc hoặc R0 chưa chạy"}

    def pts(a, b):
        return None if a is None or b is None else round((a - b) * 100, 2)

    cs = child["specific_hit"]["rate"]
    d_spec = pts(cs, parent["specific_hit"]["rate"])
    d_spec_base = pts(cs, baseline["specific_hit"]["rate"])
    d_ftr = pts(child["false_technique_rate"]["rate"], parent["false_technique_rate"]["rate"])
    p95 = child["latency_ms"]["p95"]
    safer = (d_ftr is not None and d_ftr <= -rule["false_technique_drop_points"]
             and d_spec is not None and d_spec >= -rule["max_specific_hit_loss_points"])
    gain = (d_spec is not None and d_spec >= rule["specific_hit_gain_points"]) or safer
    ftr_ok = d_ftr is None or d_ftr <= rule["max_false_technique_worsening_points"]
    base_ok = d_spec_base is None or d_spec_base >= -rule["max_specific_hit_loss_vs_baseline_points"]
    latency_ok = p95 is not None and p95 <= rule["max_p95_latency_ms"]
    adopt = bool(gain and ftr_ok and base_ok and latency_ok)
    out = {"verdict": rule["verdict_yes"] if adopt else rule["verdict_no"],
           "delta_specific_hit_points": d_spec, "delta_specific_hit_vs_baseline_points": d_spec_base,
           "delta_false_technique_points": d_ftr, "p95_latency_ms": p95, "gain": bool(gain),
           "safer_abstention": bool(safer), "false_technique_ok": bool(ftr_ok), "baseline_ok": bool(base_ok),
           "latency_ok": bool(latency_ok)}
    if reference and reference.get("constant") is not None and cs is not None:
        out["beats_constant_answer"] = cs > reference["constant"]
        out["share_of_profile_oracle"] = round(cs / reference["profile_oracle"], 4) if reference["profile_oracle"] else None
    return out


def verdict_v3(child: Mapping[str, Any] | None, parent: Mapping[str, Any] | None,
               baseline: Mapping[str, Any] | None, rule: Mapping[str, Any]) -> dict:
    """Luật adoption_rule protocol v3 trên ``grounding`` (held-out) + false_technique_rate (nhãn, chỉ làm chặn)."""
    if not child or not parent or not baseline:
        return {"verdict": rule["verdict_not_run"], "reason": "variant, variant gốc hoặc R0 chưa chạy"}

    def rate(m, key):
        return m["grounding"][key]["rate"] if key != "false_technique_rate" else m[key]["rate"]

    def pts(a, b, key):
        x, y = rate(a, key), rate(b, key)
        return None if x is None or y is None else round((x - y) * 100, 2)

    keys = ("unsupported_technique_rate", "supported_technique_recall", "feature_coverage", "observation_coverage",
            "response_detection_analysis", "false_technique_rate")
    d = {k: pts(child, parent, k) for k in keys}
    d_base = {k: pts(child, baseline, k) for k in ("unsupported_technique_rate", "supported_technique_recall")}
    g, w = rule["gain_points"], rule["max_worsening_points"]
    lower_better = {"unsupported_technique_rate", "false_technique_rate"}
    gains = [k for k in keys[:5] if d[k] is not None and ((d[k] <= -g) if k in lower_better else (d[k] >= g))]
    worse = [k for k in keys if d[k] is not None and ((d[k] > w) if k in lower_better else (d[k] < -w))]
    worse_base = [k for k, v in d_base.items() if v is not None and
                  ((v > w) if k in lower_better else (v < -w))]
    p95 = child["latency_ms"]["p95"]
    latency_ok = p95 is not None and p95 <= rule["max_p95_latency_ms"]
    adopt = bool(gains and not worse and not worse_base and latency_ok)
    return {"verdict": rule["verdict_yes"] if adopt else rule["verdict_no"],
            "delta_points": d, "delta_vs_baseline_points": d_base, "gains": gains, "worse_vs_parent": worse,
            "worse_vs_baseline": worse_base, "p95_latency_ms": p95, "latency_ok": bool(latency_ok)}


# --- protocol v4: ô bằng chứng ---------------------------------------------------------------------------------
V4_WORSENING = ("unsupported_technique_rate", "supported_technique_recall", "feature_coverage", "observation_coverage",
                "response_detection_analysis", "false_technique_rate")
LOWER_BETTER = frozenset({"unsupported_technique_rate", "false_technique_rate"})
DEFAULT_SKIP_OBSERVATIONS = ("missing_ftp_http_fields",)


def card_words(index: retrievers.LabIndex) -> dict[str, int]:
    """Số token tách theo khoảng trắng của title + xuống dòng + text mỗi thẻ (protocol v4, context_words)."""
    if getattr(index, "_card_words", None) is None:
        index._card_words = {c["card_id"]: len((c["title"] + "\n" + c["text"]).split()) for c in index.cards}
    return index._card_words


def evidence_event(result: Mapping[str, Any], prof: Mapping[str, Any], index: retrievers.LabIndex,
                   skip: Iterable[str] = DEFAULT_SKIP_OBSERVATIONS) -> dict:
    """Số đếm theo event cho protocol v4; chỉ dùng kết quả retrieval, profile và KB (không nhãn)."""
    context = list(dict.fromkeys(result.get("flat") or [c for s in retrievers.SLOTS for c in result["slots"][s]]))
    in_context = set(context)
    pairs: dict[str, list[str]] = {}
    no_card: set[str] = set()
    for o in retrievers.evidence_observations(prof, skip):
        for feature in o.get("evidence", {}) or {}:
            if "feature:" + feature in index.by_id:
                pairs.setdefault(feature, []).append(o["name"])
            else:
                no_card.add(feature)
    covered = {f for f in pairs if "feature:" + f in in_context}
    by_obs: dict[str, list[int]] = {}
    for feature, names in pairs.items():
        for name in dict.fromkeys(names):
            item = by_obs.setdefault(name, [0, 0])
            item[0] += feature in covered
            item[1] += 1
    words = card_words(index)
    tail = sorted((d for d in prof.get("deviating_features", []) if "tail_rarity" in d),
                  key=lambda d: (-float(d["tail_rarity"]), d["feature"]))
    tail_facts = [d["feature"] for d in tail if "feature:" + d["feature"] in index.by_id][:FEATURE_FACTS]
    # Protocol v6 (chỉ số phụ): cùng 3 feature như feature_coverage v3, phủ nếu có thẻ của nó hoặc của feature đồng
    # nghĩa cùng chiều (retrievers.same_meaning).
    facts = [d["feature"] for d in prof.get("deviating_features", [])
             if "feature:" + d["feature"] in index.by_id][:FEATURE_FACTS]
    bands = retrievers.profile_bands(prof)
    context_features = [c.split(":", 1)[1] for c in context if c.startswith("feature:")]
    same_covered = sum(1 for f in facts if "feature:" + f in in_context
                       or any(retrievers.same_meaning(f, g, bands) for g in context_features))
    return {
        "same_meaning_facts": len(facts),
        "same_meaning_covered": same_covered,
        "reserved_slot": result.get("reserved_slot"),
        "evidence_pairs": len(pairs),
        "evidence_covered": len(covered),
        "evidence_no_card": len(no_card),
        "by_observation": by_obs,
        "context_words": sum(words.get(c, 0) for c in context),
        "context_cards": len(context),
        "explain_cards": len(result["slots"].get("explain", [])),
        "tail_facts": len(tail_facts),
        "tail_covered": sum(1 for f in tail_facts if "feature:" + f in in_context),
        "tail_available": bool(tail) or not prof.get("deviating_features"),
    }


def compute_evidence(results: Mapping[str, dict], ids: list[str], profiles: Mapping[str, Mapping[str, Any]],
                     index: retrievers.LabIndex, skip: Iterable[str] = DEFAULT_SKIP_OBSERVATIONS) -> dict:
    rows = [evidence_event(results[e], profiles[e], index, skip) for e in ids]
    num, den = sum(r["evidence_covered"] for r in rows), sum(r["evidence_pairs"] for r in rows)
    by_obs: dict[str, list[int]] = {}
    for r in rows:
        for name, (c, n) in r["by_observation"].items():
            item = by_obs.setdefault(name, [0, 0])
            item[0] += c
            item[1] += n
    words = [r["context_words"] for r in rows]
    tf, tc = sum(r["tail_facts"] for r in rows), sum(r["tail_covered"] for r in rows)
    sf, sc = sum(r["same_meaning_facts"] for r in rows), sum(r["same_meaning_covered"] for r in rows)
    reserved = [r["reserved_slot"] for r in rows if r["reserved_slot"] is not None]
    reserved_summary = None
    if reserved:
        picked = Counter(c.split(":", 1)[1] for r in reserved for c in r.get("picked", []))
        reserved_summary = {"events": len(reserved),
                            "picked_events": sum(1 for r in reserved if r.get("picked")),
                            "released_events": sum(1 for r in reserved if r.get("released")),
                            "picked_features": dict(sorted(picked.items(), key=lambda item: (-item[1], item[0])))}
    return {
        "feature_coverage_same_meaning": {"count": sc, "n": sf, "rate": _rate(sc, sf)},
        "reserved_slot": reserved_summary,
        "evidence_card_recall": {"count": num, "n": den, "rate": _rate(num, den)},
        "evidence_no_card": sum(r["evidence_no_card"] for r in rows),
        "evidence_card_recall_by_observation": {name: {"count": c, "n": n, "rate": _rate(c, n)}
                                                for name, (c, n) in sorted(by_obs.items())},
        "context_words": {"mean": round(float(np.mean(words)), 2) if words else None,
                          "p95": round(float(np.percentile(words, 95)), 2) if words else None, "n": len(words)},
        "context_cards_mean": round(float(np.mean([r["context_cards"] for r in rows])), 3) if rows else None,
        "explain_cards_mean": round(float(np.mean([r["explain_cards"] for r in rows])), 3) if rows else None,
        "feature_coverage_tail": ({"count": tc, "n": tf, "rate": _rate(tc, tf)}
                                  if all(r["tail_available"] for r in rows) else None),
    }


def verdict_v4(child: Mapping[str, Any] | None, baseline: Mapping[str, Any] | None,
               rule: Mapping[str, Any]) -> dict:
    """Luật adoption_rule protocol v4: so với R9 trên held_out (``metrics`` có ``grounding`` và ``evidence``)."""
    if not child or not baseline:
        return {"verdict": rule["verdict_not_run"], "reason": "variant hoặc R9 chưa chạy"}

    def rate(m, key):
        if key == "false_technique_rate":
            return m[key]["rate"]
        if key == "evidence_card_recall":
            return m["evidence"][key]["rate"]
        return m["grounding"][key]["rate"]

    def pts(key):
        x, y = rate(child, key), rate(baseline, key)
        return None if x is None or y is None else round((x - y) * 100, 2)

    keys = tuple(rule.get("worsening_metrics", V4_WORSENING))
    w = float(rule["max_worsening_points"])
    d_ecr = pts("evidence_card_recall")
    d = {k: pts(k) for k in keys}
    gain = d_ecr is not None and d_ecr >= float(rule["evidence_gain_points"]) - 1e-9
    worse = [k for k in keys if d[k] is not None and ((d[k] > w + 1e-9) if k in LOWER_BETTER else (d[k] < -w - 1e-9))]
    cu, bu = rate(child, "unsupported_technique_rate"), rate(baseline, "unsupported_technique_rate")
    unsup_ok = not rule.get("unsupported_not_worse_than_baseline", True) or cu is None or bu is None or cu <= bu + 1e-12
    p95 = child["latency_ms"]["p95"]
    latency_ok = p95 is not None and p95 <= float(rule["max_p95_latency_ms"])
    cw, bw = child["evidence"]["context_words"]["mean"], baseline["evidence"]["context_words"]["mean"]
    d_words = None if cw is None or bw is None else round(cw - bw, 2)
    words_ok = d_words is not None and d_words <= float(rule["max_context_words_increase"]) + 1e-9
    adopt = bool(gain and not worse and unsup_ok and latency_ok and words_ok)
    return {"verdict": rule["verdict_yes"] if adopt else rule["verdict_no"],
            "delta_evidence_card_recall_points": d_ecr, "evidence_gain": bool(gain), "delta_points": d,
            "worse_vs_baseline": worse, "unsupported_ok": bool(unsup_ok), "p95_latency_ms": p95,
            "latency_ok": bool(latency_ok), "delta_context_words": d_words, "context_words_ok": bool(words_ok)}


# --- protocol v6: chỗ dành riêng cho feature lệch nhất (R15) ----------------------------------------------------
def verdict_v6(child: Mapping[str, Any] | None, baseline: Mapping[str, Any] | None,
               rule: Mapping[str, Any]) -> dict:
    """Luật adoption_rule protocol v6 trên held_out của một fixture: ngưỡng tuyệt đối evidence_card_recall, unsupported,
    p95; feature_coverage (v3) và context_words so với R9 cùng fixture."""
    if not child or not baseline:
        return {"verdict": rule["verdict_not_run"], "reason": "variant hoặc R9 chưa chạy"}
    ecr = child["evidence"]["evidence_card_recall"]["rate"]
    ecr_ok = ecr is not None and ecr >= float(rule["min_evidence_card_recall"]) - 1e-9
    cf, bf = child["grounding"]["feature_coverage"]["rate"], baseline["grounding"]["feature_coverage"]["rate"]
    d_fc = None if cf is None or bf is None else round((cf - bf) * 100, 2)
    fc_ok = d_fc is not None and d_fc >= -float(rule["max_feature_coverage_drop_points"]) - 1e-9
    unsupported = child["grounding"]["unsupported_technique_rate"]["count"]
    unsup_ok = unsupported <= int(rule["max_unsupported_technique_cards"])
    p95 = child["latency_ms"]["p95"]
    latency_ok = p95 is not None and p95 <= float(rule["max_p95_latency_ms"]) + 1e-12
    cw, bw = child["evidence"]["context_words"]["mean"], baseline["evidence"]["context_words"]["mean"]
    d_words = None if cw is None or bw is None else round(cw - bw, 2)
    words_ok = d_words is not None and d_words <= float(rule["max_context_words_increase"]) + 1e-9
    checks = {"evidence_card_recall": ecr_ok, "feature_coverage": fc_ok, "unsupported_technique_cards": unsup_ok,
              "p95_latency": latency_ok, "context_words": words_ok}
    adopt = all(checks.values())
    return {"verdict": rule["verdict_yes"] if adopt else rule["verdict_no"], "checks": checks,
            "failed": [k for k, ok in checks.items() if not ok], "evidence_card_recall": ecr,
            "delta_feature_coverage_points": d_fc, "unsupported_technique_cards": unsupported,
            "p95_latency_ms": p95, "delta_context_words": d_words}


# --- ghi báo cáo ------------------------------------------------------------------------------
def _fmt(value, pct=False):
    if value is None:
        return "-"
    return f"{value * 100:.1f}%" if pct else f"{value}"


def _threshold_line(abstention: Mapping[str, Any]) -> str:
    if "per_variant" in abstention:
        parts = [f"{vid} {item['chosen']['threshold']}" for vid, item in abstention["per_variant"].items()]
        return "- Ngưỡng abstention (chọn trên dev, riêng từng variant): " + (", ".join(parts) or "không có") + "."
    return f"- Ngưỡng abstention (chọn trên dev): {abstention['chosen']['threshold']}."


def _reference_lines(reference: Mapping[str, Any]) -> list[str]:
    lines = ["## Mốc tham chiếu (dùng nhãn, chỉ để đọc kết quả)", "",
             "| Split | Attack tính điểm | Trùng hệt feature với nhóm khác | Câu trả lời cố định tốt nhất "
             "| Trần theo profile | Số nhóm profile |", "|---|---|---|---|---|---|"]
    for split in SPLITS:
        c, f = reference[split]["ceilings"], reference[split]["feature_conflicts"]
        lines.append(f"| {split} | {c['n']} | {f['identical_vector_other_category']} ({_fmt(f['rate'], True)}) "
                     f"| {_fmt(c['constant'], True)} `{' + '.join(c.get('constant_answer', []))}` "
                     f"| {_fmt(c['profile_oracle'], True)} | {c['profile_groups']} |")
    allc = reference["all_flagged_feature_conflicts"]
    lines += ["", f"Trên mọi event được flag: {allc['identical_vector_other_category']}/{allc['eligible_attacks']} attack "
                  f"tính điểm có vector feature giống hệt event thuộc nhóm khác "
                  f"{json.dumps(allc['by_category'], ensure_ascii=False)}. Không hàm nào của features phân biệt được "
                  "category của các event này.", ""]
    return lines


def write_summary_v3(report: dict, path: Path) -> None:
    c = report["counts"]
    lines = [f"# RAG lab: so sánh variant retrieval ({report['protocol']['protocol_id']})", "",
             f"- Commit: `{report['git_commit']}`; KB `{report['kb']['kb_version']}` ({report['kb']['cards']} card, "
             f"sha256 `{report['kb']['sha256'][:12]}`); model `{report['model']['model_version']}` ngưỡng "
             f"{report['model']['threshold']}.",
             f"- Event: {c['events']}, chấm được {c['scored']}, lỗi chấm {c['scoring_errors']}, được flag {c['flagged']} "
             f"(dev {c['flagged_by_split']['dev']}, held-out {c['flagged_by_split']['held_out']}).",
             _threshold_line(report["abstention"]),
             "- Chỉ số căn cứ/độ phủ/bước xử lý không dùng nhãn; chỉ false_technique_rate (flow Normal bị flag nhầm) "
             "dùng nhãn và chỉ làm điều kiện chặn.", "",
             "## Kết quả held-out theo variant", "",
             "| Variant | Kỹ thuật | Card technique không căn cứ | Event có card không căn cứ | Có technique có căn cứ "
             "| Phủ feature lệch | Phủ quan sát | Playbook phát hiện/phân tích | Technique trên Normal flag nhầm "
             "| p50/p95 ms |", "|---|---|---|---|---|---|---|---|---|---|"]

    def cell(item):
        return f"{_fmt(item['rate'], True)} ({item['count']}/{item['n']})"

    for vid, v in report["variants"].items():
        if v["status"] != "ok":
            lines.append(f"| {vid} | {v['technique']} | {v['status']}: {v.get('reason', '')} | | | | | | | |")
            continue
        h = v["metrics"]["held_out"]
        g = h["grounding"]
        lines.append(f"| {vid} | {v['technique']} | {cell(g['unsupported_technique_rate'])} "
                     f"| {cell(g['events_with_unsupported_technique'])} | {cell(g['supported_technique_recall'])} "
                     f"| {cell(g['feature_coverage'])} | {cell(g['observation_coverage'])} "
                     f"| {cell(g['response_detection_analysis'])} "
                     f"| {h['false_technique_rate']['count']}/{h['false_technique_rate']['n']} "
                     f"| {_fmt(h['latency_ms']['p50'])}/{_fmt(h['latency_ms']['p95'])} |")
    lines += ["", "## Verdict theo kỹ thuật (luật khai báo trước, held-out)", "",
              "| Variant | So với | Cải thiện | Xấu đi so với gốc | Xấu đi so với R0 | p95 ms | Kết luận |",
              "|---|---|---|---|---|---|---|"]
    for vid, v in report["verdicts"].items():
        lines.append(f"| {vid} | {v['extends']} | {', '.join(v.get('gains', [])) or '-'} "
                     f"| {', '.join(v.get('worse_vs_parent', [])) or '-'} | {', '.join(v.get('worse_vs_baseline', [])) or '-'} "
                     f"| {_fmt(v.get('p95_latency_ms'))} | {v['verdict']} |")
    allc = report["reference"]["all_flagged_feature_conflicts"]
    lines += ["", f"Bối cảnh: {allc['identical_vector_other_category']}/{allc['eligible_attacks']} attack được flag có "
                  "vector feature giống hệt event thuộc nhóm khác, nên brief không được khẳng định một nhóm/kỹ thuật "
                  "duy nhất cho các flow này.", "", "## Giới hạn", ""]
    lines += [f"- {item}" for item in report["protocol"]["limits"]] + [""]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_summary_v4(report: dict, path: Path) -> None:
    c = report["counts"]
    rule = report["protocol"]["adoption_rule"]
    lines = [f"# RAG lab: ô bằng chứng R10/R11 ({report['protocol']['protocol_id']})", "",
             f"- Commit: `{report['git_commit']}`; KB `{report['kb']['kb_version']}` ({report['kb']['cards']} card, "
             f"sha256 `{report['kb']['sha256'][:12]}`); model `{report['model']['model_version']}` ngưỡng "
             f"{report['model']['threshold']}.",
             f"- Fixture `{report['fixture']['path']}` (run_id `{report['fixture']['manifest'].get('run_id')}`). Event: "
             f"{c['events']}, chấm được {c['scored']}, lỗi chấm {c['scoring_errors']}, được flag {c['flagged']} "
             f"(dev {c['flagged_by_split']['dev']}, held-out {c['flagged_by_split']['held_out']}).",
             "- evidence_card_recall, số từ context và chỉ số căn cứ không dùng nhãn; false_technique_rate dùng nhãn, "
             "chỉ làm điều kiện chặn.",
             "- Cửa sổ 197 và 142 đã dùng để thiết kế v4: kết quả trên hai cửa sổ này chỉ là dev.", "",
             "## Kết quả held-out theo variant", "",
             "| Variant | evidence_card_recall | evidence_card_recall dev | Phủ feature lệch (v3) | Phủ feature theo đuôi "
             "(mô tả) | Phủ quan sát | Card technique không căn cứ | Có technique có căn cứ | Playbook phát hiện/phân tích "
             "| Technique trên Normal flag nhầm | Từ context TB (p95) | Thẻ explain TB | p50/p95 ms |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]

    def cell(item):
        return "-" if item is None else f"{_fmt(item['rate'], True)} ({item['count']}/{item['n']})"

    for vid, v in report["variants"].items():
        if v["status"] != "ok":
            lines.append(f"| {vid} | {v['status']}: {v.get('reason', '')} |" + " |" * 12)
            continue
        h, dv = v["metrics"]["held_out"], v["metrics"]["dev"]
        g, ev = h["grounding"], h["evidence"]
        lines.append(f"| {vid} | {cell(ev['evidence_card_recall'])} | {cell(dv['evidence']['evidence_card_recall'])} "
                     f"| {cell(g['feature_coverage'])} | {cell(ev['feature_coverage_tail'])} "
                     f"| {cell(g['observation_coverage'])} | {cell(g['unsupported_technique_rate'])} "
                     f"| {cell(g['supported_technique_recall'])} | {cell(g['response_detection_analysis'])} "
                     f"| {h['false_technique_rate']['count']}/{h['false_technique_rate']['n']} "
                     f"| {_fmt(ev['context_words']['mean'])} ({_fmt(ev['context_words']['p95'])}) "
                     f"| {_fmt(ev['explain_cards_mean'])} | {_fmt(h['latency_ms']['p50'])}/{_fmt(h['latency_ms']['p95'])} |")
    lines += ["", f"## Verdict so với {rule['baseline']} (luật khai báo trước, held-out)", "",
              "| Variant | Δ evidence_card_recall (điểm) | Xấu đi > 5 điểm | Unsupported không tệ hơn | p95 ms "
              "| Δ từ context TB | Kết luận |", "|---|---|---|---|---|---|---|"]
    for vid, v in report["verdicts"].items():
        lines.append(f"| {vid} | {_fmt(v.get('delta_evidence_card_recall_points'))} "
                     f"| {', '.join(v.get('worse_vs_baseline', [])) or '-'} | {_fmt(v.get('unsupported_ok'))} "
                     f"| {_fmt(v.get('p95_latency_ms'))} | {_fmt(v.get('delta_context_words'))} | {v['verdict']} |")
    ok = [vid for vid, v in report["variants"].items() if v["status"] == "ok"]
    names = sorted({n for vid in ok for n in report["variants"][vid]["metrics"]["held_out"]["evidence"]
                    ["evidence_card_recall_by_observation"]})
    lines += ["", "## evidence_card_recall held-out theo quan sát (mô tả)", "",
              "| Quan sát | " + " | ".join(ok) + " |", "|---|" + "---|" * len(ok)]
    for name in names:
        row = []
        for vid in ok:
            item = report["variants"][vid]["metrics"]["held_out"]["evidence"]["evidence_card_recall_by_observation"].get(name)
            row.append(cell(item))
        lines.append(f"| {name} | " + " | ".join(row) + " |")
    lines += ["", "## Giới hạn", ""] + [f"- {item}" for item in report["protocol"]["limits"]] + [""]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_summary_v6(report: dict, path: Path) -> None:
    c = report["counts"]
    rule = report["protocol"]["adoption_rule"]
    lines = [f"# RAG lab: R15 chỗ dành cho feature lệch nhất ({report['protocol']['protocol_id']})", "",
             f"- Commit: `{report['git_commit']}`; KB `{report['kb']['kb_version']}` ({report['kb']['cards']} card, "
             f"sha256 `{report['kb']['sha256'][:12]}`); model `{report['model']['model_version']}` ngưỡng "
             f"{report['model']['threshold']}.",
             f"- Fixture `{report['fixture']['path']}` (run_id `{report['fixture']['manifest'].get('run_id')}`). Event: "
             f"{c['events']}, chấm được {c['scored']}, lỗi chấm {c['scoring_errors']}, được flag {c['flagged']} "
             f"(dev {c['flagged_by_split']['dev']}, held-out {c['flagged_by_split']['held_out']}).",
             "- Chỉ số trong luật không dùng nhãn; false_technique_rate dùng nhãn, chỉ mô tả.",
             "- Cửa sổ 197 và 142 đã dùng để thiết kế: kết quả trên hai cửa sổ này chỉ là dev.", "",
             "## Kết quả held-out theo variant", "",
             "| Variant | evidence_card_recall | evidence_card_recall dev | Phủ feature lệch (v3) | Phủ theo nhóm đồng "
             "nghĩa (phụ) | Phủ theo đuôi (mô tả) | Phủ quan sát | Card technique không căn cứ | Có technique có căn cứ "
             "| Playbook phát hiện/phân tích | Technique trên Normal flag nhầm | Từ context TB (p95) | Thẻ explain TB "
             "| p50/p95 ms |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]

    def cell(item):
        return "-" if item is None else f"{_fmt(item['rate'], True)} ({item['count']}/{item['n']})"

    for vid, v in report["variants"].items():
        if v["status"] != "ok":
            lines.append(f"| {vid} | {v['status']}: {v.get('reason', '')} |" + " |" * 13)
            continue
        h, dv = v["metrics"]["held_out"], v["metrics"]["dev"]
        g, ev = h["grounding"], h["evidence"]
        lines.append(f"| {vid} | {cell(ev['evidence_card_recall'])} | {cell(dv['evidence']['evidence_card_recall'])} "
                     f"| {cell(g['feature_coverage'])} | {cell(ev['feature_coverage_same_meaning'])} "
                     f"| {cell(ev['feature_coverage_tail'])} "
                     f"| {cell(g['observation_coverage'])} | {cell(g['unsupported_technique_rate'])} "
                     f"| {cell(g['supported_technique_recall'])} | {cell(g['response_detection_analysis'])} "
                     f"| {h['false_technique_rate']['count']}/{h['false_technique_rate']['n']} "
                     f"| {_fmt(ev['context_words']['mean'])} ({_fmt(ev['context_words']['p95'])}) "
                     f"| {_fmt(ev['explain_cards_mean'])} | {_fmt(h['latency_ms']['p50'])}/{_fmt(h['latency_ms']['p95'])} |")
    lines += ["", f"## Verdict {rule['candidate']} (luật khai báo trước, held-out, mốc {rule['baseline']})", "",
              "| Variant | evidence_card_recall (>= 65%) | Δ phủ feature v3 (điểm, >= -2) | Card không căn cứ (= 0) "
              "| p95 ms (<= 1) | Δ từ context TB (<= 350) | Điều kiện trượt | Kết luận |",
              "|---|---|---|---|---|---|---|---|"]
    for vid, v in report["verdicts"].items():
        ecr = v.get("evidence_card_recall")
        lines.append(f"| {vid} | {_fmt(ecr, True)} | {_fmt(v.get('delta_feature_coverage_points'))} "
                     f"| {_fmt(v.get('unsupported_technique_cards'))} | {_fmt(v.get('p95_latency_ms'))} "
                     f"| {_fmt(v.get('delta_context_words'))} | {', '.join(v.get('failed', [])) or '-'} "
                     f"| {v['verdict']} |")
    ok = [vid for vid, v in report["variants"].items() if v["status"] == "ok"]
    for vid in ok:
        rs = report["variants"][vid]["metrics"]["held_out"]["evidence"].get("reserved_slot")
        if rs:
            top = ", ".join(f"{f} {n}" for f, n in list(rs["picked_features"].items())[:8]) or "-"
            lines += ["", f"## Chỗ dành riêng của {vid} (held-out, mô tả)", "",
                      f"- Event có chỗ dành riêng: {rs['events']}; thêm được thẻ: {rs['picked_events']}; trả chỗ cho "
                      f"bằng chứng: {rs['released_events']}.", f"- Feature được chọn: {top}."]
    names = sorted({n for vid in ok for n in report["variants"][vid]["metrics"]["held_out"]["evidence"]
                    ["evidence_card_recall_by_observation"]})
    lines += ["", "## evidence_card_recall held-out theo quan sát (mô tả)", "",
              "| Quan sát | " + " | ".join(ok) + " |", "|---|" + "---|" * len(ok)]
    for name in names:
        row = []
        for vid in ok:
            item = report["variants"][vid]["metrics"]["held_out"]["evidence"]["evidence_card_recall_by_observation"].get(name)
            row.append(cell(item))
        lines.append(f"| {name} | " + " | ".join(row) + " |")
    lines += ["", "## Giới hạn", ""] + [f"- {item}" for item in report["protocol"]["limits"]] + [""]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_summary(report: dict, path: Path) -> None:
    if report["protocol"].get("adoption_rule", {}).get("version") == 6:
        write_summary_v6(report, path)
        return
    if report["protocol"].get("adoption_rule", {}).get("version") == 4:
        write_summary_v4(report, path)
        return
    if report["protocol"].get("adoption_rule", {}).get("version") == 3:
        write_summary_v3(report, path)
        return
    lines = [f"# RAG lab: so sánh variant retrieval ({report['protocol']['protocol_id']})", ""]
    c = report["counts"]
    lines += [f"- Commit: `{report['git_commit']}`; KB `{report['kb']['kb_version']}` ({report['kb']['cards']} card, "
              f"sha256 `{report['kb']['sha256'][:12]}`); model `{report['model']['model_version']}` ngưỡng "
              f"{report['model']['threshold']}.",
              f"- Event: {c['events']}, chấm được {c['scored']}, lỗi chấm {c['scoring_errors']}, được flag {c['flagged']} "
              f"(dev {c['flagged_by_split']['dev']}, held-out {c['flagged_by_split']['held_out']}).",
              _threshold_line(report["abstention"]), ""]
    v2 = report["protocol"].get("adoption_rule", {}).get("version") == 2
    if v2:
        lines += _reference_lines(report["reference"])
    lines += ["## Kết quả held-out theo variant", "",
              "| Variant | Kỹ thuật | specific_hit | technique_hit | false_technique_rate | slot_coverage | sensitivity | p50/p95 ms | lỗi | specific_hit dev |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for vid, v in report["variants"].items():
        if v["status"] != "ok":
            lines.append(f"| {vid} | {v['technique']} | {v['status']}: {v.get('reason', '')} | | | | | | | |")
            continue
        h, d = v["metrics"]["held_out"], v["metrics"]["dev"]
        lines.append(
            f"| {vid} | {v['technique']} | {_fmt(h['specific_hit']['rate'], True)} "
            f"| {_fmt(h['technique_hit']['rate'], True)} ({h['technique_hit']['hits']}/{h['technique_hit']['n']}) "
            f"| {_fmt(h['false_technique_rate']['rate'], True)} ({h['false_technique_rate']['count']}/{h['false_technique_rate']['n']}) "
            f"| {_fmt(h['slot_coverage']['rate'], True)} | {_fmt(h['sensitivity']['mean_jaccard'])} "
            f"| {_fmt(h['latency_ms']['p50'])}/{_fmt(h['latency_ms']['p95'])} | {h['errors']['count']} "
            f"| {_fmt(d['specific_hit']['rate'], True)} |")
    lines += ["", "## Verdict theo kỹ thuật (luật khai báo trước, held-out)", ""]
    if v2:
        lines += ["| Variant | So với | Δ specific_hit (điểm) | Δ so với R0 (điểm) | Δ false_technique (điểm) | p95 ms "
                  "| Hơn câu trả lời cố định | Kết luận |", "|---|---|---|---|---|---|---|---|"]
        for vid, v in report["verdicts"].items():
            lines.append(f"| {vid} | {v['extends']} | {_fmt(v.get('delta_specific_hit_points'))} | "
                         f"{_fmt(v.get('delta_specific_hit_vs_baseline_points'))} | "
                         f"{_fmt(v.get('delta_false_technique_points'))} | {_fmt(v.get('p95_latency_ms'))} | "
                         f"{_fmt(v.get('beats_constant_answer'))} | {v['verdict']} |")
    else:
        lines += ["| Variant | So với | Δ technique_hit (điểm) | Δ sensitivity (giảm) | Δ false_technique (điểm) | p95 ms | Kết luận |",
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
    rule = protocol["abstention_threshold_rule"]
    per_variant = bool(rule.get("per_variant"))
    # v1: V6 cần V5 chưa gate để chọn ngưỡng abstention; chạy thêm nhưng chỉ báo nếu được yêu cầu.
    # v2: mỗi variant abstention chọn ngưỡng trên kết quả chưa gate của chính nó.
    internal = list(runnable)
    if not per_variant and any(configs[v].get("abstain") for v in runnable) and "V5" not in internal:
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
    adoption = protocol["adoption_rule"]
    v4 = adoption.get("version") == 4
    v6 = adoption.get("version") == 6
    tail = v4 or v6 or any(v in variant_defs.NEEDS_TAIL_RARITY for v in internal)
    results, profiles = run_retrieval(flagged, internal, index, quantiles, configs, with_tail_rarity=tail)
    retrieval_s = round(time.perf_counter() - started, 3)

    # Pha 3: nhãn chỉ đọc từ đây.
    labels = label_loader(fixture)
    missing = [e for e, _ in flagged if e not in labels]
    if missing:
        raise ValueError(f"{len(missing)} event được flag thiếu ground truth")
    ids_by_split = {s: [e for e, _ in flagged if split_of(e) == s] for s in SPLITS}
    counts["flagged_by_split"] = {s: len(v) for s, v in ids_by_split.items()}
    counts["flagged_attack_by_split"] = {s: sum(labels[e]["label"] for e in v) for s, v in ids_by_split.items()}

    def gate(vid, threshold):
        results[vid] = {e: (r if "error" in r else {**retrievers.apply_abstention(r, threshold),
                                                    "latency_ms": r["latency_ms"], "timings_ms": r["timings_ms"]})
                        for e, r in results[vid].items()}

    abstention = {"chosen": {"threshold": None}, "note": "Không có variant abstention được chạy"}
    thresholds: dict[str, float | None] = {}
    if per_variant and rule.get("mode") == "grounding":
        abstention = {"per_variant": {}}
        for vid in internal:
            if configs[vid].get("abstain"):
                chosen = choose_threshold_grounding(results[vid], ids_by_split["dev"], profiles, index, rule)
                abstention["per_variant"][vid] = chosen
                thresholds[vid] = chosen["chosen"]["threshold"]
                gate(vid, thresholds[vid])
    elif per_variant:
        abstention = {"per_variant": {}}
        for vid in internal:
            if configs[vid].get("abstain"):
                chosen = choose_threshold(results[vid], ids_by_split["dev"], labels, index, rule)
                abstention["per_variant"][vid] = chosen
                thresholds[vid] = chosen["chosen"]["threshold"]
                gate(vid, thresholds[vid])
    elif "V5" in internal:
        abstention = choose_threshold(results["V5"], ids_by_split["dev"], labels, index, rule)
        for vid in internal:
            if configs[vid].get("abstain"):
                thresholds[vid] = abstention["chosen"]["threshold"]
                gate(vid, thresholds[vid])

    reference = {s: {"ceilings": reference_ceilings(ids_by_split[s], labels, index, profiles),
                     "feature_conflicts": feature_conflicts([(e, f) for e, f in flagged if split_of(e) == s],
                                                            labels, index)}
                 for s in SPLITS}
    reference["all_flagged_feature_conflicts"] = feature_conflicts(flagged, labels, index)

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
                entry["config"]["abstain_threshold"] = thresholds.get(vid)
            entry["metrics"] = {s: {**compute_metrics(results[vid], ids_by_split[s], labels, index),
                                    "grounding": compute_grounding(results[vid], ids_by_split[s], profiles, index)}
                                for s in SPLITS}
            if v4 or v6:
                skip = protocol.get("evidence_slot", {}).get("skip_observations", DEFAULT_SKIP_OBSERVATIONS)
                for s in SPLITS:
                    entry["metrics"][s]["evidence"] = compute_evidence(results[vid], ids_by_split[s], profiles,
                                                                       index, skip)
        report_variants[vid] = entry

    baseline_id = adoption.get("baseline")
    verdicts = {}
    for vid in variant_ids:
        parent = configs[vid]["extends"]
        if v6:
            if vid != adoption.get("candidate"):
                continue
            child_m = report_variants[vid].get("metrics", {}).get("held_out")
            base_m = report_variants.get(baseline_id, {}).get("metrics", {}).get("held_out")
            verdicts[vid] = {"extends": parent, "compared_with": baseline_id, "technique": configs[vid]["technique"],
                             **verdict_v6(child_m, base_m, adoption)}
            continue
        if v4:
            if vid == baseline_id:
                continue
            child_m = report_variants[vid].get("metrics", {}).get("held_out")
            base_m = report_variants.get(baseline_id, {}).get("metrics", {}).get("held_out")
            verdicts[vid] = {"extends": parent, "compared_with": baseline_id, "technique": configs[vid]["technique"],
                             **verdict_v4(child_m, base_m, adoption)}
            continue
        if parent is None:
            continue
        child_m = report_variants[vid].get("metrics", {}).get("held_out")
        parent_m = report_variants.get(parent, {}).get("metrics", {}).get("held_out")
        if adoption.get("version") == 3:
            base_m = report_variants.get(baseline_id, {}).get("metrics", {}).get("held_out")
            result = verdict_v3(child_m, parent_m, base_m, adoption)
        elif adoption.get("version") == 2:
            base_m = report_variants.get(baseline_id, {}).get("metrics", {}).get("held_out")
            result = verdict_v2(child_m, parent_m, base_m, adoption, reference["held_out"]["ceilings"])
        else:
            result = verdict(child_m, parent_m, adoption)
        verdicts[vid] = {"extends": parent, "technique": configs[vid]["technique"], **result}

    report = {
        "report_version": f"rag-lab-report-v{adoption.get('version', 1)}",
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
        "reference": reference,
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
                                         **({"reserved_slot": r["reserved_slot"]} if "reserved_slot" in r else {}),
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
    parser.add_argument("--variants", default=None,
                        help="Mặc định: variant_order trong protocol, nếu không có thì V0..V7")
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL)
    parser.add_argument("--quantiles", type=Path, default=DEFAULT_QUANTILES)
    parser.add_argument("--bundle-dir", type=Path, default=ROOT / "ml" / "bundle")
    args = parser.parse_args(argv)
    kb = json.loads(args.kb.read_text(encoding="utf-8"))
    if args.variants is None:
        order = json.loads(args.protocol.read_text(encoding="utf-8")).get("variant_order") or variant_defs.DEFAULT_ORDER
        variant_ids = list(order)
    else:
        variant_ids = [v.strip() for v in args.variants.split(",") if v.strip()]
    report = run(kb, args.fixture, args.output_dir, variant_ids, protocol_path=args.protocol,
                 quantiles_path=args.quantiles, bundle_dir=args.bundle_dir, kb_sha256=sha256_file(args.kb))
    failed = [v for v, e in report["variants"].items()
              if e["status"] == "error" or (e["status"] == "ok" and any(m["errors"]["count"] for m in e["metrics"].values()))]
    print(f"Đã ghi {args.output_dir}; variant lỗi: {failed or 'không'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
