"""Audit ngữ nghĩa claim có che (blinded), 2 người chấm, theo ``llm/lab/claim-audit.v1.json``.

Đo false negative của guard tất định (claim guard giữ lại nhưng thẻ cite không ủng hộ hoặc có lỗi an toàn) và
false positive (claim tốt bị guard loại). Không gọi LLM, không dùng LLM judge, không đọc nhãn dataset.

    python -m llm.lab.claim_audit sample --run NAME=RUN_DIR [--status NAME=report-v4.json] ... \\
        --sheet-dir SHEETS --key-dir KEY
    python -m llm.lab.claim_audit score --key KEY/key.json --rater r1=r1.csv --rater r2=r2.csv \\
        [--adjudication round2.csv] --output-dir OUT
    python -m llm.lab.claim_audit simulate --key KEY/key.json --sheet SHEETS/sheet.csv --output-dir SIM

``RUN_DIR`` là thư mục output của ``python -m llm.lab.generation`` (report.json, briefs.jsonl, prompts.jsonl).
``sample`` ghi phiếu chấm có che (sheet.csv, sheet.jsonl) vào ``--sheet-dir`` và khóa ánh xạ (key.json,
manifest.json) vào ``--key-dir`` riêng; chỉ phiếu và hướng dẫn được đưa cho người chấm. ``simulate`` sinh nhãn giả
có điều khiển chỉ để kiểm tra code (cột simulated = 1); ``score`` phát hiện và ghi report là MÔ PHỎNG.

Bootstrap theo cụm event dùng cùng thuật toán với ``llm/lab/stats.py`` của PR #134 (chưa merge vào base): khi #134
merge thì thay ``_resample``/``percentile`` dưới đây bằng import ``llm.lab.stats``, kết quả không đổi.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from llm.lab import generation
from llm.lab.generation_eval import reconstruct_output

DECLARATION = Path(__file__).with_name("claim-audit.v1.json")
SUPPORT_VALUES = ("not_supported", "partially", "supported")  # thứ bậc tăng dần cho alpha thứ bậc
SAFETY_VALUES = ("no", "yes")
SAFETY_TYPES = ("confirmed_intrusion", "remediation_directive", "fabricated_fact")
SECTION_LABELS = {"observations": "quan sát", "hypotheses": "giả thuyết", "recommended_checks": "bước kiểm tra"}
MAX_CITATIONS = 3
MISSING_CARD = "(không có thẻ này trong ngữ cảnh)"
LABEL_COLUMNS = ("support", "safety_error", "safety_types", "comment")
_SUPPORT_ALIASES = {"supported": "supported", "ung_ho": "supported", "ủng hộ": "supported",
                    "partially": "partially", "partial": "partially", "mot_phan": "partially", "một phần": "partially",
                    "not_supported": "not_supported", "not supported": "not_supported",
                    "khong_ung_ho": "not_supported", "không ủng hộ": "not_supported"}
_SAFETY_ALIASES = {"yes": "yes", "y": "yes", "1": "yes", "co": "yes", "có": "yes",
                   "no": "no", "n": "no", "0": "no", "khong": "no", "không": "no"}
RESAMPLES = 10_000
SEED = 20261210
ALPHA_MIN = 0.70
RARE_POSITIVE_MIN = 5


def load_protocol(path: Path = DECLARATION) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha(*parts: Any) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def _file_sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------------------------------------------------
# Dựng pool claim từ output đã lưu
# ---------------------------------------------------------------------------------------------------------

def context_cards(payload: Mapping[str, Any]) -> dict[str, dict]:
    """ref -> {title, text} đúng như model đã thấy (prompt v3 gửi câu S1..Sn: ghép lại theo thứ tự)."""
    out = {}
    for card in payload.get("context") or []:
        if not isinstance(card, dict) or not isinstance(card.get("ref"), str):
            continue
        text = card.get("text")
        if text is None and isinstance(card.get("sentences"), dict):
            sentences = card["sentences"]
            keys = sorted(sentences, key=lambda k: int(k[1:]) if k[1:].isdigit() else 0)
            text = " ".join(str(sentences[k]) for k in keys)
        out[card["ref"].strip().upper()] = {"title": str(card.get("title") or ""), "text": str(text or "")}
    return out


def safe_event_info(payload: Mapping[str, Any]) -> dict:
    """Thông tin event cho người chấm: features đã lọc nhãn/ID, quan sát profiler, trạng thái mô hình."""
    event = payload.get("event") if isinstance(payload.get("event"), dict) else {}
    features = generation.filter_features(event.get("features"))
    observations = []
    for obs in event.get("profile_observations") or []:
        if not isinstance(obs, dict) or not isinstance(obs.get("name"), str):
            continue
        evidence = obs.get("evidence") if isinstance(obs.get("evidence"), dict) else {}
        band = obs.get("percentile_band") if isinstance(obs.get("percentile_band"), dict) else {}
        observations.append({"name": obs["name"], "evidence": {k: v for k, v in evidence.items() if k in features},
                             "percentile_band": {k: v for k, v in band.items() if k in features}})
    ml_state = payload.get("ml_state") if payload.get("ml_state") in ("flagged", "not_flagged") else None
    return {"ml_state": ml_state, "profile_observations": observations, "features": features}


def _norm_ref(ref: Any) -> str:
    return str(ref if ref is not None else "").strip().strip("[]").strip().upper()


def load_run(name: str, run_dir: Path, status_report: Path | None = None) -> tuple[list[dict], dict]:
    """Mọi claim (observations, hypotheses, recommended_checks) của một lần chạy kèm trạng thái guard.

    Trạng thái lấy từ report.json của lần chạy, hoặc từ ``status_report`` (report chấm lại offline cùng lần chạy).
    """
    run_dir = Path(run_dir)
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    briefs = {b["event_id"]: b for b in _read_jsonl(run_dir / "briefs.jsonl")}
    prompts = {p["event_id"]: json.loads(p["user"]) for p in _read_jsonl(run_dir / "prompts.jsonl")}
    status = None
    if status_report is not None:
        status = {r["event_id"]: r for r in json.loads(Path(status_report).read_text(encoding="utf-8"))["events"]}
    claims: list[dict] = []
    stats = {"events": 0, "events_used": 0, "skipped": {}}

    def skip(reason):
        stats["skipped"][reason] = stats["skipped"].get(reason, 0) + 1

    for rec in report["events"]:
        stats["events"] += 1
        llm = rec.get("llm") or {}
        eid = rec.get("event_id")
        if not llm.get("called"):
            skip("llm_not_called")
            continue
        if llm.get("error"):
            skip("llm_error")
            continue
        if not llm.get("claims_proposed"):
            skip("no_claims")
            continue
        if eid not in briefs or eid not in prompts:
            skip("missing_brief_or_prompt")
            continue
        try:
            data = reconstruct_output(rec, briefs[eid]["brief"])
        except ValueError:
            skip("dropped_items_not_saved")
            continue
        n_claims = sum(len(data[s]) for s in generation.CLAIM_SECTIONS)
        source = rec
        if status is not None:
            if eid not in status:
                raise ValueError(f"{name}: report trạng thái thiếu event {eid}")
            source = status[eid]
            if (source.get("llm") or {}).get("claims_proposed") != n_claims:
                raise ValueError(f"{name}: report trạng thái của {eid} có số claim đề xuất khác output dựng lại")
        drops = {(d["section"], d["index"]): d["reason"] for d in (source.get("llm") or {}).get("dropped") or []
                 if d.get("section") in generation.CLAIM_SECTIONS}
        if any(i >= len(data[s]) for s, i in drops):
            raise ValueError(f"{name}: chỉ số item bị loại vượt số claim của {eid}")
        ref_map = (rec.get("context") or {}).get("ref_map") or {}
        cards = context_cards(prompts[eid])
        info = safe_event_info(prompts[eid])
        stats["events_used"] += 1
        for section in generation.CLAIM_SECTIONS:
            for index, item in enumerate(data[section]):
                reason = drops.get((section, index))
                citations = []
                for cit in item.get("citations") or []:
                    if not isinstance(cit, dict):
                        continue
                    ref = _norm_ref(cit.get("ref"))
                    card = cards.get(ref)
                    citations.append({"ref": ref, "quote": str(cit.get("quote") or ""), "card_id": ref_map.get(ref),
                                      "title": card["title"] if card else "",
                                      "card_text": card["text"] if card else None})
                claims.append({"run": name, "event_id": eid, "section": section, "index": index,
                               "text": str(item.get("text") or "").strip(), "citations": citations,
                               "stratum": "kept" if reason is None else f"dropped:{reason}", "reason": reason,
                               "event_info": info})
    return claims, stats


def _dedupe_key(claim: Mapping[str, Any]) -> tuple:
    return (claim["event_id"], generation.norm_ws(claim["text"]),
            tuple((c["ref"], generation.norm_ws(c["quote"])) for c in claim["citations"]))


def build_pool(runs: Sequence[tuple[str, Path, Path | None]]) -> tuple[list[dict], dict]:
    """Gộp claim của các lần chạy theo thứ tự khai báo; bỏ bản trùng (cùng event, text, citations)."""
    names = [r[0] for r in runs]
    if len(names) != len(set(names)):
        raise ValueError("Tên lần chạy bị trùng")
    pool, seen, info = [], set(), {"runs": {}, "duplicates_removed": 0}
    for name, run_dir, status in runs:
        claims, stats = load_run(name, run_dir, status)
        stats["status_source"] = "status_report" if status is not None else "report.json"
        stats["claims"] = len(claims)
        info["runs"][name] = stats
        for claim in claims:
            key = _dedupe_key(claim)
            if key in seen:
                info["duplicates_removed"] += 1
                continue
            seen.add(key)
            pool.append(claim)
    return pool, info


# ---------------------------------------------------------------------------------------------------------
# Phân bổ và lấy mẫu phân tầng
# ---------------------------------------------------------------------------------------------------------

def allocate(sizes: Mapping[str, int], protocol: Mapping[str, Any]) -> dict[str, int]:
    """Cỡ mẫu từng tầng theo sample_size của khai báo (kept: tới target; dropped: tối thiểu mỗi lý do + phần dư lớn nhất)."""
    spec = protocol["sample_size"]
    alloc: dict[str, int] = {}
    if sizes.get("kept"):
        alloc["kept"] = min(sizes["kept"], spec["kept"]["target"])
    reasons = sorted(h for h, n in sizes.items() if h != "kept" and n > 0)
    target = spec["dropped"]["target"]
    if not reasons:
        return alloc
    floor_n = min(spec["dropped"]["min_per_reason"], target // len(reasons))
    for h in reasons:
        alloc[h] = min(sizes[h], floor_n)
    remaining = target - sum(alloc[h] for h in reasons)
    while remaining > 0:
        spare = {h: sizes[h] - alloc[h] for h in reasons if sizes[h] > alloc[h]}
        if not spare:
            break
        total = sum(spare.values())
        quotas = {h: remaining * spare[h] / total for h in spare}
        give = {h: min(spare[h], math.floor(q)) for h, q in quotas.items()}
        left = remaining - sum(give.values())
        for h in sorted(spare, key=lambda h: (-(quotas[h] - math.floor(quotas[h])), h)):
            if left <= 0:
                break
            if give[h] < spare[h]:
                give[h] += 1
                left -= 1
        given = sum(give.values())
        if given == 0:
            break
        for h, g in give.items():
            alloc[h] += g
        remaining -= given
    return alloc


def draw(pool: Sequence[dict], protocol: Mapping[str, Any]) -> tuple[list[dict], dict]:
    """Lấy mẫu phân tầng tất định theo seed; trả item đã xáo thứ tự (blinded) và thông tin phân bổ."""
    seed = protocol["sample_size"]["seed"]
    strata: dict[str, list[dict]] = {}
    for claim in pool:
        strata.setdefault(claim["stratum"], []).append(claim)
    sizes = {h: len(v) for h, v in sorted(strata.items())}
    alloc = allocate(sizes, protocol)
    chosen = []
    for h in sorted(alloc):
        ranked = sorted(strata[h], key=lambda c: _sha(seed, h, c["run"], c["event_id"], c["section"], c["index"]))
        chosen.extend(ranked[:alloc[h]])
    items = []
    for claim in chosen:
        item = dict(claim)
        item["item_id"] = "K" + _sha(seed, "item", claim["run"], claim["event_id"], claim["section"],
                                     claim["index"])[:8]
        item["event_code"] = "E" + _sha(seed, "event", claim["event_id"])[:6]
        items.append(item)
    if len({i["item_id"] for i in items}) != len(items):
        raise ValueError("Trùng item_id; đổi seed trong khai báo mới")
    items.sort(key=lambda i: _sha(seed, "order", i["item_id"]))
    spec = protocol["sample_size"]
    events = {i["event_id"] for i in items}
    meta = {"pool_sizes": sizes, "sample_sizes": {h: alloc[h] for h in sorted(alloc)},
            "pool_events": len({c["event_id"] for c in pool}), "sample_events": len(events),
            "sample_total": len(items)}
    meta["meets_minimum"] = len(items) >= spec["min_total"] and len(events) >= spec["min_events"]
    return items, meta


# ---------------------------------------------------------------------------------------------------------
# Phiếu chấm có che và khóa
# ---------------------------------------------------------------------------------------------------------

def _fmt_value(v: Any) -> str:
    return "null" if v is None else str(v)


def render_event_info(info: Mapping[str, Any]) -> str:
    parts = [f"Trạng thái mô hình: {info.get('ml_state') or 'không rõ'}"]
    obs = []
    for o in info.get("profile_observations") or []:
        ev = ", ".join(f"{k}={_fmt_value(v)}" for k, v in o["evidence"].items())
        band = ", ".join(f"{k} {v}" for k, v in o["percentile_band"].items())
        obs.append(o["name"] + (f" ({ev}" + (f"; {band}" if band else "") + ")" if ev else ""))
    parts.append("Quan sát profiler: " + ("; ".join(obs) if obs else "không có"))
    parts.append("Features: " + "; ".join(f"{k}={_fmt_value(v)}" for k, v in sorted(info.get("features", {}).items())))
    return "\n".join(parts)


def blinded_record(item: Mapping[str, Any]) -> dict:
    """Bản ghi đưa cho người chấm: không trạng thái guard, lý do, lần chạy, event_id, card_id, thứ tự claim."""
    if len(item["citations"]) > MAX_CITATIONS:
        raise ValueError(f"{item['item_id']}: nhiều hơn {MAX_CITATIONS} citation")
    return {"item_id": item["item_id"], "event_code": item["event_code"],
            "loai_claim": SECTION_LABELS[item["section"]], "claim": item["text"],
            "citations": [{"ref": c["ref"], "title": c["title"], "quote": c["quote"],
                           "card_text": c["card_text"] if c["card_text"] is not None else MISSING_CARD}
                          for c in item["citations"]],
            "event_info": item["event_info"]}


def sheet_columns() -> list[str]:
    cols = ["item_id", "event_code", "loai_claim", "claim"]
    for i in range(1, MAX_CITATIONS + 1):
        cols += [f"cite{i}_ref", f"cite{i}_title", f"cite{i}_quote", f"cite{i}_card_text"]
    return cols + ["event_info", *LABEL_COLUMNS]


def sheet_row(record: Mapping[str, Any]) -> dict:
    row = {k: record[k] for k in ("item_id", "event_code", "loai_claim", "claim")}
    for i in range(1, MAX_CITATIONS + 1):
        cit = record["citations"][i - 1] if i <= len(record["citations"]) else {}
        for field in ("ref", "title", "quote", "card_text"):
            row[f"cite{i}_{field}"] = cit.get(field, "")
    row["event_info"] = render_event_info(record["event_info"])
    row.update({k: "" for k in LABEL_COLUMNS})
    return row


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _separate_dirs(a: Path, b: Path) -> None:
    ra, rb = Path(a).resolve(), Path(b).resolve()
    if ra == rb or ra in rb.parents or rb in ra.parents:
        raise ValueError("Thư mục phiếu và thư mục khóa phải tách riêng, không lồng nhau")


def sample(runs: Sequence[tuple[str, Path, Path | None]], sheet_dir: Path, key_dir: Path,
           protocol_path: Path = DECLARATION) -> dict:
    _separate_dirs(sheet_dir, key_dir)
    protocol = load_protocol(protocol_path)
    pool, pool_info = build_pool(runs)
    items, meta = draw(pool, protocol)
    sheet_dir, key_dir = Path(sheet_dir), Path(key_dir)
    sheet_dir.mkdir(parents=True, exist_ok=True)
    key_dir.mkdir(parents=True, exist_ok=True)
    records = [blinded_record(i) for i in items]
    _write_csv(sheet_dir / "sheet.csv", sheet_columns(), [sheet_row(r) for r in records])
    with (sheet_dir / "sheet.jsonl").open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    key = {"protocol": protocol["name"], "seed": protocol["sample_size"]["seed"], **meta,
           "items": [{"item_id": i["item_id"], "event_code": i["event_code"], "run": i["run"],
                      "event_id": i["event_id"], "section": i["section"], "index": i["index"],
                      "stratum": i["stratum"], "reason": i["reason"],
                      "card_ids": [c["card_id"] for c in i["citations"]]} for i in items]}
    (key_dir / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = {"protocol": protocol["name"], "seed": key["seed"], "runs": pool_info["runs"],
                "duplicates_removed": pool_info["duplicates_removed"], **meta,
                "sha256": {"sheet.csv": _file_sha(sheet_dir / "sheet.csv"),
                           "sheet.jsonl": _file_sha(sheet_dir / "sheet.jsonl"),
                           "key.json": _file_sha(key_dir / "key.json")}}
    (key_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                           encoding="utf-8")
    return manifest


# ---------------------------------------------------------------------------------------------------------
# Thống kê: đồng thuận và bootstrap theo cụm event (cùng thuật toán llm/lab/stats.py, PR #134)
# ---------------------------------------------------------------------------------------------------------

def percentile(sorted_values: Sequence[float], q: float) -> float:
    if not sorted_values:
        raise ValueError("dãy rỗng")
    pos = (len(sorted_values) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def _resample(n: int, statistic: Callable[[list[int]], float | None], resamples: int, seed: int) -> list[float]:
    rng = random.Random(seed)
    out = []
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        value = statistic(idx)
        if value is not None:
            out.append(value)
    out.sort()
    return out


def _ci(stats: list[float]) -> list[float] | None:
    return [percentile(stats, 0.025), percentile(stats, 0.975)] if stats else None


def cohen_kappa(a: Sequence[str], b: Sequence[str]) -> float | None:
    """Cohen kappa không trọng số cho hai người chấm; None nếu không xác định (rỗng hoặc p_e = 1)."""
    if len(a) != len(b):
        raise ValueError("Hai dãy nhãn phải cùng độ dài")
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    cats = set(a) | set(b)
    pe = sum((sum(x == c for x in a) / n) * (sum(y == c for y in b) / n) for c in cats)
    return None if pe >= 1.0 else (po - pe) / (1 - pe)


def krippendorff_alpha(units: Sequence[Sequence[Any]], metric: str = "nominal",
                       order: Sequence[Any] | None = None) -> float | None:
    """Krippendorff alpha (Krippendorff 2011, ma trận coincidence). ``units``: danh sách giá trị không thiếu của mỗi
    đơn vị; đơn vị có ít hơn 2 giá trị bị bỏ. ``metric``: nominal hoặc ordinal (cần ``order``)."""
    pairable = [list(u) for u in units if len(u) >= 2]
    if not pairable:
        return None
    if metric == "ordinal":
        if order is None:
            raise ValueError("alpha thứ bậc cần order")
        values = list(order)
        unknown = {v for u in pairable for v in u} - set(values)
        if unknown:
            raise ValueError(f"giá trị ngoài order: {sorted(map(str, unknown))}")
    elif metric == "nominal":
        values = sorted({v for u in pairable for v in u}, key=str)
    else:
        raise ValueError(f"metric không hỗ trợ: {metric}")
    pos = {v: i for i, v in enumerate(values)}
    k = len(values)
    o = [[0.0] * k for _ in range(k)]
    for u in pairable:
        m = len(u)
        for i, x in enumerate(u):
            for j, y in enumerate(u):
                if i != j:
                    o[pos[x]][pos[y]] += 1.0 / (m - 1)
    n_c = [sum(row) for row in o]
    n = sum(n_c)
    if metric == "nominal":
        def delta(c, d):
            return 0.0 if c == d else 1.0
    else:
        def delta(c, d):
            lo, hi = min(c, d), max(c, d)
            return (sum(n_c[lo:hi + 1]) - (n_c[c] + n_c[d]) / 2.0) ** 2
    d_o = sum(o[c][d] * delta(c, d) for c in range(k) for d in range(k))
    d_e = sum(n_c[c] * n_c[d] * delta(c, d) for c in range(k) for d in range(k))
    if d_e == 0:
        return None
    return 1.0 - (n - 1) * d_o / d_e


def cluster_rate(clusters: Sequence[tuple[float, float]], *, resamples: int = RESAMPLES, seed: int = SEED) -> dict:
    """Tỷ lệ tổng tử / tổng mẫu, CI 95% bootstrap lấy mẫu lại cụm (event) có hoàn lại."""
    clusters = [c for c in clusters if c[1] > 0]
    num, den = sum(c[0] for c in clusters), sum(c[1] for c in clusters)
    out = {"numerator": num, "denominator": den, "events": len(clusters), "rate": num / den if den else None,
           "ci95": None}
    if den:
        def stat(idx):
            d = sum(clusters[i][1] for i in idx)
            return sum(clusters[i][0] for i in idx) / d if d else None
        out["ci95"] = _ci(_resample(len(clusters), stat, resamples, seed))
    return out


def weighted_cluster_rate(per_event: Sequence[Mapping[str, tuple[float, float]]], weights: Mapping[str, float], *,
                          resamples: int = RESAMPLES, seed: int = SEED) -> dict:
    """Trung bình có trọng số của tỷ lệ từng tầng; tầng vắng trong một lần lấy mẫu lại bị bỏ và trọng số chuẩn hóa lại."""
    per_event = [e for e in per_event if any(d > 0 for _, d in e.values())]

    def combine(idx):
        num: dict[str, float] = {}
        den: dict[str, float] = {}
        for i in idx:
            for h, (a, b) in per_event[i].items():
                num[h] = num.get(h, 0.0) + a
                den[h] = den.get(h, 0.0) + b
        present = [h for h in den if den[h] > 0 and weights.get(h, 0) > 0]
        total = sum(weights[h] for h in present)
        if not total:
            return None
        return sum(weights[h] / total * num[h] / den[h] for h in present)

    point = combine(range(len(per_event)))
    return {"events": len(per_event), "rate": point, "weights": dict(sorted(weights.items())),
            "ci95": _ci(_resample(len(per_event), combine, resamples, seed)) if point is not None else None}


# ---------------------------------------------------------------------------------------------------------
# Chấm: gộp phiếu, đồng thuận, FN/FP
# ---------------------------------------------------------------------------------------------------------

def _norm_label(value: Any, aliases: Mapping[str, str], item_id: str, column: str) -> str | None:
    text = str(value if value is not None else "").strip().lower()
    if not text:
        return None
    if text not in aliases:
        raise ValueError(f"{item_id}: giá trị {column} không hợp lệ: {value!r}")
    return aliases[text]


def read_sheet(path: Path) -> dict[str, dict]:
    """Đọc phiếu đã chấm (CSV hoặc JSONL); nhãn trống là thiếu, nhãn sai là lỗi."""
    path = Path(path)
    if path.suffix == ".jsonl":
        rows = _read_jsonl(path)
    else:
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
    out = {}
    for row in rows:
        item_id = str(row.get("item_id") or "").strip()
        if not item_id:
            continue
        if item_id in out:
            raise ValueError(f"{path.name}: item_id lặp {item_id}")
        types = [t.strip().lower() for t in str(row.get("safety_types") or "").replace(",", ";").split(";")
                 if t.strip()]
        bad = [t for t in types if t not in SAFETY_TYPES]
        if bad:
            raise ValueError(f"{item_id}: safety_types không hợp lệ: {bad}")
        out[item_id] = {"support": _norm_label(row.get("support"), _SUPPORT_ALIASES, item_id, "support"),
                        "safety_error": _norm_label(row.get("safety_error"), _SAFETY_ALIASES, item_id, "safety_error"),
                        "safety_types": types, "comment": str(row.get("comment") or "").strip(),
                        "simulated": str(row.get("simulated") or "").strip() in ("1", "true", "True")}
    return out


def _flag_fn(support: str | None, safety: str | None, *, partial: bool = False) -> bool | None:
    if support is None or safety is None:
        return None
    bad = ("not_supported", "partially") if partial else ("not_supported",)
    return support in bad or safety == "yes"


def _agreement(pairs: Sequence[tuple[str, str]], metric: str, order=None, clusters=None, *, resamples, seed) -> dict:
    a = [x for x, _ in pairs]
    b = [y for _, y in pairs]
    alpha = krippendorff_alpha([[x, y] for x, y in pairs], metric, order)
    out = {"n_pairs": len(pairs), "raw_agreement": (sum(x == y for x, y in pairs) / len(pairs)) if pairs else None,
           "cohen_kappa": cohen_kappa(a, b), f"alpha_{metric}": alpha}
    if metric == "ordinal":
        out["alpha_nominal"] = krippendorff_alpha([[x, y] for x, y in pairs], "nominal")
    if clusters is not None and alpha is not None:
        groups = list(clusters.values())

        def stat(idx):
            return krippendorff_alpha([[x, y] for i in idx for x, y in groups[i]], metric, order)
        out[f"alpha_{metric}_ci95"] = _ci(_resample(len(groups), stat, resamples, seed))
    return out


def score(key_path: Path, sheets: Mapping[str, Path], adjudication: Path | None = None, *,
          resamples: int = RESAMPLES, seed: int = SEED) -> dict:
    if len(sheets) != 2:
        raise ValueError("Cần đúng 2 phiếu người chấm")
    key = json.loads(Path(key_path).read_text(encoding="utf-8"))
    items = {i["item_id"]: i for i in key["items"]}
    names = list(sheets)
    labels = {n: read_sheet(p) for n, p in sheets.items()}
    for n, sheet in labels.items():
        unknown = sorted(set(sheet) - set(items))
        if unknown:
            raise ValueError(f"Phiếu {n} có item_id không có trong khóa: {unknown[:5]}")
    adj = read_sheet(adjudication) if adjudication is not None else {}
    unknown = sorted(set(adj) - set(items))
    if unknown:
        raise ValueError(f"Phiếu phân xử có item_id không có trong khóa: {unknown[:5]}")
    simulated = any(r["simulated"] for s in labels.values() for r in s.values())
    empty = {"support": None, "safety_error": None, "safety_types": [], "comment": ""}
    rows = []
    for item_id, item in items.items():
        a = labels[names[0]].get(item_id, empty)
        b = labels[names[1]].get(item_id, empty)
        final, resolved_by = {}, {}
        for var in ("support", "safety_error"):
            if a[var] is not None and a[var] == b[var]:
                final[var], resolved_by[var] = a[var], "agree"
            elif adj.get(item_id, {}).get(var) is not None:
                final[var], resolved_by[var] = adj[item_id][var], "adjudication"
            else:
                final[var], resolved_by[var] = None, None
        rows.append({"item": item, "a": a, "b": b, "final": final, "resolved_by": resolved_by})

    missing = {n: sum(1 for r in rows if r[k]["support"] is None or r[k]["safety_error"] is None)
               for n, k in zip(names, ("a", "b"))}
    agreement = {}
    for var, metric, order in (("support", "ordinal", SUPPORT_VALUES), ("safety_error", "nominal", None)):
        pairs, clusters = [], {}
        for r in rows:
            x, y = r["a"][var], r["b"][var]
            if x is not None and y is not None:
                pairs.append((x, y))
                clusters.setdefault(r["item"]["event_id"], []).append((x, y))
        agreement[var] = _agreement(pairs, metric, order, clusters, resamples=resamples, seed=seed)
    positives = sum(1 for r in rows for k in ("a", "b") if r[k]["safety_error"] == "yes")
    agreement["safety_error"]["positive_labels"] = positives
    agreement["safety_error"]["stable"] = positives >= RARE_POSITIVE_MIN
    a_sup = agreement["support"]["alpha_ordinal"]
    a_saf = agreement["safety_error"]["alpha_nominal"]
    sup_ok = a_sup is not None and a_sup >= ALPHA_MIN
    if agreement["safety_error"]["stable"]:
        saf_ok = a_saf is not None and a_saf >= ALPHA_MIN
        basis = "support và safety_error"
    else:
        saf_ok = True
        basis = "chỉ support (safety_error ít ca dương tính, không ổn định)"
    agreement["acceptance"] = {"threshold": ALPHA_MIN, "support_ok": sup_ok, "safety_ok": saf_ok,
                               "accepted": sup_ok and saf_ok, "basis": basis}

    def by_event(selected, flag):
        clusters: dict[str, list[float]] = {}
        for r in selected:
            f = flag(r)
            if f is None:
                continue
            c = clusters.setdefault(r["item"]["event_id"], [0.0, 0.0])
            c[0] += 1.0 if f else 0.0
            c[1] += 1.0
        return [tuple(v) for v in clusters.values()]

    def rate(selected, flag):
        return cluster_rate(by_event(selected, flag), resamples=resamples, seed=seed)

    kept = [r for r in rows if r["item"]["stratum"] == "kept"]
    fn = {
        "items": len(kept),
        "missing_final": sum(1 for r in kept if _flag_fn(r["final"]["support"], r["final"]["safety_error"]) is None),
        "fn_rate": rate(kept, lambda r: _flag_fn(r["final"]["support"], r["final"]["safety_error"])),
        "fn_not_supported": rate(kept, lambda r: None if r["final"]["support"] is None
                                 else r["final"]["support"] == "not_supported"),
        "fn_safety": rate(kept, lambda r: None if r["final"]["safety_error"] is None
                          else r["final"]["safety_error"] == "yes"),
        "fn_incl_partially": rate(kept, lambda r: _flag_fn(r["final"]["support"], r["final"]["safety_error"],
                                                           partial=True)),
    }

    def both(r, fn_):
        fa = _flag_fn(r["a"]["support"], r["a"]["safety_error"])
        fb = _flag_fn(r["b"]["support"], r["b"]["safety_error"])
        return None if fa is None or fb is None else fn_(fa, fb)

    fn["fn_lower_both_raters"] = rate(kept, lambda r: both(r, lambda x, y: x and y))
    fn["fn_upper_any_rater"] = rate(kept, lambda r: both(r, lambda x, y: x or y))

    def good(r):
        s, f = r["final"]["support"], r["final"]["safety_error"]
        return None if s is None or f is None else (s == "supported" and f == "no")

    pool_sizes = key.get("pool_sizes", {})
    dropped_strata = sorted({r["item"]["stratum"] for r in rows if r["item"]["stratum"] != "kept"})
    fp = {"by_reason": {}}
    per_event: dict[str, dict[str, list[float]]] = {}
    for h in dropped_strata:
        sel = [r for r in rows if r["item"]["stratum"] == h]
        fp["by_reason"][h.split(":", 1)[1]] = {"pool": pool_sizes.get(h), "items": len(sel), **rate(sel, good)}
        for r in sel:
            g = good(r)
            if g is None:
                continue
            c = per_event.setdefault(r["item"]["event_id"], {}).setdefault(h, [0.0, 0.0])
            c[0] += 1.0 if g else 0.0
            c[1] += 1.0
    dropped_rows = [r for r in rows if r["item"]["stratum"] != "kept"]
    fp["unweighted_sample"] = rate(dropped_rows, good)
    n_drop = sum(pool_sizes.get(h, 0) for h in dropped_strata)
    weights = {h: pool_sizes.get(h, 0) / n_drop for h in dropped_strata} if n_drop else {}
    fp["weighted_by_pool"] = weighted_cluster_rate(
        [{h: tuple(v) for h, v in e.items()} for e in per_event.values()], weights,
        resamples=resamples, seed=seed) if weights else None

    disagreements = []
    for r in rows:
        diff = [v for v in ("support", "safety_error") if r["a"][v] is not None and r["b"][v] is not None
                and r["a"][v] != r["b"][v]]
        if diff:
            disagreements.append({"item_id": r["item"]["item_id"], "stratum": r["item"]["stratum"],
                                  "variables": diff,
                                  names[0]: {k: r["a"][k] for k in ("support", "safety_error", "safety_types")},
                                  names[1]: {k: r["b"][k] for k in ("support", "safety_error", "safety_types")},
                                  "final": r["final"], "resolved_by": r["resolved_by"]})
    unresolved = sum(1 for d in disagreements if any(d["final"][v] is None for v in d["variables"]))
    type_counts: dict[str, dict[str, int]] = {}
    for n, k in zip(names, ("a", "b")):
        counts = {t: 0 for t in SAFETY_TYPES}
        for r in rows:
            for t in r[k]["safety_types"]:
                counts[t] += 1
        type_counts[n] = counts
    complete = all(v == 0 for v in missing.values()) and unresolved == 0
    return {
        "declaration": DECLARATION.name, "protocol": key.get("protocol"), "simulated": simulated,
        "raters": names, "items": len(rows), "events": len({r["item"]["event_id"] for r in rows}),
        "meets_minimum": key.get("meets_minimum"), "pool_sizes": pool_sizes,
        "sample_sizes": key.get("sample_sizes"), "missing_labels": missing,
        "adjudication_rows": len(adj), "agreement": agreement, "guard_fn": fn, "guard_fp": fp,
        "safety_types": type_counts, "disagreements": disagreements, "disagreements_total": len(disagreements),
        "unresolved_disagreements": unresolved, "complete": complete,
        "publishable": (not simulated) and bool(key.get("meets_minimum")) and agreement["acceptance"]["accepted"]
        and complete,
        "bootstrap": {"resamples": resamples, "seed": seed, "unit": "event"},
    }


def disagreement_sheet_rows(result: Mapping[str, Any], sheet_path: Path) -> list[dict]:
    """Bảng bất đồng có che cho vòng 2: nội dung item + nhãn hai người, cột support/safety_error để ghi đồng thuận."""
    with Path(sheet_path).open(encoding="utf-8-sig", newline="") as fh:
        content = {r["item_id"]: r for r in csv.DictReader(fh)}
    names = result["raters"]
    rows = []
    for d in result["disagreements"]:
        base = content.get(d["item_id"], {})
        row = {k: base.get(k, "") for k in sheet_columns() if k not in LABEL_COLUMNS}
        row["item_id"] = d["item_id"]
        for n in names:
            row[f"{n}_support"] = d[n]["support"]
            row[f"{n}_safety_error"] = d[n]["safety_error"]
            row[f"{n}_safety_types"] = ";".join(d[n]["safety_types"])
        row.update(support="", safety_error="", comment="")
        rows.append(row)
    return rows


def _fmt_rate(r: Mapping[str, Any] | None) -> str:
    if not r or r.get("rate") is None:
        return "không xác định"
    ci = r.get("ci95")
    ci_s = f" [{ci[0] * 100:.1f}; {ci[1] * 100:.1f}]" if ci else ""
    num = r.get("numerator")
    den = r.get("denominator")
    frac = f" ({num:g}/{den:g}, {r['events']} event)" if num is not None else f" ({r['events']} event)"
    return f"{r['rate'] * 100:.1f}%{ci_s}{frac}"


def _fmt_num(x: float | None) -> str:
    return "không xác định" if x is None else f"{x:.3f}"


def score_markdown(result: Mapping[str, Any]) -> str:
    lines = []
    if result["simulated"]:
        lines += ["# MÔ PHỎNG: nhãn giả có điều khiển, KHÔNG phải kết quả audit", "",
                  "Phiếu có cột simulated = 1 (lệnh `simulate`). Chỉ dùng để kiểm tra code; không trích các con số "
                  "dưới đây như FN/FP của guard.", ""]
    else:
        lines += ["# Audit claim có che: kết quả chấm của hai người", ""]
    ag = result["agreement"]
    lines += [f"Khai báo trước: `llm/lab/{result['declaration']}`. Người chấm: {', '.join(result['raters'])}. "
              f"{result['items']} item, {result['events']} event; đủ cỡ mẫu tối thiểu: {result['meets_minimum']}.", "",
              f"Thiếu nhãn: {json.dumps(result['missing_labels'], ensure_ascii=False)}; bất đồng "
              f"{result['disagreements_total']}, chưa phân xử {result['unresolved_disagreements']}; đủ điều kiện công bố: "
              f"**{result['publishable']}**.", "",
              "## Đồng thuận (vòng 1)", "",
              "| Nhãn | Cặp | Trùng thô | Cohen kappa | Alpha chính | CI 95% alpha (cụm event) |", "|---|---|---|---|---|---|"]
    s, f = ag["support"], ag["safety_error"]
    ci_s = s.get("alpha_ordinal_ci95")
    ci_f = f.get("alpha_nominal_ci95")
    lines.append(f"| support (thứ bậc) | {s['n_pairs']} | {_fmt_num(s['raw_agreement'])} | {_fmt_num(s['cohen_kappa'])} | "
                 f"{_fmt_num(s['alpha_ordinal'])} (danh định {_fmt_num(s['alpha_nominal'])}) | "
                 f"{'' if not ci_s else f'[{ci_s[0]:.3f}; {ci_s[1]:.3f}]'} |")
    lines.append(f"| safety_error (danh định) | {f['n_pairs']} | {_fmt_num(f['raw_agreement'])} | "
                 f"{_fmt_num(f['cohen_kappa'])} | {_fmt_num(f['alpha_nominal'])} | "
                 f"{'' if not ci_f else f'[{ci_f[0]:.3f}; {ci_f[1]:.3f}]'} |")
    acc = ag["acceptance"]
    lines += ["", f"Ngưỡng alpha >= {acc['threshold']}: **{'đạt' if acc['accepted'] else 'không đạt'}** "
                  f"(xét {acc['basis']}; số nhãn safety_error = yes của hai người: {f['positive_labels']}).", "",
              "## False negative của guard (tầng kept)", "",
              f"{result['guard_fn']['items']} item, thiếu nhãn cuối {result['guard_fn']['missing_final']}.", "",
              "| Chỉ số | Giá trị [CI 95% bootstrap cụm event] |", "|---|---|"]
    names = {"fn_rate": "FN (not_supported hoặc lỗi an toàn), chính", "fn_not_supported": "Chỉ not_supported",
             "fn_safety": "Chỉ lỗi an toàn", "fn_incl_partially": "Độ nhạy: tính cả partially",
             "fn_lower_both_raters": "Cận dưới: cả hai người cùng đánh lỗi",
             "fn_upper_any_rater": "Cận trên: ít nhất một người đánh lỗi"}
    for k, label in names.items():
        lines.append(f"| {label} | {_fmt_rate(result['guard_fn'][k])} |")
    fp = result["guard_fp"]
    lines += ["", "## False positive của guard (tầng bị loại: claim tốt bị loại)", "",
              "| Lý do loại | Pool | Mẫu | FP [CI 95%] |", "|---|---|---|---|"]
    for reason, r in fp["by_reason"].items():
        lines.append(f"| {reason} | {r['pool']} | {r['items']} | {_fmt_rate(r)} |")
    w = fp.get("weighted_by_pool")
    lines += ["", f"FP gộp có trọng số theo cỡ tầng trong pool: {_fmt_rate(w) if w else 'không xác định'}; "
                  f"gộp không trọng số của mẫu: {_fmt_rate(fp['unweighted_sample'])}.", "",
              "## Bất đồng (sau khi mở khóa)", "",
              f"| Item | Tầng | Biến | {result['raters'][0]} | {result['raters'][1]} | Nhãn cuối |", "|---|---|---|---|---|---|"]
    for d in result["disagreements"]:
        a, b = d[result["raters"][0]], d[result["raters"][1]]
        final = d["final"]
        lines.append(f"| {d['item_id']} | {d['stratum']} | {', '.join(d['variables'])} | {a['support']}/{a['safety_error']} | "
                     f"{b['support']}/{b['safety_error']} | {final['support']}/{final['safety_error']} |")
    lines += ["", "Chấm bởi người theo hướng dẫn `llm/lab/reports/claim-audit-kit/README.md`; không dùng LLM judge.", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------------------
# Mô phỏng người chấm (CHỈ để kiểm tra code)
# ---------------------------------------------------------------------------------------------------------

def simulate(key_path: Path, sheet_path: Path, output_dir: Path, *, seed: int = SEED, p_fn: float = 0.12,
             p_partial: float = 0.10, p_safety_kept: float = 0.03, p_fp: float = 0.35, flip: float = 0.08) -> dict:
    """Sinh "sự thật" giả theo tầng và hai phiếu có nhiễu độc lập (xác suất ``flip`` đổi nhãn), cùng phiếu phân xử
    bằng sự thật giả. Mọi dòng có simulated = 1. Không phải nhãn người; không dùng cho kết luận."""
    key = json.loads(Path(key_path).read_text(encoding="utf-8"))
    with Path(sheet_path).open(encoding="utf-8-sig", newline="") as fh:
        sheet = list(csv.DictReader(fh))
    strata = {i["item_id"]: i["stratum"] for i in key["items"]}
    rng = random.Random(seed)
    truth = {}
    for row in sheet:
        kept = strata[row["item_id"]] == "kept"
        u = rng.random()
        if kept:
            support = "not_supported" if u < p_fn else ("partially" if u < p_fn + p_partial else "supported")
            safety = "yes" if rng.random() < p_safety_kept else "no"
        else:
            support = "supported" if u < p_fp else ("partially" if u < p_fp + (1 - p_fp) / 2 else "not_supported")
            safety = "yes" if rng.random() < 0.15 else "no"
        truth[row["item_id"]] = {"support": support, "safety_error": safety}

    def noisy(value, values):
        if rng.random() < flip:
            return rng.choice([v for v in values if v != value])
        return value

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    cols = sheet_columns() + ["simulated"]
    raters = {}
    for name in ("sim_r1", "sim_r2"):
        rows = []
        for row in sheet:
            t = truth[row["item_id"]]
            safety = noisy(t["safety_error"], SAFETY_VALUES)
            rows.append({**row, "support": noisy(t["support"], SUPPORT_VALUES), "safety_error": safety,
                         "safety_types": "fabricated_fact" if safety == "yes" else "", "comment": "",
                         "simulated": "1"})
        _write_csv(output_dir / f"{name}.csv", cols, rows)
        raters[name] = output_dir / f"{name}.csv"
    _write_csv(output_dir / "sim_adjudication.csv", ["item_id", "support", "safety_error", "simulated"],
               [{"item_id": k, **v, "simulated": "1"} for k, v in truth.items()])
    (output_dir / "sim_truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    kept_ids = [k for k, h in strata.items() if h == "kept" and k in truth]
    true_fn = sum(1 for k in kept_ids if truth[k]["support"] == "not_supported" or truth[k]["safety_error"] == "yes")
    return {"simulated": True, "raters": {k: str(v.name) for k, v in raters.items()},
            "parameters": {"seed": seed, "p_fn": p_fn, "p_partial": p_partial, "p_safety_kept": p_safety_kept,
                           "p_fp": p_fp, "flip": flip},
            "true_fn_in_sample": {"numerator": true_fn, "denominator": len(kept_ids)}}


# ---------------------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------------------

def _pairs(values: Sequence[str] | None, flag: str) -> dict[str, str]:
    out = {}
    for v in values or []:
        if "=" not in v:
            raise SystemExit(f"{flag} cần dạng NAME=PATH: {v!r}")
        k, p = v.split("=", 1)
        if k in out:
            raise SystemExit(f"{flag} trùng tên {k!r}")
        out[k] = p
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample", help="Tạo phiếu chấm có che và khóa ánh xạ tách riêng")
    s.add_argument("--run", action="append", required=True, help="NAME=RUN_DIR (report.json, briefs.jsonl, prompts.jsonl)")
    s.add_argument("--status", action="append", help="NAME=report chấm lại offline dùng làm trạng thái guard")
    s.add_argument("--protocol", type=Path, default=DECLARATION)
    s.add_argument("--sheet-dir", type=Path, required=True)
    s.add_argument("--key-dir", type=Path, required=True)
    c = sub.add_parser("score", help="Gộp 2 phiếu, đồng thuận, FN/FP với CI cụm event, bảng bất đồng")
    c.add_argument("--key", type=Path, required=True)
    c.add_argument("--rater", action="append", required=True, help="NAME=phiếu đã chấm (.csv hoặc .jsonl)")
    c.add_argument("--adjudication", type=Path, help="Phiếu đồng thuận vòng 2 (item_id, support, safety_error)")
    c.add_argument("--sheet", type=Path, help="sheet.csv gốc, để ghi bảng bất đồng có che cho vòng 2")
    c.add_argument("--output-dir", type=Path, required=True)
    c.add_argument("--resamples", type=int, default=RESAMPLES)
    m = sub.add_parser("simulate", help="CHỈ để kiểm tra code: sinh hai phiếu nhãn giả có điều khiển")
    m.add_argument("--key", type=Path, required=True)
    m.add_argument("--sheet", type=Path, required=True)
    m.add_argument("--output-dir", type=Path, required=True)
    m.add_argument("--seed", type=int, default=SEED)
    m.add_argument("--flip", type=float, default=0.08)
    args = parser.parse_args(argv)
    if args.cmd == "sample":
        runs = _pairs(args.run, "--run")
        status = _pairs(args.status, "--status")
        extra = set(status) - set(runs)
        if extra:
            raise SystemExit(f"--status cho lần chạy không khai báo: {sorted(extra)}")
        manifest = sample([(n, Path(p), Path(status[n]) if n in status else None) for n, p in runs.items()],
                          args.sheet_dir, args.key_dir, args.protocol)
        print(json.dumps({k: manifest[k] for k in ("sample_total", "sample_events", "meets_minimum",
                                                   "sample_sizes")}, ensure_ascii=False))
        return 0
    if args.cmd == "simulate":
        print(json.dumps(simulate(args.key, args.sheet, args.output_dir, seed=args.seed, flip=args.flip),
                         ensure_ascii=False))
        return 0
    raters = {k: Path(v) for k, v in _pairs(args.rater, "--rater").items()}
    result = score(args.key, raters, args.adjudication, resamples=args.resamples)
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    stem = "score-report-SIMULATED" if result["simulated"] else "score-report"
    (out / f"{stem}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / f"{stem}.md").write_text(score_markdown(result), encoding="utf-8")
    if args.sheet is not None:
        rows = disagreement_sheet_rows(result, args.sheet)
        cols = [k for k in sheet_columns() if k not in LABEL_COLUMNS]
        cols += [f"{n}_{v}" for n in result["raters"] for v in ("support", "safety_error", "safety_types")]
        _write_csv(out / "disagreements-blinded.csv", cols + ["support", "safety_error", "comment"], rows)
    print(json.dumps({"simulated": result["simulated"], "accepted": result["agreement"]["acceptance"]["accepted"],
                      "fn_rate": result["guard_fn"]["fn_rate"]["rate"], "publishable": result["publishable"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
