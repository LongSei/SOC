"""Lần xác nhận thay thế v6 của RAG lab theo ``llm/lab/confirmation.v6.json`` (v5 vô hiệu do HTTP 429).

Dùng lại nguyên các hàm chỉ số, bootstrap, luật quyết định và audit của ``llm/lab/confirm_final.py`` (file v5,
đóng băng hash, không sửa). File này chỉ thêm phần khác v5 đã khai báo:

- chọn hai cửa sổ validation chưa dùng theo luật khai báo trước (số event DEC04 flag, số event định tuyến LLM);
- 4 ô mỗi event (R9/R10 x prompt v3/v4), thứ tự ngẫu nhiên trong từng event theo seed khai báo;
- giới hạn tốc độ phía client (token bucket), backoff có jitter dài hơn v5, tối đa 2 lần thử lại;
- canary 10 lời gọi, kiểm model trước khi chạy, ngắt mạch mù theo tỷ lệ HTTP 429;
- log từng lần thử (mốc UTC, mã lỗi, nhóm lỗi 429 / 503-timeout / output, chi phí gốc và thử lại).

Thứ tự lệnh (mỗi bước ở môi trường riêng, như v5):

    # 1. Máy thuê: chấm mọi cửa sổ ứng viên, chọn 2 cửa sổ theo luật; dựng fixture bằng builder 6ee80be; chấm cohort.
    python -m llm.lab.confirm_v6 select-windows --dataset-root DS --bundle-dir B --kb kb.json --output selection.json
    python -m llm.lab.confirm_v6 check-fixture --selection selection.json --fixture W=DIR ...
    python -m llm.lab.confirm_v6 score-cohort --fixture W=DIR ... --bundle-dir B --output cohort.json
    # 2. CI (rag-lab-confirm-v6): retrieval R9/R10 trên cohort, không nhãn.
    python -m llm.lab.confirm_v6 retrieval --kb kb.json --cohort cohort.json --output-dir OUT
    # 3. Local: kiểm model + canary, rồi 4 ô xen kẽ trong từng event (một lần duy nhất).
    python -m llm.lab.confirm_v6 canary --canary-input GI_V5 --kb kb.json --raw-root RAW --live
    python -m llm.lab.confirm_v6 generate --generation-input GI --kb kb.json --raw-root RAW --live
    # 4. Chấm theo luật v5 giữ nguyên; 5. mẫu audit có che.
    python -m llm.lab.confirm_v6 analyze --generation-input GI --retrieval-events RE --raw-root RAW --kb kb.json --output final.json
    python -m llm.lab.confirm_v6 audit-sample --final final.json ... --sheet-dir S --key-dir K

Nhãn chỉ đọc ở select-windows (đếm FP benign để chọn cửa sổ, như builder dùng nhãn để chọn fixture), analyze
(tầng bootstrap, bảng theo tầng) và audit-sample. Không lệnh nào đưa nhãn vào retrieval, prompt hay guard.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from llm.lab import confirm_final as cf

ROOT = Path(__file__).resolve().parents[2]
DECLARATION = Path(__file__).with_name("confirmation.v6.json")
DECL_NAME = "llm/lab/confirmation.v6.json"
T_R = cf.T_R
MODEL_VERSION = cf.MODEL_VERSION
GEMINI_MODEL = cf.GEMINI_MODEL
VARIANTS = cf.VARIANTS
GUARD = cf.GUARD
# 4 ô mỗi event. A0/A1 giữ tên của v5 (trục 1); A2 = ô R_win + v4 chọn sau khi chấm trục 1 trong cùng lần chạy.
CELLS = {"A0": {"variant": "R9", "prompt": "v3"}, "A1": {"variant": "R10", "prompt": "v3"},
         "A2R9": {"variant": "R9", "prompt": "v4"}, "A2R10": {"variant": "R10", "prompt": "v4"}}
CELL_ORDER_SEED = 20261211
BUDGET_USD = 1.10
CALL_RESERVE_USD = 0.01
MAX_RETRIES = cf.MAX_RETRIES
RETRYABLE = cf.RETRYABLE
RPM_LIMIT = 10.0
RETRY_BASE_S = 10.0
RETRY_JITTER_S = 5.0
BREAKER_EVENTS = 20
BREAKER_MAX_429 = 0.05
CANARY_CALLS = 10
CANARY_MIN_OK = 9
CANARY_MAX_TRIES = 2
CANARY_GAP_S = 15 * 60
RESAMPLES = cf.RESAMPLES
SEED = cf.SEED
# Chọn cửa sổ (máy thuê, trước mọi output LLM).
WINDOW_SIZE = 1000
EXCLUDED_WINDOWS = frozenset({7, 142, 178, 197})
PERIOD_BOUNDARY_STIME = 1423526400  # 2015-02-10T00:00:00Z: P1 (22/01/2015) trước, P2 (17-18/02/2015) sau
CATEGORICAL = frozenset({"proto", "state", "service"})
ROUTED_MIN_WINDOW = 20
ROUTED_MAX_P2 = 55
ROUTED_MIN_TOTAL = 40
ROUTED_MAX_TOTAL = 80
FIXTURE_NAMES = ("data/fixtures/unsw-v2-confirm4-val", "data/fixtures/unsw-v2-confirm5-val")
RUN_IDS = ("confirm4-unsw-v2-val", "confirm5-unsw-v2-val")
QUOTA_CODES = frozenset({"ERR_LLM_HTTP_429"})
UNAVAILABLE_CODES = frozenset(RETRYABLE - QUOTA_CODES)


# ---------------------------------------------------------------------------------------------------------
# Tiện ích, khai báo, hash đóng băng
# ---------------------------------------------------------------------------------------------------------

def load_declaration(path: Path = DECLARATION) -> dict:
    decl = json.loads(Path(path).read_text(encoding="utf-8"))
    if decl.get("status") != "declared_before_run":
        raise ValueError("confirmation.v6.json phải ở trạng thái declared_before_run")
    return decl


def check_frozen(decl: Mapping[str, Any], keys, root: Path = ROOT) -> dict:
    frozen = decl["frozen_sha256"]
    out = {}
    for rel in keys:
        if rel not in frozen:
            raise KeyError(f"{rel} không có trong frozen_sha256 của confirmation.v6.json")
        actual = cf.sha256_file(root / rel)
        if actual != frozen[rel]:
            raise ValueError(f"{rel} khác hash đóng băng trong confirmation.v6.json")
        out[rel] = actual
    return out


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def error_category(code: str | None) -> str | None:
    """Nhóm lỗi khai báo: quota (429), unavailable (5xx, timeout, mạng), output (parse/schema/không hoàn tất)."""
    if code is None:
        return None
    if code in QUOTA_CODES:
        return "quota_429"
    if code in UNAVAILABLE_CODES:
        return "unavailable_5xx_timeout"
    return "output_parse_schema"


# ---------------------------------------------------------------------------------------------------------
# Bước 1 (máy thuê): chọn 2 cửa sổ validation chưa dùng
# ---------------------------------------------------------------------------------------------------------

def to_number(token: str) -> Any:
    """Như simulator.build_demo_cohort.to_number (builder 6ee80be)."""
    if token == "":
        return None
    try:
        return int(token)
    except ValueError:
        number = float(token)
    if not math.isfinite(number):
        raise ValueError("Non-finite source numeric token")
    return number


def _read_csv(path: Path) -> list[dict]:
    with Path(path).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_validation(dataset_root: Path) -> dict:
    """Đọc validation v2 (kiểm sha256 theo split_manifest.json), sắp theo (stime, record_id) như builder."""
    dataset_root = Path(dataset_root)
    manifest = json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))
    frames = {}
    for suffix in ("features", "ids", "metadata", "ground_truth"):
        name = f"validation_{suffix}.csv"
        if cf.sha256_file(dataset_root / name) != manifest["artifacts"][name]["sha256"]:
            raise ValueError(f"{name} khác sha256 trong split_manifest.json")
        frames[suffix] = _read_csv(dataset_root / name)
    n = len(frames["ids"])
    for i in range(n):
        rid = frames["ids"][i]["record_id"]
        if frames["metadata"][i]["record_id"] != rid or frames["ground_truth"][i]["record_id"] != rid:
            raise ValueError("ids/metadata/ground_truth không thẳng hàng")
    order = sorted(range(n), key=lambda i: (int(frames["metadata"][i]["stime"]), frames["ids"][i]["record_id"]))
    return {"frames": frames, "order": order, "n": n}


def window_rows(data: Mapping[str, Any], window: int, size: int = WINDOW_SIZE) -> list[dict]:
    """Event của cửa sổ theo đúng thứ tự builder: features (đã đổi số), nhãn, stime, record_id."""
    frames, order = data["frames"], data["order"]
    out = []
    for ordinal, pos in enumerate(order[window * size:(window + 1) * size]):
        feats = {k: (v if k in CATEGORICAL else to_number(v)) for k, v in frames["features"][pos].items()}
        out.append({"event_id": f"evt-{ordinal + 1:05d}", "features": feats,
                    "label": int(frames["ground_truth"][pos]["label"]),
                    "stime": int(frames["metadata"][pos]["stime"]),
                    "record_id": frames["ids"][pos]["record_id"]})
    return out


def features_sha256(feature_dicts: Sequence[Mapping[str, Any]]) -> str:
    digest = hashlib.sha256()
    for f in feature_dicts:
        digest.update(json.dumps(f, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n")
    return digest.hexdigest()


def period_of(stime_min: int, stime_max: int) -> str:
    if stime_max < PERIOD_BOUNDARY_STIME:
        return "P1"
    if stime_min >= PERIOD_BOUNDARY_STIME:
        return "P2"
    return "mixed"


def window_stat(window: int, rows: list[dict], scores: list[dict], routing: Mapping[str, Mapping[str, bool]]) -> dict:
    """Thống kê một cửa sổ. ``scores``: kết quả adapter theo thứ tự rows. ``routing``: event_id -> {R9, R10}
    True nếu retriever KHÔNG abstain (định tuyến LLM)."""
    flagged, errors = [], {}
    for row, res in zip(rows, scores):
        if res.get("status") != "success" or res.get("score") is None:
            code = res.get("error_code") or "unknown"
            errors[code] = errors.get(code, 0) + 1
            continue
        if float(res["score"]) >= T_R:
            flagged.append(row)
    routed = [r for r in flagged if routing.get(r["event_id"], {}).get("R9")]
    discordant = sum(1 for r in flagged if routing.get(r["event_id"], {}).get("R9")
                     != routing.get(r["event_id"], {}).get("R10"))
    stimes = [r["stime"] for r in rows]
    return {"window": window, "period": period_of(min(stimes), max(stimes)), "stime_min": min(stimes),
            "stime_max": max(stimes), "events": len(rows), "scoring_errors": dict(sorted(errors.items())),
            "flagged": len(flagged), "flagged_TP": sum(1 for r in flagged if r["label"] == 1),
            "flagged_FP": sum(1 for r in flagged if r["label"] == 0), "routed": len(routed),
            "routed_TP": sum(1 for r in routed if r["label"] == 1),
            "routed_FP": sum(1 for r in routed if r["label"] == 0), "abstain_discordant_R9_R10": discordant,
            "features_sha256": features_sha256([r["features"] for r in rows])}


def choose_windows(stats: Sequence[Mapping[str, Any]]) -> dict:
    """Luật chọn khai báo trước (confirmation.v6.json, windows.selection_rule). Hàm thuần, không đọc nhãn trực tiếp
    (chỉ dùng số đếm routed_FP đã tính)."""
    cand = [s for s in stats if s["window"] not in EXCLUDED_WINDOWS and s["period"] in ("P1", "P2")]
    p2 = sorted((s for s in cand if s["period"] == "P2" and ROUTED_MIN_WINDOW <= s["routed"] <= ROUTED_MAX_P2),
                key=lambda s: (-s["routed_FP"], s["routed"], s["window"]))
    if not p2:
        return {"status": "no_feasible_pair", "chosen": [], "note": "Không có cửa sổ P2 khả thi."}
    first = p2[0]

    def fits(s):
        total = first["routed"] + s["routed"]
        return s["routed"] >= ROUTED_MIN_WINDOW and ROUTED_MIN_TOTAL <= total <= ROUTED_MAX_TOTAL

    p1 = sorted((s for s in cand if s["period"] == "P1" and fits(s)),
                key=lambda s: (-s["routed_FP"], -s["routed"], s["window"]))
    if p1:
        second, covers = p1[0], True
    else:
        rest = [s for s in p2[1:] if fits(s)]
        if not rest:
            return {"status": "no_feasible_pair", "chosen": [first["window"]], "note": "Không có cửa sổ thứ hai."}
        second, covers = rest[0], False
    chosen = sorted([first, second], key=lambda s: s["window"])
    return {"status": "chosen", "chosen": [s["window"] for s in chosen], "covers_P1_P2": covers,
            "p2_window": first["window"], "second_window": second["window"],
            "routed_total": first["routed"] + second["routed"],
            "routed_FP_total": first["routed_FP"] + second["routed_FP"],
            "fixtures": {str(s["window"]): {"fixture": FIXTURE_NAMES[i], "run_id": RUN_IDS[i]}
                         for i, s in enumerate(chosen)}}


_WORKER: dict = {}


def _init_worker(bundle_dir: str) -> None:
    from ml.adapter import PredictionAdapter

    _WORKER["adapter"] = PredictionAdapter(bundle_dir=Path(bundle_dir), threshold_override=T_R)


def _score_chunk(features_list: list[dict]) -> list[dict]:
    adapter = _WORKER["adapter"]
    out = []
    for feats in features_list:
        r = adapter.predict({"schema_version": "1.0.0", "features": feats})
        out.append({"status": r.get("status"), "score": r.get("score"), "error_code": r.get("error_code")})
    return out


def score_windows(data: Mapping[str, Any], windows: Sequence[int], bundle_dir: Path, processes: int) -> dict:
    """Chấm bằng ml.adapter.PredictionAdapter.predict (cùng đường chấm với score_cohort), song song theo cửa sổ."""
    import multiprocessing as mp

    jobs = [[r["features"] for r in window_rows(data, w)] for w in windows]
    with mp.get_context("fork").Pool(processes, initializer=_init_worker, initargs=(str(bundle_dir),)) as pool:
        results = pool.map(_score_chunk, jobs, chunksize=1)
    return dict(zip(windows, results))


def routing_for(items: list[tuple[str, dict]], kb_path: Path, decl: Mapping[str, Any]) -> dict:
    """R9/R10 tất định (không nhãn) cho event được flag: True nếu không abstain."""
    from llm.lab import evaluate, retrievers, variants as variant_defs

    if cf.sha256_file(kb_path) != decl["kb"]["sha256"]:
        raise ValueError("kb.json khác sha256 khai báo")
    index = retrievers.LabIndex(json.loads(Path(kb_path).read_text(encoding="utf-8")))
    quantiles = json.loads(Path(evaluate.DEFAULT_QUANTILES).read_text(encoding="utf-8"))
    configs = {vid: variant_defs.get(vid) for vid in variant_defs.VARIANTS}
    results, _ = evaluate.run_retrieval(items, VARIANTS, index, quantiles, configs, with_tail_rarity=True)
    return {key: {vid: not results[vid][key].get("abstained", False) and "error" not in results[vid][key]
                  for vid in VARIANTS} for key, _ in items}


def select_windows(dataset_root: Path, bundle_dir: Path, kb_path: Path, decl: Mapping[str, Any], *,
                   processes: int = 4) -> dict:
    data = load_validation(dataset_root)
    n_windows = data["n"] // WINDOW_SIZE
    windows = list(range(n_windows))
    scores = score_windows(data, windows, bundle_dir, processes)
    stats = []
    for w in windows:
        rows = window_rows(data, w)
        flagged = [(cf.cohort_key(w, r["event_id"]), r) for r, s in zip(rows, scores[w])
                   if s.get("status") == "success" and s.get("score") is not None and float(s["score"]) >= T_R]
        keyed = routing_for([(k, dict(r["features"])) for k, r in flagged], kb_path, decl) if flagged else {}
        routing = {r["event_id"]: keyed[k] for k, r in flagged}
        stats.append(window_stat(w, rows, scores[w], routing))
    choice = choose_windows(stats)
    return {"declaration": DECL_NAME, "rule": decl["windows"]["selection_rule"], "split": "validation",
            "window_size": WINDOW_SIZE, "candidate_windows": n_windows,
            "excluded_windows": sorted(EXCLUDED_WINDOWS), "threshold": T_R, "model_version": MODEL_VERSION,
            "kb_sha256": cf.sha256_file(kb_path), "selection": choice, "all_windows": stats}


def check_fixture(selection: Mapping[str, Any], fixtures: Mapping[int, Path]) -> dict:
    """Fixture dựng bằng builder phải có đúng các vector feature của cửa sổ đã chọn (cùng thứ tự)."""
    by_window = {s["window"]: s for s in selection["all_windows"]}
    chosen = selection["selection"]["chosen"]
    if sorted(fixtures) != sorted(chosen):
        raise ValueError("Fixture khác danh sách cửa sổ đã chọn")
    out = {}
    for w, fixture in sorted(fixtures.items()):
        events = cf.load_replay(Path(fixture))
        sha = features_sha256([e["features"] for e in events])
        if sha != by_window[w]["features_sha256"] or len(events) != WINDOW_SIZE:
            raise ValueError(f"Cửa sổ {w}: feature của fixture khác cửa sổ đã chấm khi chọn")
        out[str(w)] = {"features_sha256": sha, "replay_sha256": cf.sha256_file(Path(fixture) / "runtime" / "replay.jsonl")}
    return out


def score_cohort(fixtures: Mapping[int, Path], adapter) -> dict:
    out = cf.score_cohort(fixtures, adapter)
    out["declaration"] = DECL_NAME
    return out


def validate_cohort(cohort: Mapping[str, Any], decl: Mapping[str, Any], selection: Mapping[str, Any] | None = None) -> None:
    if cohort.get("declaration") != DECL_NAME:
        raise ValueError("Cohort không thuộc confirmation.v6.json")
    if cohort.get("model_version") != MODEL_VERSION or abs(float(cohort.get("threshold")) - T_R) > 0:
        raise ValueError("Cohort không chấm bằng model/t_R khai báo")
    windows = [w["window"] for w in cohort["windows"]]
    if windows != sorted(windows) or len(windows) != 2:
        raise ValueError("Cohort phải có đúng 2 cửa sổ, tăng dần")
    if set(windows) & EXCLUDED_WINDOWS:
        raise ValueError("Cohort dùng cửa sổ đã dùng trước đây")
    for i, w in enumerate(cohort["windows"]):
        if w["fixture"] != FIXTURE_NAMES[i]:
            raise ValueError(f"Cửa sổ {w['window']}: fixture phải là {FIXTURE_NAMES[i]}")
        if len(w["flagged"]) != w["flagged_count"]:
            raise ValueError("flagged_count lệch")
    if selection is not None and windows != selection["selection"]["chosen"]:
        raise ValueError("Cohort khác cửa sổ đã chọn")
    total = sum(len(w["flagged"]) for w in cohort["windows"])
    if total > cf.MAX_COHORT:
        raise ValueError(f"Cohort {total} event vượt trần {cf.MAX_COHORT}")


# ---------------------------------------------------------------------------------------------------------
# Bước 2 (CI): retrieval R9/R10 trên cohort
# ---------------------------------------------------------------------------------------------------------

def run_retrieval_step(kb_path: Path, cohort_path: Path, output_dir: Path, decl: Mapping[str, Any],
                       root: Path = ROOT, quantiles_path: Path | None = None) -> dict:
    """Như confirm_final.run_retrieval_step (v5) với cohort v6; thêm số event R9/R10 abstain bất đồng."""
    from llm.lab import evaluate, retrievers

    kb_sha = cf.sha256_file(kb_path)
    if kb_sha != decl["kb"]["sha256"]:
        raise ValueError("kb.json khác sha256 khai báo")
    cohort = json.loads(Path(cohort_path).read_text(encoding="utf-8"))
    validate_cohort(cohort, decl)
    kb = json.loads(Path(kb_path).read_text(encoding="utf-8"))
    quantiles = json.loads(Path(quantiles_path or evaluate.DEFAULT_QUANTILES).read_text(encoding="utf-8"))
    index = retrievers.LabIndex(kb)
    items, meta = [], {}
    for w in cohort["windows"]:
        events = {e["event_id"]: e for e in cf.load_replay(root / w["fixture"])}
        for f in w["flagged"]:
            key = cf.cohort_key(w["window"], f["event_id"])
            items.append((key, dict(events[f["event_id"]]["features"])))
            meta[key] = {"window": w["window"], "source_event_id": f["event_id"], "score": f["score"]}
    started = time.perf_counter()
    results, profiles, rows = cf.retrieval_rows(items, index, quantiles)
    wall = round(time.perf_counter() - started, 3)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    gen_events, discordant = [], []
    for key, features in items:
        m = meta[key]
        abst = {vid: bool(results[vid][key].get("abstained", False)) for vid in VARIANTS}
        if abst["R9"] != abst["R10"]:
            discordant.append(key)
        gen_events.append({"event_id": key, "window": m["window"], "source_event_id": m["source_event_id"],
                           "features": features,
                           "prediction": {"status": "success", "binary_prediction": 1, "score": m["score"]},
                           "priority": evaluate.GENERATION_PRIORITY, "profile": profiles[key],
                           "variants": {vid: {"slots": results[vid][key]["slots"], "abstained": abst[vid]}
                                        for vid in VARIANTS}})
    (output_dir / "generation-input.json").write_text(
        json.dumps({"policy": "binary-review-v1-dev", "declaration": DECL_NAME, "events": gen_events},
                   ensure_ascii=False) + "\n", encoding="utf-8")
    with (output_dir / "retrieval-events.jsonl").open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    summary = {"declaration": DECL_NAME, "kb_sha256": kb_sha, "cohort_sha256": cf.sha256_file(cohort_path),
               "events": len(items), "by_window": {str(w["window"]): w["flagged_count"] for w in cohort["windows"]},
               "abstained": {vid: sum(1 for e in gen_events if e["variants"][vid]["abstained"]) for vid in VARIANTS},
               "abstain_discordant": discordant, "retrieval_wall_s": wall,
               "variants": cf.retrieval_summary(rows),
               "generation_input_sha256": cf.sha256_file(output_dir / "generation-input.json"),
               "retrieval_events_sha256": cf.sha256_file(output_dir / "retrieval-events.jsonl")}
    (output_dir / "retrieval-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                                        encoding="utf-8")
    return summary


# ---------------------------------------------------------------------------------------------------------
# Bước 3 (local): giới hạn tốc độ, thử lại, ngắt mạch, canary, 4 ô xen kẽ
# ---------------------------------------------------------------------------------------------------------

class TokenBucket:
    """Token bucket dung lượng 1: hai request liên tiếp (mọi ô, mọi lần thử) cách nhau >= 60 / RPM giây."""

    def __init__(self, rpm: float = RPM_LIMIT, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.interval = 60.0 / float(rpm)
        self.clock, self.sleep = clock, sleep
        self.next_at: float | None = None
        self.waited_s = 0.0

    def acquire(self) -> float:
        now = self.clock()
        wait = 0.0 if self.next_at is None else max(0.0, self.next_at - now)
        if wait > 0:
            self.sleep(wait)
            self.waited_s += wait
        self.next_at = now + wait + self.interval
        return wait


class Ledger(cf.Ledger):
    """Sổ chi phí gộp canary và lần chạy; tách chi phí lần thử đầu (gốc) và lần thử lại."""

    def __init__(self, path: Path | None, budget: float = BUDGET_USD, reserve: float = CALL_RESERVE_USD):
        super().__init__(path, budget, reserve)
        self.data.setdefault("cost_base_usd", 0.0)
        self.data.setdefault("cost_retry_usd", 0.0)

    def add_attempt(self, usage, attempt: int) -> float:
        cost = cf.call_cost(usage)
        key = "cost_base_usd" if attempt == 0 else "cost_retry_usd"
        self.data[key] = round(self.data[key] + cost, 8)
        self.add(usage)
        return cost


class PacedProvider:
    """Bọc provider Gemini của lab: token bucket trước mỗi request, thử lại tối đa ``max_retries`` lần cho lỗi
    truyền tải (RETRYABLE) với chờ RETRY_BASE_S * 2^lần + U(0, RETRY_JITTER_S); lỗi có output không thử lại.
    Mỗi lần thử ghi một dòng (mốc UTC, latency, mã, nhóm lỗi, token, chi phí) vào ``attempt_log``."""

    def __init__(self, inner: Callable[[dict], Any], ledger: Ledger, bucket: TokenBucket, *, rng: random.Random,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 max_retries: int = MAX_RETRIES, now: Callable[[], str] = utc_now):
        self.inner, self.ledger, self.bucket, self.rng = inner, ledger, bucket, rng
        self.sleep, self.clock, self.max_retries, self.now = sleep, clock, max_retries, now
        self.model_version = getattr(inner, "model_version", None)
        self.context: dict = {}
        self.attempt_log: list[dict] = []
        self.log: list = []

    def __call__(self, prompt: dict):
        from llm.gemini import GenerationError

        tries: list = []
        backoff = 0.0
        for attempt in range(self.max_retries + 1):
            if not self.ledger.allow():
                self.ledger.stop("budget")
                self.log.append(tries)
                raise cf.budget_stop_class()("Chạm trần chi phí Gemini của khai báo v6.")
            paced = self.bucket.acquire()
            started_utc, t0 = self.now(), self.clock()
            entry = {**self.context, "attempt": attempt, "utc_start": started_utc,
                     "paced_wait_s": round(paced, 3), "backoff_before_s": round(backoff, 3)}
            try:
                out = self.inner(prompt)
            except GenerationError as exc:
                usage = getattr(exc, "usage", None)
                cost = self.ledger.add_attempt(usage, attempt)
                entry.update(ok=False, code=exc.code, category=error_category(exc.code),
                             latency_ms=round((self.clock() - t0) * 1000.0, 1), cost_usd=round(cost, 8),
                             prompt_tokens=(usage or {}).get("prompt_tokens"),
                             completion_tokens=(usage or {}).get("completion_tokens"))
                self.attempt_log.append(entry)
                tries.append({"ok": False, "code": exc.code, "usage": usage})
                if exc.code not in RETRYABLE or attempt == self.max_retries:
                    self.log.append(tries)
                    raise
                backoff = RETRY_BASE_S * (2 ** attempt) + self.rng.uniform(0.0, RETRY_JITTER_S)
                self.sleep(backoff)
                continue
            usage = out.get("usage") if isinstance(out, dict) else None
            cost = self.ledger.add_attempt(usage, attempt)
            entry.update(ok=True, code=None, category=None, latency_ms=round((self.clock() - t0) * 1000.0, 1),
                         cost_usd=round(cost, 8), prompt_tokens=(usage or {}).get("prompt_tokens"),
                         completion_tokens=(usage or {}).get("completion_tokens"))
            self.attempt_log.append(entry)
            tries.append({"ok": True, "code": None, "usage": usage})
            self.log.append(tries)
            return out
        raise AssertionError("không tới được")


def cell_order(event_id: str, seed: int = CELL_ORDER_SEED) -> list[str]:
    """Thứ tự 4 ô trong một event: sắp theo sha256('<seed>|order|<khóa event>|<ô>') tăng dần."""
    return sorted(CELLS, key=lambda c: hashlib.sha256(f"{seed}|order|{event_id}|{c}".encode("utf-8")).hexdigest())


class Breaker:
    """Ngắt mạch mù (chỉ nhìn mã lỗi): sau mỗi event định tuyến LLM, từ event thứ BREAKER_EVENTS, nếu tỷ lệ lần thử
    HTTP 429 trên mọi lần thử của BREAKER_EVENTS event định tuyến gần nhất > BREAKER_MAX_429 thì dừng."""

    def __init__(self, events: int = BREAKER_EVENTS, max_share: float = BREAKER_MAX_429):
        self.events, self.max_share = events, max_share
        self.window: list[tuple[int, int]] = []  # (số lần thử 429, số lần thử) mỗi event định tuyến
        self.tripped: dict | None = None
        self.checks = 0

    def record(self, event_id: str, attempts: Sequence[Mapping[str, Any]], routed_index: int) -> bool:
        n429 = sum(1 for a in attempts if a.get("code") in QUOTA_CODES)
        self.window.append((n429, len(attempts)))
        if len(self.window) < self.events:
            return False
        recent = self.window[-self.events:]
        total = sum(t for _, t in recent)
        share = (sum(q for q, _ in recent) / total) if total else 0.0
        self.checks += 1
        if share > self.max_share:
            self.tripped = {"event_id": event_id, "routed_index": routed_index, "share_429": share,
                            "attempts": total, "first_window": routed_index == self.events}
            return True
        return False


def _cell_report(records: list[dict], kb: Mapping[str, Any], cell: str, calls: int, n: int, complete: bool) -> dict:
    spec = CELLS[cell]
    report = cf._arm_report(records, kb, spec["prompt"], calls, n)
    report["confirmation"] = {"declaration": DECL_NAME, "arm": cell, "variant": spec["variant"],
                              "prompt": spec["prompt"], "guard": GUARD, "complete": complete}
    return report


def run_generation(generation_input: Path, kb: Mapping[str, Any], raw_root: Path, providers: Mapping[str, PacedProvider],
                   ledger: Ledger, *, breaker: Breaker | None = None, now: Callable[[], str] = utc_now) -> dict:
    """4 ô mỗi event, thứ tự cell_order; một lần gọi mỗi ô mỗi event (cộng thử lại khai báo)."""
    from llm.lab import generation

    breaker = breaker or Breaker()
    cards = {c["card_id"]: c for c in kb.get("cards", []) if isinstance(c, dict) and isinstance(c.get("card_id"), str)}
    quantiles = generation.load_quantiles()
    by_id = {cell: {e["event_id"]: e for e in generation.load_events(Path(generation_input), spec["variant"])}
             for cell, spec in CELLS.items()}
    ids = [e["event_id"] for e in generation.load_events(Path(generation_input), "R9")]
    records = {c: [] for c in CELLS}
    attempts = {c: [] for c in CELLS}
    calls = {c: 0 for c in CELLS}
    stopped, routed_index, timeline = None, 0, []
    started = now()
    for eid in ids:
        order = cell_order(eid)
        event_attempts: list[dict] = []
        routed = False
        for cell in order:
            spec = CELLS[cell]
            p = providers[cell]
            p.log = []
            p.context = {"event_id": eid, "cell": cell}
            before = len(p.attempt_log)
            try:
                record = generation.run_event(by_id[cell][eid], cards, provider=p, llm_allowed=True, guard=GUARD,
                                              prompt_variant=spec["prompt"], quantiles=quantiles)
            except generation.LiveCallRefused as exc:
                stopped = {"event_id": eid, "cell": cell, "reason": type(exc).__name__}
                break
            new = p.attempt_log[before:]
            event_attempts.extend(new)
            tries = p.log[-1] if p.log else []
            if record["llm"].get("called"):
                calls[cell] += 1
                routed = True
                record["llm"]["retry"] = {"attempts": len(tries), "codes": [t["code"] for t in tries]}
            records[cell].append(record)
            attempts[cell].append({"event_id": eid, "attempts": tries, "log": new})
        timeline.extend(event_attempts)
        if stopped:
            break
        if routed:
            routed_index += 1
            if breaker.record(eid, event_attempts, routed_index):
                stopped = {"event_id": eid, "reason": "circuit_breaker_429", **breaker.tripped}
                break
    if stopped is None and breaker.tripped is None and 0 < len(breaker.window) < breaker.events:
        # Ít hơn BREAKER_EVENTS event định tuyến: kiểm một lần trên toàn bộ (cùng ngưỡng).
        total = sum(t for _, t in breaker.window)
        share = sum(q for q, _ in breaker.window) / total if total else 0.0
        if share > breaker.max_share:
            breaker.tripped = {"routed_index": routed_index, "share_429": share, "attempts": total}
            stopped = {"reason": "circuit_breaker_429", **breaker.tripped}
    complete = stopped is None
    raw_root = Path(raw_root)
    out = {"declaration": DECL_NAME, "started_utc": started, "finished_utc": now(), "stopped": stopped,
           "complete": complete, "routed_events_processed": routed_index, "events_total": len(ids),
           "breaker": {"tripped": breaker.tripped, "checks": breaker.checks}, "cells": {}}
    for cell in CELLS:
        report = _cell_report(records[cell], kb, cell, calls[cell], len(ids), complete)
        d = raw_root / cell
        generation._write_outputs(report, d)
        with (d / "attempts.jsonl").open("w", encoding="utf-8") as fh:
            for a in attempts[cell]:
                fh.write(json.dumps({"event_id": a["event_id"], "attempts": a["attempts"]}, ensure_ascii=False) + "\n")
        out["cells"][cell] = {**CELLS[cell], "events": len(records[cell]), "calls": calls[cell],
                              "cost_usd": round(sum(x.get("cost_usd") or 0 for a in attempts[cell] for x in a["log"]), 6)}
    with (raw_root / "timeline.jsonl").open("w", encoding="utf-8") as fh:
        for t in timeline:
            fh.write(json.dumps(t, ensure_ascii=False) + "\n")
    out["ledger"] = dict(ledger.data)
    return out


def live_inner(prompt: str, n_calls: int):
    from llm.lab import generation

    extra = {"schema": generation.output_schema(prompt)} if prompt == "v4" else {}
    inner = generation.gemini_provider(live=True, max_calls=n_calls,
                                       instruction=generation.load_system_prompt(generation.prompt_path(prompt)),
                                       **extra)
    if inner.model_version != GEMINI_MODEL:
        raise ValueError(f"Model phải là {GEMINI_MODEL} theo khai báo")
    return inner


def live_providers(n_events: int, ledger: Ledger, bucket: TokenBucket, seed: int = SEED) -> dict:
    rng = random.Random(seed)
    return {cell: PacedProvider(live_inner(spec["prompt"], (MAX_RETRIES + 1) * n_events), ledger, bucket, rng=rng)
            for cell, spec in CELLS.items()}


def preflight_model(timeout: float = 15.0) -> dict:
    """Kiểm khóa và model trước khi gọi (GET metadata model, không sinh nội dung, không tốn token). Không in khóa."""
    from urllib import error, request

    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        return {"ok": False, "status": "no_key"}
    url = "https://generativelanguage.googleapis.com/v1beta/models/" + GEMINI_MODEL
    req = request.Request(url, headers={"x-goog-api-key": key}, method="GET")
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read(200_000))
            return {"ok": True, "status": resp.status, "name": body.get("name"),
                    "input_token_limit": body.get("inputTokenLimit"), "output_token_limit": body.get("outputTokenLimit")}
    except error.HTTPError as exc:
        exc.close()
        return {"ok": False, "status": exc.code}
    except OSError as exc:
        return {"ok": False, "status": type(exc).__name__}


def canary_events(canary_input: Path, n_events: int = CANARY_CALLS // 2) -> list[str]:
    """n event đầu (theo thứ tự) của generation-input v5 mà R9 không abstain (cửa sổ 7, đã dùng ở v5)."""
    gi = json.loads(Path(canary_input).read_text(encoding="utf-8"))
    out = [e["event_id"] for e in gi["events"] if not e["variants"]["R9"]["abstained"]]
    return out[:n_events]


def run_canary(canary_input: Path, kb: Mapping[str, Any], providers: Mapping[str, PacedProvider]) -> dict:
    """10 lời gọi: 5 event v5 (cửa sổ 7) x prompt v3/v4 trên R9. Output lưu nhưng không chấm."""
    from llm.lab import generation

    cards = {c["card_id"]: c for c in kb.get("cards", []) if isinstance(c, dict) and isinstance(c.get("card_id"), str)}
    quantiles = generation.load_quantiles()
    events = {e["event_id"]: e for e in generation.load_events(Path(canary_input), "R9")}
    rows = []
    for eid in canary_events(canary_input):
        for prompt in ("v3", "v4"):
            p = providers[prompt]
            p.context = {"event_id": eid, "cell": f"canary-{prompt}"}
            p.log = []
            before = len(p.attempt_log)
            rec = generation.run_event(events[eid], cards, provider=p, llm_allowed=True, guard=GUARD,
                                       prompt_variant=prompt, quantiles=quantiles)
            log = p.attempt_log[before:]
            rows.append({"event_id": eid, "prompt": prompt, "ok": bool(log) and log[-1]["ok"],
                         "codes": [a["code"] for a in log], "error": rec["llm"].get("error")})
    n429 = sum(1 for r in rows for c in r["codes"] if c in QUOTA_CODES)
    ok = sum(1 for r in rows if r["ok"])
    return {"calls": len(rows), "ok_calls": ok, "attempts_429": n429,
            "pass": n429 == 0 and ok >= CANARY_MIN_OK, "rows": rows}


# ---------------------------------------------------------------------------------------------------------
# Bước 4: chấm (luật v5 giữ nguyên), phân loại lỗi, so v5
# ---------------------------------------------------------------------------------------------------------

def load_inputs(generation_input: Path, retrieval_events: Path, cohort: Mapping[str, Any], root: Path = ROOT):
    decl_like = {"windows": [{"window": w["window"], "fixture": w["fixture"]} for w in cohort["windows"]]}
    return cf.load_inputs(generation_input, retrieval_events, decl_like, root)


def discordant_itt(base_rows, cand_rows, ids, gen_events, labels, clusters, margin: float) -> dict:
    """Độ nhạy cho abstain bất đồng: hợp các event định tuyến LLM ở ít nhất một ô; ô abstain nhận 0."""
    pairs = []
    for eid in ids:
        b, c = base_rows[eid], cand_rows[eid]
        if not (b["routed_llm"] or c["routed_llm"]):
            continue
        pairs.append({"event_id": eid, "stratum": cf.stratum_of(eid, gen_events, labels), "cluster": clusters[eid],
                      "b": b["kept_rate_itt"] if b["routed_llm"] else 0.0,
                      "c": c["kept_rate_itt"] if c["routed_llm"] else 0.0})
    discordant = sum(1 for e in ids if base_rows[e]["routed_llm"] != cand_rows[e]["routed_llm"])
    res = cf.compare(pairs, "macro", margin=margin, higher_is_better=True) if discordant else None
    return {"discordant_events": discordant, "union_events": len(pairs),
            "result": res if res is not None else "giống phân tích chính (không có event bất đồng)"}


def error_taxonomy(raw_root: Path, gen_events: Mapping[str, dict], labels: Mapping[str, int]) -> dict:
    """Lỗi theo ô x cửa sổ: số lần thử theo nhóm (429 / 503-timeout / output), lỗi cuối sau thử lại, chi phí."""
    out: dict = {}
    timeline = cf._read_jsonl(Path(raw_root) / "timeline.jsonl") if (Path(raw_root) / "timeline.jsonl").is_file() else []
    for t in timeline:
        cell = t["cell"]
        w = str(gen_events[t["event_id"]]["window"])
        for key in (f"{cell}|all", f"{cell}|w{w}"):
            d = out.setdefault(key, {"attempts": 0, "ok": 0, "quota_429": 0, "unavailable_5xx_timeout": 0,
                                     "output_parse_schema": 0, "codes": {}, "cost_base_usd": 0.0,
                                     "cost_retry_usd": 0.0})
            d["attempts"] += 1
            d["ok"] += 1 if t["ok"] else 0
            if t["category"]:
                d[t["category"]] += 1
                d["codes"][t["code"]] = d["codes"].get(t["code"], 0) + 1
            d["cost_base_usd" if t["attempt"] == 0 else "cost_retry_usd"] += t.get("cost_usd") or 0.0
    for cell in CELLS:
        run = cf.load_run(Path(raw_root) / cell)
        for eid, rec in run["records"].items():
            llm = rec.get("llm") or {}
            if not llm.get("called"):
                continue
            w = str(gen_events[eid]["window"])
            err = llm.get("error")
            for key in (f"{cell}|all", f"{cell}|w{w}"):
                d = out.setdefault(key, {})
                f = d.setdefault("final", {"calls": 0, "failed": 0, "quota_429": 0, "unavailable_5xx_timeout": 0,
                                           "output_parse_schema": 0})
                f["calls"] += 1
                if err:
                    f["failed"] += 1
                    f[error_category(err) or "output_parse_schema"] += 1
    for d in out.values():
        for k in ("cost_base_usd", "cost_retry_usd"):
            if k in d:
                d[k] = round(d[k], 6)
    return dict(sorted(out.items()))


def timeline_summary(raw_root: Path) -> dict:
    path = Path(raw_root) / "timeline.jsonl"
    if not path.is_file():
        return {}
    t = cf._read_jsonl(path)
    if not t:
        return {}
    by_min: dict[str, dict] = {}
    for x in t:
        m = x["utc_start"][:16]
        d = by_min.setdefault(m, {"attempts": 0, "quota_429": 0, "unavailable_5xx_timeout": 0, "output_parse_schema": 0})
        d["attempts"] += 1
        if x["category"]:
            d[x["category"]] += 1
    lat = sorted(x["latency_ms"] for x in t if x["ok"])
    return {"first_utc": t[0]["utc_start"], "last_utc": t[-1]["utc_start"], "attempts": len(t),
            "paced_wait_total_s": round(sum(x.get("paced_wait_s") or 0 for x in t), 1),
            "attempt_latency_ok_ms": {"p50": round(cf._percentile(lat, 0.5), 1) if lat else None,
                                      "p95": round(cf._percentile(lat, 0.95), 1) if lat else None},
            "per_minute": by_min}


def analyze(generation_input: Path, retrieval_events: Path, raw_root: Path, cohort: Mapping[str, Any], *,
            root: Path = ROOT, resamples: int = RESAMPLES, kb_path: Path | None = None, run_meta: Mapping | None = None) -> dict:
    from llm.lab import generation

    gi, gen_events, ids, ret, labels, clusters = load_inputs(generation_input, retrieval_events, cohort, root)
    quantiles = generation.load_quantiles()
    runs = {cell: cf.load_run(Path(raw_root) / cell) for cell in CELLS}
    meta = dict(run_meta or {})
    complete = bool(meta.get("complete", all(r["report"]["confirmation"]["complete"] for r in runs.values())))
    tp = sum(1 for e in ids if labels[e] == 1)
    out = {"declaration": DECL_NAME, "complete": complete, "stopped": meta.get("stopped"),
           "cohort": {"events": len(ids), "TP": tp, "FP_benign": len(ids) - tp,
                      "by_window": {str(w["window"]): {
                          "events": sum(1 for e in ids if gen_events[e]["window"] == w["window"]),
                          "TP": sum(1 for e in ids if gen_events[e]["window"] == w["window"] and labels[e] == 1),
                          "FP_benign": sum(1 for e in ids if gen_events[e]["window"] == w["window"] and labels[e] == 0)}
                          for w in cohort["windows"]},
                      "feature_clusters": len(set(clusters.values()))},
           "resamples": resamples, "seed": SEED}
    if not complete:
        # Dừng (ngắt mạch, trần chi phí, lỗi): không chấm, giữ A0, đóng băng (khai báo on_failure).
        out["decision"] = {"status": "not_run", "retrieval": "R9", "prompt": "v3", "guard": GUARD, "winner_arm": "A0",
                           "note": "v6 không chạy được, giữ A0 (R9 + v3 + g3), đóng băng RAG lab."}
        return out
    for cell, run in runs.items():
        if [r["event_id"] for r in run["report"]["events"]] != ids:
            raise ValueError(f"{cell}: danh sách event khác generation-input")
    rows = {cell: cf.event_rows(run, gen_events, quantiles) for cell, run in runs.items()}
    out["cells"] = {cell: {**CELLS[cell], "guard": GUARD, **cf.arm_summary(rows[cell], ids)} for cell in CELLS}
    for cell in CELLS:
        s = out["cells"][cell]
        s["cost_per_served_brief_usd"] = (s["cost_usd"] / s["served"]) if s["served"] else None
    out["axis1"] = cf.axis1_result(ret, rows, ids, gen_events, labels, clusters, resamples=resamples)
    out["r_win"] = "R10" if out["axis1"]["provisional_pass"] else "R9"
    a2_cell = "A2R10" if out["r_win"] == "R10" else "A2R9"
    comparator = "A1" if out["r_win"] == "R10" else "A0"
    rows_ax2 = {"A0": rows["A0"], "A1": rows["A1"], "A2": rows[a2_cell]}
    out["axis2"] = cf.axis2_result(rows_ax2, comparator, ids, gen_events, labels, clusters, resamples=resamples)
    out["axis2"]["a2_cell"] = a2_cell
    out["holm"] = cf.holm({"axis1": out["axis1"]["p_axis"], "axis2": out["axis2"]["p_axis"]})
    decision = cf.decide(out, True)
    decision["winner_cell"] = {"A0": "A0", "A1": "A1", "A2": a2_cell}[decision["winner_arm"]]
    out["decision"] = decision
    out["abstention_sensitivity"] = {
        "axis1": discordant_itt(rows["A0"], rows["A1"], ids, gen_events, labels, clusters, cf.AXIS1["kept_margin"]),
        "axis2": discordant_itt(rows[comparator], rows[a2_cell], ids, gen_events, labels, clusters,
                                cf.AXIS2["kept_margin"])}
    other = "A2R9" if a2_cell == "A2R10" else "A2R10"
    out["descriptive_unused_v4_cell"] = {"cell": other, "summary": out["cells"][other]}
    out["strata"] = cf.strata_breakdown(rows, ret, ids, gen_events, labels)
    out["retrieval"] = cf.retrieval_summary([ret[e][v] for e in ids for v in VARIANTS])
    out["error_taxonomy"] = error_taxonomy(raw_root, gen_events, labels)
    out["timeline"] = timeline_summary(raw_root)
    if kb_path is not None:
        out["shadow_guard_v5"] = cf.shadow_v5(runs, Path(raw_root), generation_input, kb_path, ids)
    return out


# ---------------------------------------------------------------------------------------------------------
# Bước 5: mẫu audit có che, gộp brief v5 cùng cấu hình nếu có
# ---------------------------------------------------------------------------------------------------------

V5_ARM_OF_CONFIG = {("R9", "v3"): "A0", ("R10", "v3"): "A1", ("R9", "v4"): "A2"}  # v5: A2 chạy trên R9


def v5_pool_arm(winner_cell: str) -> str | None:
    spec = CELLS[winner_cell]
    return V5_ARM_OF_CONFIG.get((spec["variant"], spec["prompt"]))


# ---------------------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------------------

def _fixture_arg(values: list[str]) -> dict[int, Path]:
    out = {}
    for v in values:
        w, p = v.split("=", 1)
        out[int(w)] = Path(p)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select-windows")
    s.add_argument("--dataset-root", type=Path, required=True)
    s.add_argument("--bundle-dir", type=Path, required=True)
    s.add_argument("--kb", type=Path, required=True)
    s.add_argument("--output", type=Path, required=True)
    s.add_argument("--processes", type=int, default=4)
    k = sub.add_parser("check-fixture")
    k.add_argument("--selection", type=Path, required=True)
    k.add_argument("--fixture", action="append", required=True)
    c = sub.add_parser("score-cohort")
    c.add_argument("--fixture", action="append", required=True)
    c.add_argument("--bundle-dir", type=Path, required=True)
    c.add_argument("--selection", type=Path, required=True)
    c.add_argument("--output", type=Path, required=True)
    r = sub.add_parser("retrieval")
    r.add_argument("--kb", type=Path, required=True)
    r.add_argument("--cohort", type=Path, required=True)
    r.add_argument("--output-dir", type=Path, required=True)
    y = sub.add_parser("canary")
    y.add_argument("--canary-input", type=Path, required=True)
    y.add_argument("--kb", type=Path, required=True)
    y.add_argument("--raw-root", type=Path, required=True)
    y.add_argument("--live", action="store_true")
    g = sub.add_parser("generate")
    g.add_argument("--generation-input", type=Path, required=True)
    g.add_argument("--kb", type=Path, required=True)
    g.add_argument("--raw-root", type=Path, required=True)
    g.add_argument("--live", action="store_true")
    a = sub.add_parser("analyze")
    a.add_argument("--generation-input", type=Path, required=True)
    a.add_argument("--retrieval-events", type=Path, required=True)
    a.add_argument("--raw-root", type=Path, required=True)
    a.add_argument("--cohort", type=Path, required=True)
    a.add_argument("--kb", type=Path)
    a.add_argument("--output", type=Path, required=True)
    u = sub.add_parser("audit-sample")
    u.add_argument("--final", type=Path, required=True)
    u.add_argument("--generation-input", type=Path, required=True)
    u.add_argument("--retrieval-events", type=Path, required=True)
    u.add_argument("--cohort", type=Path, required=True)
    u.add_argument("--raw-root", type=Path, required=True)
    u.add_argument("--v5-raw-root", type=Path, help="Raw v5 (để gộp brief cùng cấu hình theo khai báo)")
    u.add_argument("--v5-generation-input", type=Path)
    u.add_argument("--v5-retrieval-events", type=Path)
    u.add_argument("--sheet-dir", type=Path, required=True)
    u.add_argument("--key-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    decl = load_declaration()

    if args.cmd == "select-windows":
        check_frozen(decl, decl["frozen_for_steps"]["select"])
        out = select_windows(args.dataset_root, args.bundle_dir, args.kb, decl, processes=args.processes)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(out["selection"], ensure_ascii=False))
        return 0 if out["selection"]["status"] == "chosen" else 3
    if args.cmd == "check-fixture":
        sel = json.loads(args.selection.read_text(encoding="utf-8"))
        print(json.dumps(check_fixture(sel, _fixture_arg(args.fixture))))
        return 0
    if args.cmd == "score-cohort":
        from ml.adapter import PredictionAdapter

        check_frozen(decl, decl["frozen_for_steps"]["select"])
        sel = json.loads(args.selection.read_text(encoding="utf-8"))
        fixtures = _fixture_arg(args.fixture)
        check_fixture(sel, {w: p for w, p in fixtures.items()})
        adapter = PredictionAdapter(bundle_dir=args.bundle_dir, threshold_override=T_R)
        if adapter.model_version != MODEL_VERSION:
            parser.error("Bundle không phải model khai báo")
        out = score_cohort(fixtures, adapter)
        by_window = {s["window"]: s for s in sel["all_windows"]}
        for w in out["windows"]:
            if w["flagged_count"] != by_window[w["window"]]["flagged"]:
                raise ValueError(f"Cửa sổ {w['window']}: số flag khác lúc chọn")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({w["window"]: w["flagged_count"] for w in out["windows"]}))
        return 0
    if args.cmd == "retrieval":
        check_frozen(decl, decl["frozen_for_steps"]["retrieval"])
        summary = run_retrieval_step(args.kb, args.cohort, args.output_dir, decl)
        print(json.dumps({"events": summary["events"], "abstained": summary["abstained"],
                          "abstain_discordant": len(summary["abstain_discordant"])}))
        return 0
    if args.cmd in ("canary", "generate"):
        check_frozen(decl, decl["frozen_for_steps"]["generate"])
        if not args.live:
            parser.error("Lệnh này chỉ chạy với --live (Gemini thật, theo khai báo)")
        if cf.sha256_file(args.kb) != decl["kb"]["sha256"]:
            parser.error("kb.json khác sha256 khai báo")
        kb = json.loads(args.kb.read_text(encoding="utf-8"))
        ledger = Ledger(args.raw_root / "ledger.json")
        bucket = TokenBucket()
        if args.cmd == "canary":
            pre = preflight_model()
            rng = random.Random(SEED + 1)
            providers = {p: PacedProvider(live_inner(p, (MAX_RETRIES + 1) * CANARY_CALLS), ledger, bucket, rng=rng)
                         for p in ("v3", "v4")}
            res = {"utc": utc_now(), "preflight": pre}
            res.update(run_canary(args.canary_input, kb, providers) if pre.get("ok") else
                       {"pass": False, "note": "preflight thất bại, không gọi canary"})
            res["attempt_log"] = providers["v3"].attempt_log + providers["v4"].attempt_log
            res["ledger"] = dict(ledger.data)
            d = args.raw_root / "canary"
            d.mkdir(parents=True, exist_ok=True)
            n = len(list(d.glob("canary-*.json"))) + 1
            (d / f"canary-{n}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"pass": res["pass"], "ok_calls": res.get("ok_calls"),
                              "attempts_429": res.get("attempts_429"), "cost_usd": ledger.data["cost_usd"]}))
            return 0 if res["pass"] else 4
        canaries = sorted((args.raw_root / "canary").glob("canary-*.json"))
        if not canaries or not json.loads(canaries[-1].read_text(encoding="utf-8"))["pass"]:
            parser.error("Chưa có canary đạt; không chạy (khai báo llm.canary)")
        if (args.raw_root / "run.json").exists():
            parser.error("Đã có run.json: v6 chỉ chạy đúng một lần")
        n = len(json.loads(args.generation_input.read_text(encoding="utf-8"))["events"])
        providers = live_providers(n, ledger, bucket)
        out = run_generation(args.generation_input, kb, args.raw_root, providers, ledger)
        out["generation_input_sha256"] = cf.sha256_file(args.generation_input)
        out["kb_sha256"] = cf.sha256_file(args.kb)
        (args.raw_root / "run.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"complete": out["complete"], "stopped": out["stopped"], "cells": out["cells"],
                          "cost_usd": out["ledger"]["cost_usd"]}, ensure_ascii=False))
        return 0 if out["complete"] else 3
    if args.cmd == "analyze":
        check_frozen(decl, decl["frozen_for_steps"]["analyze"])
        cohort = json.loads(args.cohort.read_text(encoding="utf-8"))
        validate_cohort(cohort, decl)
        meta = json.loads((args.raw_root / "run.json").read_text(encoding="utf-8"))
        out = analyze(args.generation_input, args.retrieval_events, args.raw_root, cohort, kb_path=args.kb,
                      run_meta=meta)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"complete": out["complete"], "r_win": out.get("r_win"),
                          "p_axis1": out.get("axis1", {}).get("p_axis"), "decision": out["decision"]},
                         ensure_ascii=False))
        return 0
    if args.cmd == "audit-sample":
        from llm.lab import claim_audit, generation

        check_frozen(decl, decl["frozen_for_steps"]["analyze"])
        final = json.loads(args.final.read_text(encoding="utf-8"))
        winner = final["decision"].get("winner_cell", "A0")
        cohort = json.loads(args.cohort.read_text(encoding="utf-8"))
        gi, gen_events, ids, ret, labels, clusters = load_inputs(args.generation_input, args.retrieval_events, cohort)
        rows = cf.event_rows(cf.load_run(args.raw_root / winner), gen_events, generation.load_quantiles())
        chosen = cf.audit_select(ids, rows, labels)
        subset = args.key_dir / "subset-run-v6"
        cf.write_subset_run(args.raw_root / winner, chosen["TP"] + chosen["FP_benign"], subset)
        runs = [(f"confirm-v6-{winner}", subset, None)]
        pooled = None
        v5_arm = v5_pool_arm(winner)
        if v5_arm and args.v5_raw_root:
            v5_decl = cf.load_declaration()
            _, v5_events, v5_ids, _, v5_labels, _ = cf.load_inputs(args.v5_generation_input, args.v5_retrieval_events,
                                                                   v5_decl)
            v5_rows = cf.event_rows(cf.load_run(args.v5_raw_root / v5_arm), v5_events, generation.load_quantiles())
            v5_chosen = cf.audit_select(v5_ids, v5_rows, v5_labels)
            v5_subset = args.key_dir / "subset-run-v5"
            cf.write_subset_run(args.v5_raw_root / v5_arm, v5_chosen["TP"] + v5_chosen["FP_benign"], v5_subset)
            runs.append((f"confirm-final-{v5_arm}", v5_subset, None))
            pooled = {"v5_arm": v5_arm, **v5_chosen}
        manifest = claim_audit.sample(runs, args.sheet_dir, args.key_dir)
        selection = {"declaration": DECL_NAME, "winner_cell": winner, **chosen, "pooled_v5": pooled,
                     "claim_audit_manifest": manifest}
        (args.key_dir / "audit-selection.json").write_text(json.dumps(selection, ensure_ascii=False, indent=2) + "\n",
                                                           encoding="utf-8")
        print(json.dumps({"winner_cell": winner, "TP": len(chosen["TP"]), "FP_benign": len(chosen["FP_benign"]),
                          "pooled_v5": bool(pooled), "sample_total": manifest["sample_total"],
                          "sample_events": manifest.get("sample_events"), "meets_minimum": manifest["meets_minimum"]}))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
