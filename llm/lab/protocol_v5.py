"""Chạy protocol v5 của RAG lab (``llm/lab/protocol.v5.json``): R9 so với R12 (luật profiler v2), R13 (bảng cạnh v2),
R14 (cả hai). ``llm.lab.evaluate.run`` chuyển sang đây khi ``adoption_rule.version == 5``; logic v1-v3 không đổi.

Thứ tự cô lập nhãn giống v3:
1. Đọc replay (không nhãn), chấm score bằng bundle ML, giữ event được flag. Tính tỷ lệ kích hoạt quan sát
   (profile v1 và v2) trên mọi event replay, chỉ từ features.
2. Profile + retrieve cho mọi variant. R12/R14 dùng ``llm.lab.profiler_v2``; R13/R14 dùng chỉ mục bảng cạnh v2.
3. Sau đó mới đọc nhãn: chỉ cho false_technique_rate (điều kiện chặn) và các số mô tả của ``compute_metrics``.

Bảng cạnh: ``EdgeTableIndex`` dựng BM25 trên đúng card của KB mặc định (card technique mới của bảng v2 nằm trong
``kb["edges_v2"]`` và chỉ vào context qua graph expansion), nên ô BM25 của R13/R14 giống R9. Chỉ số căn cứ được tính
theo cả bảng v1 và v2 cho mọi variant.
"""
from __future__ import annotations

import json
import os
import platform
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping

from llm.lab import evaluate as ev
from llm.lab import profiler as profiler_v1
from llm.lab import profiler_v2, retrievers, variants as variant_defs

EDGE_TABLES = ("v1", "v2")
PROFILER_RULES = ("v1", "v2")
GROUNDING_KEYS = ("unsupported_technique_rate", "supported_technique_recall", "feature_coverage",
                  "observation_coverage", "response_detection_analysis")
LOWER_BETTER = frozenset({"unsupported_technique_rate", "false_technique_rate"})
UNSUPPORTED_CONFIG = ("dense", "rerank", "abstain", "declared_only")
HTTP_LARGE_BODY_MAX_SHARE = 0.25


class EdgeTableIndex(retrievers.LabIndex):
    """``LabIndex`` theo một bảng cạnh. BM25/dense chỉ trên card của KB mặc định; card technique của ``edges_v2``
    được thêm vào ``by_id``/``cards`` (graph expansion và chấm căn cứ thấy được) nhưng không vào chỉ mục.

    - ``table="v1"``: cạnh suggests của KB mặc định; card mới (nếu KB có ``edges_v2``) không có tag observation.
    - ``table="v2"``: cạnh suggests lấy từ ``edges_v2``; tag observation của card technique theo bảng v2.
    """

    def __init__(self, kb: Mapping[str, Any], table: str = "v1", embedder=None, reranker=None):
        if table not in EDGE_TABLES:
            raise ValueError("Bảng cạnh không hỗ trợ: " + str(table))
        block = kb.get("edges_v2")
        if table == "v2" and not block:
            raise ValueError("KB thiếu khóa edges_v2; dựng KB bằng 'python -m llm.lab.kb.build --edges-v2'")
        base_edges = list(kb.get("graph", {}).get("edges", []))
        cards, extra, edges = list(kb["cards"]), [], base_edges

        def retag(card, observations):
            return {**card, "tags": {**card.get("tags", {}), "observations": sorted(observations)}}

        if block:
            tags_v2 = block.get("technique_observations", {})
            if table == "v2":
                edges = [e for e in base_edges if e.get("rel") != "suggests"] + list(block["suggests"])
                cards = [retag(c, tags_v2.get(c["card_id"], [])) if c["kind"] == "technique" else c for c in cards]
                extra = [retag(c, tags_v2.get(c["card_id"], [])) for c in block.get("technique_cards", [])]
            else:
                extra = [retag(c, []) for c in block.get("technique_cards", [])]
            edges = edges + list(block.get("graph_edges", []))
        view = {k: v for k, v in kb.items() if k != "edges_v2"}
        view.update(cards=cards, graph={"edges": edges})
        super().__init__(view, embedder=embedder, reranker=reranker)
        self.table = table
        self.extra_ids = []
        for card in extra:
            if card["card_id"] in self.by_id or card.get("kind") != "technique":
                raise ValueError("Card edges_v2 trùng hoặc không phải technique: " + str(card.get("card_id")))
            self.by_id[card["card_id"]] = card
            self.cards.append(card)
            self.extra_ids.append(card["card_id"])
        self.suggests = defaultdict(list)
        self.mitigations = defaultdict(set)
        self.confidence: dict[tuple[str, str], str] = {}
        for edge in edges:
            src, dst, rel = edge.get("src", ""), edge.get("dst", ""), edge.get("rel", "")
            if rel == "suggests" and src.startswith("observation:") and dst in self.by_id:
                self.suggests[src.split(":", 1)[1]].append(dst)
                self.confidence[(src.split(":", 1)[1], dst)] = edge.get("confidence", "")
            for a, b in ((src, dst), (dst, src)):
                if a in self.by_id and b in self.by_id and self.by_id[a]["kind"] == "technique" \
                        and self.by_id[b]["kind"] == "mitigation":
                    self.mitigations[a].add(b)
        self.kb = {**view, "cards": self.cards}


# --- tỷ lệ kích hoạt (không nhãn) -------------------------------------------------------------------------------
def _names(prof: Mapping[str, Any]) -> set[str]:
    return {o["name"] for o in prof.get("observations", [])}


def firing_report(events: list[dict], flagged_by_split: Mapping[str, Iterable[str]],
                  quantiles: Mapping[str, Any]) -> dict:
    """Số event bật từng observation theo profile v1/v2 trên mọi event replay và trên event được flag theo split,
    cùng kiểm F1-F4 của protocol (quần thể: mọi event replay, profile v2). Chỉ dùng features."""
    profiles: dict[str, tuple[dict, dict]] = {}
    proto: dict[str, Any] = {}
    errors = Counter()
    for event in events:
        features = event.get("features")
        try:
            profiles[event["event_id"]] = (profiler_v1.profile(features, quantiles),
                                           profiler_v2.profile(features, quantiles))
            proto[event["event_id"]] = features.get("proto")
        except Exception as exc:  # event lỗi vẫn ghi trong mẫu số lỗi, không bỏ im lặng
            errors[type(exc).__name__] += 1
    populations = {"all": list(profiles)}
    for split, ids in flagged_by_split.items():
        populations["flagged_" + split] = [e for e in ids if e in profiles]

    def count(ids, which):
        c = Counter()
        flags = Counter()
        for e in ids:
            prof = profiles[e][which]
            c.update(_names(prof))
            flags.update(f["name"] for f in prof.get("data_quality_flags", []))
        return c, flags

    table = {}
    for pop, ids in populations.items():
        c1, _ = count(ids, 0)
        c2, f2 = count(ids, 1)
        table[pop] = {"n": len(ids), "observations": {
            name: {"v1": c1.get(name, 0), "v2": c2.get(name, 0)} for name in profiler_v1.OBSERVATION_NAMES},
            "data_quality_flags_v2": dict(sorted(f2.items()))}

    all_ids = populations["all"]

    def both(which, a, b):
        return sum(1 for e in all_ids if {a, b} <= _names(profiles[e][which]))

    def non_tcp_handshake(which):
        return sum(1 for e in all_ids if "incomplete_handshake" in _names(profiles[e][which]) and proto[e] != "tcp")

    http = {w: sum(1 for e in all_ids if "http_activity" in _names(profiles[e][w])) for w in (0, 1)}
    large = {w: both(w, "http_activity", "http_large_body") for w in (0, 1)}
    share = {w: (round(large[w] / http[w], 4) if http[w] else None) for w in (0, 1)}
    missing_v1 = sum(1 for e in all_ids if "missing_ftp_http_fields" in _names(profiles[e][0]))
    missing_obs_v2 = sum(1 for e in all_ids if "missing_ftp_http_fields" in _names(profiles[e][1]))
    missing_flag_v2 = sum(1 for e in all_ids if any(f["name"] == "missing_ftp_http_fields"
                                                    for f in profiles[e][1].get("data_quality_flags", [])))
    checks = {
        "F1": {"v1": both(0, "high_rate_source", "single_packet_probe"),
               "v2": both(1, "high_rate_source", "single_packet_probe"),
               "high_rate_source": {"v1": table["all"]["observations"]["high_rate_source"]["v1"],
                                    "v2": table["all"]["observations"]["high_rate_source"]["v2"]}},
        "F2": {"http_activity": {"v1": http[0], "v2": http[1]}, "http_large_body_with_http": {"v1": large[0], "v2": large[1]},
               "share": {"v1": share[0], "v2": share[1]}, "max_share": HTTP_LARGE_BODY_MAX_SHARE},
        "F3": {"observation_v1": missing_v1, "observation_v2": missing_obs_v2, "data_quality_flag_v2": missing_flag_v2},
        "F4": {"v1": non_tcp_handshake(0), "v2": non_tcp_handshake(1)},
    }
    checks["F1"]["pass"] = checks["F1"]["v2"] == 0
    checks["F2"]["applicable"] = http[1] > 0
    checks["F2"]["pass"] = (share[1] <= HTTP_LARGE_BODY_MAX_SHARE + 1e-12) if http[1] else True
    checks["F3"]["pass"] = missing_obs_v2 == 0 and missing_flag_v2 == missing_v1
    checks["F4"]["pass"] = checks["F4"]["v2"] == 0
    checks["all_pass"] = all(checks[k]["pass"] for k in ("F1", "F2", "F3", "F4")) and not errors
    return {"populations": table, "checks": checks, "errors": dict(errors),
            "large_body_threshold": profiler_v2.large_body_threshold(quantiles)}


# --- chỉ số mô tả theo bảng cạnh ---------------------------------------------------------------------------------
def edge_descriptive(results: Mapping[str, dict], ids: list[str], profiles: Mapping[str, Mapping[str, Any]],
                     index: EdgeTableIndex) -> dict:
    """Card technique do graph thêm chỉ có cạnh weak (theo bảng của index); số technique có căn cứ trung bình."""
    added = weak_only = 0
    supported_counts = []
    for e in ids:
        prof = profiles[e]
        names = _names(prof)
        for card in results[e].get("graph_added", {}).get("technique", []) or []:
            confs = [index.confidence[(o, card)] for o in names if (o, card) in index.confidence]
            if confs:
                added += 1
                weak_only += all(c == "weak" for c in confs)
        supported = retrievers.supported_technique_ids(prof, index)
        if supported:
            supported_counts.append(len(supported))
    return {"graph_added_with_edge": added, "graph_added_weak_only": weak_only,
            "weak_only_rate": ev._rate(weak_only, added),
            "mean_supported_techniques": round(sum(supported_counts) / len(supported_counts), 4)
            if supported_counts else None, "eligible_events": len(supported_counts)}


# --- verdict ------------------------------------------------------------------------------------------------------
def _pts(child, parent, block, key):
    x = child[block][key]["rate"] if block else child[key]["rate"]
    y = parent[block][key]["rate"] if block else parent[key]["rate"]
    return None if x is None or y is None else round((x - y) * 100, 2)


def _worse(key, delta, limit):
    return delta is not None and ((delta > limit) if key in LOWER_BETTER else (delta < -limit))


def verdict_v5(child: Mapping[str, Any] | None, parent: Mapping[str, Any] | None, rule: Mapping[str, Any],
               checks: Mapping[str, Any] | None = None) -> dict:
    """Luật adoption_rule protocol v5 (held-out): không xấu đi quá ``max_worsening_points`` so với R9 trên năm chỉ số
    v3 theo CẢ bảng v1 và v2, false_technique_rate không xấu đi quá ngưỡng, p95 <= trần, và F1-F4 đạt nếu variant
    dùng profiler v2 (``checks`` khác None)."""
    if not child or not parent:
        return {"verdict": rule["verdict_not_run"], "reason": "variant hoặc R9 chưa chạy"}
    w = float(rule["max_worsening_points"])
    deltas, worse = {}, {}
    for block in ("grounding_t1", "grounding_t2"):
        deltas[block] = {k: _pts(child, parent, block, k) for k in GROUNDING_KEYS}
        worse[block] = [k for k, d in deltas[block].items() if _worse(k, d, w)]
    d_ftr = _pts(child, parent, None, "false_technique_rate")
    ftr_ok = not _worse("false_technique_rate", d_ftr, w)
    p95 = child["latency_ms"]["p95"]
    latency_ok = p95 is not None and p95 <= rule["max_p95_latency_ms"]
    checks_ok = True if checks is None else bool(checks.get("all_pass"))
    adopt = not worse["grounding_t1"] and not worse["grounding_t2"] and ftr_ok and latency_ok and checks_ok
    return {"verdict": rule["verdict_yes"] if adopt else rule["verdict_no"], "delta_points": deltas,
            "worse_vs_parent": worse, "false_technique_rate_delta_points": d_ftr, "false_technique_ok": ftr_ok,
            "p95_latency_ms": p95, "latency_ok": bool(latency_ok),
            "firing_checks": None if checks is None else {k: checks[k]["pass"] for k in ("F1", "F2", "F3", "F4")},
            "firing_checks_ok": checks_ok}


# --- báo cáo --------------------------------------------------------------------------------------------------------
def _cell(item):
    return f"{ev._fmt(item['rate'], True)} ({item['count']}/{item['n']})"


def write_summary(report: dict, path: Path) -> None:
    c = report["counts"]
    lines = [f"# RAG lab: protocol v5 ({report['protocol']['protocol_id']})", "",
             f"- Commit: `{report['git_commit']}`; KB `{report['kb']['kb_version']}` ({report['kb']['cards']} card, "
             f"sha256 `{report['kb']['sha256'][:12]}`, edges_v2 {report['kb']['edges_v2']}); model "
             f"`{report['model']['model_version']}` ngưỡng {report['model']['threshold']}.",
             f"- Fixture `{report['fixture']['path']}`. Event: {c['events']}, chấm được {c['scored']}, lỗi chấm "
             f"{c['scoring_errors']}, được flag {c['flagged']} (dev {c['flagged_by_split']['dev']}, held-out "
             f"{c['flagged_by_split']['held_out']}).",
             "- Fixture này là dev cho v5 (xem design_disclosure); verdict cao nhất là 'ứng viên (dev)'.", "",
             "## Held-out theo variant", "",
             "Chỉ số căn cứ theo bảng v1 (t1), bảng v2 (t2), profile của chính variant; ref = profile v1 + bảng v1.", "",
             "| Variant | Bảng | Card technique không căn cứ | Có technique có căn cứ | Phủ feature lệch | Phủ quan sát "
             "| Playbook phát hiện/phân tích |", "|---|---|---|---|---|---|---|"]
    for vid, v in report["variants"].items():
        if v["status"] != "ok":
            lines.append(f"| {vid} | - | {v['status']}: {v.get('reason', '')} | | | | |")
            continue
        h = v["metrics"]["held_out"]
        for block in ("grounding_t1", "grounding_t2", "grounding_ref"):
            g = h[block]
            lines.append(f"| {vid} | {block.split('_')[1]} | {_cell(g['unsupported_technique_rate'])} "
                         f"| {_cell(g['supported_technique_recall'])} | {_cell(g['feature_coverage'])} "
                         f"| {_cell(g['observation_coverage'])} | {_cell(g['response_detection_analysis'])} |")
    lines += ["", "| Variant | Technique trên Normal flag nhầm | p50/p95 ms | Card graph chỉ cạnh weak (bảng riêng) "
              "| Technique có căn cứ TB t1/t2 |", "|---|---|---|---|---|"]
    for vid, v in report["variants"].items():
        if v["status"] != "ok":
            continue
        h = v["metrics"]["held_out"]
        own = h["edges_own"]
        lines.append(f"| {vid} | {h['false_technique_rate']['count']}/{h['false_technique_rate']['n']} "
                     f"| {ev._fmt(h['latency_ms']['p50'])}/{ev._fmt(h['latency_ms']['p95'])} "
                     f"| {own['graph_added_weak_only']}/{own['graph_added_with_edge']} "
                     f"| {ev._fmt(h['edges_t1']['mean_supported_techniques'])}/"
                     f"{ev._fmt(h['edges_t2']['mean_supported_techniques'])} |")
    lines += ["", "## Verdict (luật khai báo trước, held-out, so với R9)", "",
              "| Variant | Xấu đi bảng v1 | Xấu đi bảng v2 | False technique | p95 ms | F1-F4 | Kết luận |",
              "|---|---|---|---|---|---|---|"]
    for vid, v in report["verdicts"].items():
        worse = v.get("worse_vs_parent", {})
        fc = v.get("firing_checks")
        fc_text = "-" if fc is None else ", ".join(f"{k} {'đạt' if ok else 'không đạt'}" for k, ok in fc.items())
        lines.append(f"| {vid} | {', '.join(worse.get('grounding_t1', [])) or '-'} "
                     f"| {', '.join(worse.get('grounding_t2', [])) or '-'} "
                     f"| {'đạt' if v.get('false_technique_ok') else 'không đạt'} ({v.get('false_technique_rate_delta_points')}) "
                     f"| {ev._fmt(v.get('p95_latency_ms'))} | {fc_text} | {v['verdict']} |")
    f = report["firing"]
    pop = f["populations"]["all"]
    lines += ["", f"## Tỷ lệ kích hoạt quan sát trên mọi event replay (n = {pop['n']}, không nhãn)", "",
              "| Observation | v1 | v2 | Flag held-out v1 | Flag held-out v2 |", "|---|---|---|---|---|"]
    held = f["populations"].get("flagged_held_out", {"n": 0, "observations": {}})
    for name, item in pop["observations"].items():
        hv = held["observations"].get(name, {"v1": 0, "v2": 0})
        lines.append(f"| {name} | {item['v1']} ({ev._fmt(ev._rate(item['v1'], pop['n']), True)}) "
                     f"| {item['v2']} ({ev._fmt(ev._rate(item['v2'], pop['n']), True)}) "
                     f"| {hv['v1']}/{held['n']} | {hv['v2']}/{held['n']} |")
    ch = f["checks"]
    lines += ["", f"Cờ chất lượng dữ liệu v2 (mọi event): {json.dumps(pop['data_quality_flags_v2'], ensure_ascii=False)}. "
                  f"Ngưỡng http_large_body v2: res_bdy_len > {f['large_body_threshold']} (p90 dbytes train).", "",
              f"- F1 high_rate_source cùng single_packet_probe: v1 {ch['F1']['v1']}/{ch['F1']['high_rate_source']['v1']}, "
              f"v2 {ch['F1']['v2']}/{ch['F1']['high_rate_source']['v2']} -> {'đạt' if ch['F1']['pass'] else 'không đạt'}.",
              f"- F2 http_large_body trong flow http_activity: v1 {ch['F2']['http_large_body_with_http']['v1']}/"
              f"{ch['F2']['http_activity']['v1']}, v2 {ch['F2']['http_large_body_with_http']['v2']}/"
              f"{ch['F2']['http_activity']['v2']} (trần {int(HTTP_LARGE_BODY_MAX_SHARE * 100)}%) -> "
              f"{'đạt' if ch['F2']['pass'] else 'không đạt'}{'' if ch['F2']['applicable'] else ' (không có flow HTTP)'}.",
              f"- F3 missing_ftp_http_fields: observation v1 {ch['F3']['observation_v1']}, v2 {ch['F3']['observation_v2']}, "
              f"cờ dữ liệu v2 {ch['F3']['data_quality_flag_v2']} -> {'đạt' if ch['F3']['pass'] else 'không đạt'}.",
              f"- F4 incomplete_handshake với proto khác tcp: v1 {ch['F4']['v1']}, v2 {ch['F4']['v2']} -> "
              f"{'đạt' if ch['F4']['pass'] else 'không đạt'}.", "", "## Giới hạn", ""]
    lines += [f"- {item}" for item in report["protocol"]["limits"]] + [""]
    path.write_text("\n".join(lines), encoding="utf-8")


def run(kb: Mapping[str, Any], fixture: Path, output_dir: Path, variant_ids: list[str], *, protocol: Mapping[str, Any],
        protocol_path: Path, adapter=None, quantiles_path: Path = ev.DEFAULT_QUANTILES, bundle_dir: Path | None = None,
        kb_sha256: str | None = None, label_loader=ev.load_ground_truth) -> dict:
    fixture, output_dir = Path(fixture), Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if protocol.get("status") != "declared_before_run" or protocol.get("adoption_rule", {}).get("version") != 5:
        raise ValueError("Cần protocol v5 ở trạng thái declared_before_run")
    configs = {vid: variant_defs.get(vid) for vid in variant_ids}
    for vid, cfg in configs.items():
        bad = [k for k in UNSUPPORTED_CONFIG if cfg.get(k)]
        if bad:
            raise ValueError(f"Protocol v5 không hỗ trợ variant {vid} có {', '.join(bad)}")
        if cfg.get("profiler_rules", "v1") not in PROFILER_RULES or cfg.get("edges", "v1") not in EDGE_TABLES:
            raise ValueError(f"profiler_rules/edges của {vid} không hỗ trợ")
    quantiles = json.loads(Path(quantiles_path).read_text(encoding="utf-8"))
    if adapter is None:
        from ml.adapter import PredictionAdapter
        adapter = PredictionAdapter(bundle_dir=bundle_dir or ev.ROOT / "ml" / "bundle")
    if getattr(adapter, "threshold", None) is None:
        raise RuntimeError("Bundle chưa có ngưỡng production")

    # Pha 1: replay không nhãn, chấm score, giữ alert; tỷ lệ kích hoạt từ features.
    events = ev.load_replay(fixture)
    flagged, counts = ev.score_events(events, adapter)
    counts.pop("score_by_event")
    flagged_ids = [e for e, _ in flagged]
    ids_by_split = {s: [e for e in flagged_ids if ev.split_of(e) == s] for s in ev.SPLITS}
    counts["flagged_by_split"] = {s: len(v) for s, v in ids_by_split.items()}
    firing = firing_report(events, ids_by_split, quantiles)

    # Pha 2: profile + retrieve.
    indices = {t: EdgeTableIndex(kb, t) for t in EDGE_TABLES}
    profiles: dict[str, dict[str, dict]] = {r: {} for r in PROFILER_RULES}
    results: dict[str, dict] = {v: {} for v in variant_ids}
    started_all = time.perf_counter()
    for event_id, features in flagged:
        prof_ms = {}
        for rules in PROFILER_RULES:
            t = time.perf_counter()
            profiles[rules][event_id] = profiler_v2.profile_for(rules)(features, quantiles)
            prof_ms[rules] = (time.perf_counter() - t) * 1000
        for vid in variant_ids:
            cfg = configs[vid]
            rules, table = cfg.get("profiler_rules", "v1"), cfg.get("edges", "v1")
            try:
                out = retrievers.retrieve(features, profiles[rules][event_id], indices[table], cfg,
                                          index=indices[table])
                out["latency_ms"] = round(prof_ms[rules] + out["timings_ms"]["total"], 3)
            except Exception as exc:  # lỗi theo event vẫn giữ trong mẫu số
                out = {"error": type(exc).__name__, "slots": {s: [] for s in retrievers.SLOTS}, "flat": [],
                       "abstained": False, "abstain_score": None, "graph_added": {}}
            results[vid][event_id] = out
    retrieval_s = round(time.perf_counter() - started_all, 3)

    # Pha 3: nhãn chỉ đọc từ đây.
    labels = label_loader(fixture)
    missing = [e for e in flagged_ids if e not in labels]
    if missing:
        raise ValueError(f"{len(missing)} event được flag thiếu ground truth")
    counts["flagged_attack_by_split"] = {s: sum(labels[e]["label"] for e in v) for s, v in ids_by_split.items()}

    report_variants = {}
    for vid in variant_ids:
        cfg = configs[vid]
        own = profiles[cfg.get("profiler_rules", "v1")]
        own_table = indices[cfg.get("edges", "v1")]
        metrics = {}
        for split in ev.SPLITS:
            ids = ids_by_split[split]
            base = ev.compute_metrics(results[vid], ids, labels, indices["v2"])
            metrics[split] = {
                "n_flagged": base["n_flagged"], "n_attack": base["n_attack"], "n_normal": base["n_normal"],
                "false_technique_rate": base["false_technique_rate"], "latency_ms": base["latency_ms"],
                "errors": base["errors"], "slot_coverage": base["slot_coverage"],
                "grounding_t1": ev.compute_grounding(results[vid], ids, own, indices["v1"]),
                "grounding_t2": ev.compute_grounding(results[vid], ids, own, indices["v2"]),
                "grounding_ref": ev.compute_grounding(results[vid], ids, profiles["v1"], indices["v1"]),
                "edges_t1": edge_descriptive(results[vid], ids, own, indices["v1"]),
                "edges_t2": edge_descriptive(results[vid], ids, own, indices["v2"]),
                "edges_own": edge_descriptive(results[vid], ids, own, own_table),
                "descriptive_category": {"technique_hit": base["technique_hit"], "specific_hit": base["specific_hit"]},
            }
        report_variants[vid] = {"status": "ok", "technique": cfg["technique"], "extends": cfg["extends"],
                                "paper": cfg["paper"],
                                "config": {k: v for k, v in cfg.items() if k not in {"paper", "note", "technique"}},
                                "metrics": metrics}

    adoption = protocol["adoption_rule"]
    verdicts = {}
    for vid in variant_ids:
        parent = configs[vid]["extends"]
        if parent is None or configs[vid].get("protocol") != "v5":  # R9 là gốc của v5 (extends R6 thuộc v3)
            continue
        child_m = report_variants[vid]["metrics"]["held_out"]
        parent_m = report_variants.get(parent, {}).get("metrics", {}).get("held_out")
        checks = firing["checks"] if configs[vid].get("profiler_rules", "v1") == "v2" else None
        verdicts[vid] = {"extends": parent, "technique": configs[vid]["technique"],
                         **verdict_v5(child_m, parent_m, adoption, checks)}

    report = {
        "report_version": "rag-lab-report-v5",
        "git_commit": ev._git_commit(),
        "protocol": {**protocol, "sha256": ev.sha256_file(Path(protocol_path))},
        "kb": {"kb_version": kb.get("kb_version"), "sha256": kb_sha256 or "in-memory", "cards": len(kb["cards"]),
               "by_kind": dict(Counter(c["kind"] for c in kb["cards"])),
               "graph_edges": len(kb.get("graph", {}).get("edges", [])),
               "edges_v2": bool(kb.get("edges_v2")),
               "edges_v2_table_sha256": (kb.get("edges_v2") or {}).get("sha256"),
               "edges_v2_extra_cards": list(indices["v2"].extra_ids)},
        "fixture": {"path": fixture.as_posix() if not fixture.is_absolute() else fixture.name,
                    "manifest": {k: ev._manifest(fixture).get(k) for k in ("replay_sha256", "ground_truth_sha256", "run_id")}},
        "model": {"model_version": getattr(adapter, "model_version", "unknown"), "threshold": adapter.threshold,
                  "threshold_source": getattr(adapter, "threshold_source", "unknown")},
        "environment": {"python": platform.python_version(), "platform": platform.system(),
                        "ci": bool(os.environ.get("GITHUB_ACTIONS"))},
        "index_build_ms": {t: i.build_ms for t, i in indices.items()},
        "retrieval_wall_s": retrieval_s,
        "counts": counts,
        "split_rule": protocol["split"]["rule"],
        "firing": firing,
        "variants": report_variants,
        "verdicts": verdicts,
    }
    (output_dir / "rag-lab-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                    encoding="utf-8")
    with (output_dir / "retrievals.jsonl").open("w", encoding="utf-8") as stream:
        for vid in variant_ids:
            rules = configs[vid].get("profiler_rules", "v1")
            for event_id in flagged_ids:
                r = results[vid][event_id]
                stream.write(json.dumps({"variant": vid, "event_id": event_id, "split": ev.split_of(event_id),
                                         "slots": r["slots"], "graph_added": r.get("graph_added"),
                                         "error": r.get("error"), "latency_ms": r.get("latency_ms"),
                                         "profiler_rules": rules,
                                         "observations": [o["name"] for o in profiles[rules][event_id]["observations"]]},
                                        ensure_ascii=False) + "\n")
    write_summary(report, output_dir / "summary.md")
    return report
