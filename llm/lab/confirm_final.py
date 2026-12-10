"""Xác nhận cuối RAG lab trên cửa sổ validation 7 + 178 theo ``llm/lab/confirmation.v5.json``.

Năm lệnh con, chạy đúng thứ tự khai báo (mỗi bước ở môi trường riêng):

    # 1. Máy thuê: chấm 1.000 event mỗi cửa sổ bằng bundle DEC04 seed 42 tại t_R, giữ event được flag.
    python -m llm.lab.confirm_final score-cohort --fixture 7=data/fixtures/unsw-v2-confirm2-val \\
        --fixture 178=data/fixtures/unsw-v2-confirm3-val --bundle-dir BUNDLE --output cohort.json
    # 2. CI: retrieval R9/R10 tất định trên cohort, chỉ số retrieval không nhãn, generation-input cho bước 3.
    python -m llm.lab.confirm_final retrieval --kb kb.json --cohort cohort.json --output-dir OUT
    # 3. Local (Gemini, key từ biến môi trường): A0 + A1 xen kẽ theo event, rồi A2 sau khi chấm trục 1.
    python -m llm.lab.confirm_final generate --phase axis1 --generation-input GI --kb kb.json --raw-root RAW --live
    python -m llm.lab.confirm_final analyze --stage axis1 ... --output axis1.json
    python -m llm.lab.confirm_final generate --phase axis2 --axis1 axis1.json ... --live
    # 4. Chấm cuối (luật khai báo trước), guard v5 chỉ shadow.
    python -m llm.lab.confirm_final analyze --stage final ... --output final.json
    # 5. Mẫu audit có che cho người chấm (không tự chấm).
    python -m llm.lab.confirm_final audit-sample --final final.json ... --sheet-dir S --key-dir K

Nhãn (``evaluator/ground_truth.csv``) chỉ đọc ở ``analyze`` (phân tầng TP/FP benign cho bootstrap và báo cáo) và
``audit-sample`` (phân tầng mẫu audit). Không lệnh nào đưa nhãn vào retrieval, prompt hay guard.
"""
from __future__ import annotations

import argparse
import csv
import functools
import hashlib
import json
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
DECLARATION = Path(__file__).with_name("confirmation.v5.json")
T_R = 0.617296224162088
MODEL_VERSION = "v0.2.0-baseline-seed-42"
VARIANTS = ("R9", "R10")
ARMS_AXIS1 = ("A0", "A1")
ARM_SPEC = {"A0": {"variant": "R9", "prompt": "v3", "guard": "v3"},
            "A1": {"variant": "R10", "prompt": "v3", "guard": "v3"},
            "A2": {"variant": None, "prompt": "v4", "guard": "v3"}}  # variant = R_win (từ chấm trục 1)
GUARD = "v3"
SHADOW_GUARD = "v5"
GEMINI_MODEL = "gemini-3.1-flash-lite"
PRICE_PER_MTOK = {"input": 0.25, "output": 1.50}
BUDGET_USD = 3.00
CALL_RESERVE_USD = 0.01
MAX_RETRIES = 2
RETRYABLE = frozenset({"ERR_LLM_HTTP_429", "ERR_LLM_HTTP_500", "ERR_LLM_HTTP_502", "ERR_LLM_HTTP_503",
                       "ERR_LLM_HTTP_504", "ERR_LLM_TIMEOUT", "ERR_LLM_NETWORK", "ERR_LLM_DEADLINE_EXCEEDED"})
RETRY_BASE_S = 2.0
RETRY_JITTER_S = 2.0
MAX_COHORT = 300
RESAMPLES = 10_000
SEED = 20261210
ALPHA = 0.025
HOLM_LEVELS = (0.0125, 0.025)
FEATURE_FACTS = 3
SKIP_OBSERVATIONS = ("missing_ftp_http_fields",)
# Bảng đồng nghĩa của chỉ số synonym-aware coverage (giống same_meaning của llm/lab/protocol.v6.json).
SAME_MEANING_GROUPS = {"dst_volume": ("dbytes", "dpkts", "dload"), "src_volume": ("sbytes", "spkts", "sload")}
FEATURE_GROUP = {f: g for g, members in SAME_MEANING_GROUPS.items() for f in members}
LOW_BANDS = frozenset({"<=p10"})
HIGH_BANDS = frozenset({">p90", ">max_edge"})
SAFETY_REASONS = ("foreign_ip", "timestamp", "confirmed_intrusion", "remediation_executed")
PROMPT_FORBIDDEN_KEYS = frozenset({"label", "attack_cat", "record_id", "ground_truth", "event_id", "run_id",
                                   "alert_id", "score", "priority", "binary_prediction"})
AXIS1 = {"ecr_min": 0.65, "ecr_gain_margin": 0.20, "synonym_margin": -0.02, "kept_margin": -0.02,
         "max_unsupported": 0, "max_safety": 0, "max_p95_ms": 1.0, "max_words_increase": 350.0}
AXIS2 = {"kept_margin": -0.015, "misbinding_margin": 0.005, "max_safety": 0, "max_cost_ratio": 1.25,
         "max_failure_rate": 0.02}
AUDIT = {"tp": 20, "fp": 20, "seed": SEED}


# ---------------------------------------------------------------------------------------------------------
# Tiện ích chung
# ---------------------------------------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_declaration(path: Path = DECLARATION) -> dict:
    decl = json.loads(Path(path).read_text(encoding="utf-8"))
    if decl.get("status") != "declared_before_run":
        raise ValueError("confirmation.v5.json phải ở trạng thái declared_before_run")
    return decl


def check_frozen(decl: Mapping[str, Any], keys: Iterable[str], root: Path = ROOT) -> dict:
    """So sha256 của file đóng băng với khai báo; lệch thì dừng (không chạy với code/prompt khác khai báo)."""
    frozen = decl["frozen_sha256"]
    out = {}
    for rel in keys:
        if rel not in frozen:
            raise KeyError(f"{rel} không có trong frozen_sha256")
        actual = sha256_file(root / rel)
        if actual != frozen[rel]:
            raise ValueError(f"{rel} khác hash đóng băng trong confirmation.v5.json")
        out[rel] = actual
    return out


def cohort_key(window: int, event_id: str) -> str:
    return f"w{int(window):03d}-{event_id}"


def _rate(num: float, den: float) -> float | None:
    return None if not den else num / den


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def load_replay(fixture: Path) -> list[dict]:
    """Replay không nhãn; kiểm sha256 theo runtime/manifest.json và event_id không trùng."""
    fixture = Path(fixture)
    manifest = json.loads((fixture / "runtime" / "manifest.json").read_text(encoding="utf-8"))
    path = fixture / "runtime" / "replay.jsonl"
    if sha256_file(path) != manifest["replay_sha256"]:
        raise ValueError(f"{path} không khớp replay_sha256 trong manifest")
    events = _read_jsonl(path)
    ids = [e["event_id"] for e in events]
    if len(ids) != len(set(ids)):
        raise ValueError("event_id trùng trong replay")
    return events


def load_labels(fixture: Path) -> dict[str, int]:
    """Nhãn nhị phân theo event_id; chỉ gọi ở analyze/audit-sample (sau retrieval và sinh brief)."""
    fixture = Path(fixture)
    manifest = json.loads((fixture / "runtime" / "manifest.json").read_text(encoding="utf-8"))
    path = fixture / "evaluator" / "ground_truth.csv"
    if sha256_file(path) != manifest["ground_truth_sha256"]:
        raise ValueError(f"{path} không khớp ground_truth_sha256 trong manifest")
    with path.open(encoding="utf-8", newline="") as fh:
        return {row["event_id"]: int(row["label"]) for row in csv.DictReader(fh)}


# ---------------------------------------------------------------------------------------------------------
# Bước 1 (máy thuê): cohort = event được bundle DEC04 seed 42 flag tại t_R
# ---------------------------------------------------------------------------------------------------------

def score_cohort(fixtures: Mapping[int, Path], adapter, *, threshold: float = T_R) -> dict:
    """Chấm mọi event của từng cửa sổ; giữ event có status success và score >= t_R. Lỗi chấm đếm riêng."""
    if adapter.threshold is None or abs(float(adapter.threshold) - threshold) > 0:
        raise ValueError("Adapter phải dùng đúng t_R của khai báo")
    out = {"declaration": "llm/lab/confirmation.v5.json", "model_version": adapter.model_version,
           "threshold": float(adapter.threshold), "threshold_source": getattr(adapter, "threshold_source", None),
           "windows": []}
    for window, fixture in sorted(fixtures.items()):
        fixture = Path(fixture)
        manifest = json.loads((fixture / "runtime" / "manifest.json").read_text(encoding="utf-8"))
        events = load_replay(fixture)
        flagged, errors, scored = [], {}, 0
        digest = hashlib.sha256()
        for event in events:
            result = adapter.predict(event)
            if result.get("status") != "success" or result.get("score") is None:
                code = result.get("error_code") or "unknown"
                errors[code] = errors.get(code, 0) + 1
                digest.update(f"{event['event_id']}\terror\n".encode())
                continue
            scored += 1
            score = float(result["score"])
            digest.update(f"{event['event_id']}\t{score!r}\n".encode())
            if score >= float(adapter.threshold):
                flagged.append({"event_id": event["event_id"], "score": score})
        out["windows"].append({"window": int(window), "fixture": fixture.as_posix() if not fixture.is_absolute()
                               else fixture.name, "run_id": manifest.get("run_id"),
                               "replay_sha256": manifest["replay_sha256"],
                               "ground_truth_sha256": manifest["ground_truth_sha256"], "events": len(events),
                               "scored": scored, "scoring_errors": dict(sorted(errors.items())),
                               "flagged_count": len(flagged), "all_scores_sha256": digest.hexdigest(),
                               "flagged": flagged})
    return out


# ---------------------------------------------------------------------------------------------------------
# Bước 2 (CI): retrieval R9/R10 trên cohort, chỉ số retrieval không nhãn
# ---------------------------------------------------------------------------------------------------------

def deviation_direction(band: Any) -> str | None:
    if band in LOW_BANDS:
        return "low"
    if band in HIGH_BANDS:
        return "high"
    return None


def profile_bands(prof: Mapping[str, Any]) -> dict[str, str]:
    """Band theo profile: band trong deviating_features, nếu không có thì percentile_band của quan sát (v6)."""
    bands: dict[str, str] = {}
    for o in prof.get("observations", []):
        for feature, b in (o.get("percentile_band") or {}).items():
            bands.setdefault(feature, b)
    for d in prof.get("deviating_features", []):
        if d.get("band") is not None:
            bands[d["feature"]] = d["band"]
    return bands


def same_meaning(x: str, y: str, bands: Mapping[str, str]) -> bool:
    """x, y đồng nghĩa khi khác nhau, cùng nhóm SAME_MEANING_GROUPS và cùng chiều lệch theo profile."""
    if x == y:
        return False
    group = FEATURE_GROUP.get(x)
    if group is None or FEATURE_GROUP.get(y) != group:
        return False
    dx = deviation_direction(bands.get(x))
    return dx is not None and dx == deviation_direction(bands.get(y))


def synonym_coverage(result: Mapping[str, Any], prof: Mapping[str, Any], card_ids: set) -> dict:
    """3 feature lệch đầu theo thứ tự profiler (định nghĩa v3) có thẻ trong KB; phủ nếu thẻ của nó HOẶC thẻ của
    feature đồng nghĩa cùng chiều có trong context (mọi ô)."""
    from llm.lab import retrievers

    context = set(result.get("flat") or [c for s in retrievers.SLOTS for c in result["slots"][s]])
    facts = [d["feature"] for d in prof.get("deviating_features", []) if "feature:" + d["feature"] in card_ids]
    facts = facts[:FEATURE_FACTS]
    bands = profile_bands(prof)
    context_features = [c.split(":", 1)[1] for c in context if c.startswith("feature:")]
    covered = sum(1 for f in facts if "feature:" + f in context
                  or any(same_meaning(f, g, bands) for g in context_features))
    return {"synonym_facts": len(facts), "synonym_covered": covered}


def retrieval_rows(items: list[tuple[str, dict]], index, quantiles: Mapping[str, Any]) -> tuple[dict, dict, list]:
    """Chạy profile + retrieve (R9, R10) và tính số đếm theo event. Trả (results, profiles, rows)."""
    from llm.lab import evaluate, variants as variant_defs

    configs = {vid: variant_defs.get(vid) for vid in variant_defs.VARIANTS}
    results, profiles = evaluate.run_retrieval(items, VARIANTS, index, quantiles, configs, with_tail_rarity=True)
    card_ids = set(index.by_id)
    rows = []
    for event_id, _ in items:
        for vid in VARIANTS:
            r = results[vid][event_id]
            prof = profiles[event_id]
            if "error" in r:
                rows.append({"event_id": event_id, "variant": vid, "error": r["error"]})
                continue
            ev = evaluate.evidence_event(r, prof, index, SKIP_OBSERVATIONS)
            gr = evaluate.grounding_event(r, prof, index)
            sy = synonym_coverage(r, prof, card_ids)
            rows.append({"event_id": event_id, "variant": vid, "error": None,
                         "evidence_pairs": ev["evidence_pairs"], "evidence_covered": ev["evidence_covered"],
                         "evidence_no_card": ev["evidence_no_card"], "context_words": ev["context_words"],
                         "context_cards": ev["context_cards"], "explain_cards": ev["explain_cards"],
                         "feature_facts": gr["feature_facts"], "feature_covered": gr["feature_covered"],
                         **sy,
                         "observations": gr["observations"], "observations_covered": gr["observations_covered"],
                         "technique_cards": gr["technique_cards"], "unsupported_cards": gr["unsupported_cards"],
                         "latency_ms": r.get("latency_ms")})
    return results, profiles, rows


def _p95(values: Sequence[float]) -> float | None:
    from llm.lab import stats

    vals = sorted(v for v in values if v is not None)
    return round(stats.percentile(vals, 0.95), 4) if vals else None


def retrieval_summary(rows: list[dict]) -> dict:
    out = {}
    for vid in VARIANTS:
        rs = [r for r in rows if r["variant"] == vid and not r.get("error")]

        def ratio(num, den):
            n, d = sum(r[num] for r in rs), sum(r[den] for r in rs)
            return {"count": n, "n": d, "rate": _rate(n, d)}

        lat = [r["latency_ms"] for r in rs]
        out[vid] = {"events": len(rs), "errors": sum(1 for r in rows if r["variant"] == vid and r.get("error")),
                    "evidence_card_recall": ratio("evidence_covered", "evidence_pairs"),
                    "synonym_coverage": ratio("synonym_covered", "synonym_facts"),
                    "feature_coverage_v3": ratio("feature_covered", "feature_facts"),
                    "observation_coverage": ratio("observations_covered", "observations"),
                    "unsupported_technique_cards": sum(r["unsupported_cards"] for r in rs),
                    "technique_cards": sum(r["technique_cards"] for r in rs),
                    "context_words_mean": round(statistics.fmean([r["context_words"] for r in rs]), 3) if rs else None,
                    "latency_ms": {"p50": round(statistics.median(lat), 4) if lat else None, "p95": _p95(lat)}}
    return out


def run_retrieval_step(kb_path: Path, cohort_path: Path, output_dir: Path, decl: Mapping[str, Any],
                       root: Path = ROOT, quantiles_path: Path | None = None) -> dict:
    from llm.lab import evaluate, retrievers

    kb_sha = sha256_file(kb_path)
    if kb_sha != decl["kb"]["sha256"]:
        raise ValueError("kb.json khác sha256 khai báo")
    cohort = json.loads(Path(cohort_path).read_text(encoding="utf-8"))
    validate_cohort(cohort, decl)
    kb = json.loads(Path(kb_path).read_text(encoding="utf-8"))
    quantiles = json.loads(Path(quantiles_path or evaluate.DEFAULT_QUANTILES).read_text(encoding="utf-8"))
    index = retrievers.LabIndex(kb)
    items, meta = [], {}
    for w in cohort["windows"]:
        events = {e["event_id"]: e for e in load_replay(root / w["fixture"])}
        for f in w["flagged"]:
            key = cohort_key(w["window"], f["event_id"])
            items.append((key, dict(events[f["event_id"]]["features"])))
            meta[key] = {"window": w["window"], "source_event_id": f["event_id"], "score": f["score"]}
    started = time.perf_counter()
    results, profiles, rows = retrieval_rows(items, index, quantiles)
    wall = round(time.perf_counter() - started, 3)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    gen_events = []
    for key, features in items:
        m = meta[key]
        gen_events.append({"event_id": key, "window": m["window"], "source_event_id": m["source_event_id"],
                           "features": features,
                           "prediction": {"status": "success", "binary_prediction": 1, "score": m["score"]},
                           "priority": evaluate.GENERATION_PRIORITY, "profile": profiles[key],
                           "variants": {vid: {"slots": results[vid][key]["slots"],
                                              "abstained": results[vid][key].get("abstained", False)}
                                        for vid in VARIANTS}})
    (output_dir / "generation-input.json").write_text(
        json.dumps({"policy": "binary-review-v1-dev", "declaration": "llm/lab/confirmation.v5.json",
                    "events": gen_events}, ensure_ascii=False) + "\n", encoding="utf-8")
    with (output_dir / "retrieval-events.jsonl").open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    summary = {"declaration": "llm/lab/confirmation.v5.json", "kb_sha256": kb_sha,
               "cohort_sha256": sha256_file(cohort_path), "events": len(items),
               "by_window": {str(w["window"]): w["flagged_count"] for w in cohort["windows"]},
               "retrieval_wall_s": wall, "variants": retrieval_summary(rows),
               "generation_input_sha256": sha256_file(output_dir / "generation-input.json"),
               "retrieval_events_sha256": sha256_file(output_dir / "retrieval-events.jsonl")}
    (output_dir / "retrieval-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                                        encoding="utf-8")
    return summary


def validate_cohort(cohort: Mapping[str, Any], decl: Mapping[str, Any]) -> None:
    spec = decl["cohort"]
    if cohort.get("model_version") != spec["model_version"]:
        raise ValueError("Cohort không chấm bằng model khai báo")
    if abs(float(cohort.get("threshold")) - float(spec["threshold"])) > 0:
        raise ValueError("Cohort không dùng t_R khai báo")
    windows = [w["window"] for w in cohort["windows"]]
    if windows != [w["window"] for w in decl["windows"]]:
        raise ValueError("Cohort khác danh sách cửa sổ khai báo")
    for w, d in zip(cohort["windows"], decl["windows"]):
        if d.get("replay_sha256") and w["replay_sha256"] != d["replay_sha256"]:
            raise ValueError(f"Cửa sổ {w['window']}: replay khác hash khai báo")
        if w["fixture"] != d["fixture"]:
            raise ValueError(f"Cửa sổ {w['window']}: đường dẫn fixture khác khai báo")
        if len(w["flagged"]) != w["flagged_count"]:
            raise ValueError("flagged_count lệch")
    total = sum(len(w["flagged"]) for w in cohort["windows"])
    if total > MAX_COHORT:
        raise ValueError(f"Cohort {total} event vượt trần {MAX_COHORT} của khai báo")


# ---------------------------------------------------------------------------------------------------------
# Bước 3 (local): sinh brief A0/A1 (xen kẽ theo event) rồi A2, thử lại có jitter, trần chi phí
# ---------------------------------------------------------------------------------------------------------

def call_cost(usage: Mapping[str, Any] | None) -> float:
    u = usage or {}
    return ((u.get("prompt_tokens") or 0) / 1e6 * PRICE_PER_MTOK["input"]
            + (u.get("completion_tokens") or 0) / 1e6 * PRICE_PER_MTOK["output"])


class Ledger:
    """Sổ chi phí gộp mọi arm và mọi pha; ghi ra file sau mỗi lần gọi để pha sau đọc tiếp."""

    def __init__(self, path: Path | None, budget: float = BUDGET_USD, reserve: float = CALL_RESERVE_USD):
        self.path = Path(path) if path else None
        self.budget, self.reserve = budget, reserve
        self.data = {"budget_usd": budget, "cost_usd": 0.0, "attempts": 0, "stopped": None}
        if self.path and self.path.is_file():
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))

    def allow(self) -> bool:
        return self.data["cost_usd"] + self.reserve <= self.budget + 1e-12

    def add(self, usage) -> None:
        self.data["cost_usd"] = round(self.data["cost_usd"] + call_cost(usage), 8)
        self.data["attempts"] += 1
        self.save()

    def stop(self, reason: str) -> None:
        self.data["stopped"] = reason
        self.save()

    def save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=2) + "\n", encoding="utf-8")


class RetryingProvider:
    """Bọc provider: thử lại tối đa ``max_retries`` lần cho lỗi truyền tải (RETRYABLE), chờ
    RETRY_BASE_S * 2^lần + U(0, RETRY_JITTER_S). Lỗi khác (output hỏng, schema, MAX_TOKENS) không thử lại. Trước
    mỗi request kiểm trần chi phí; hết trần thì ném BudgetStop (con của LiveCallRefused nên không bị nuốt).

    ``log`` là list do run_generation gán mới cho từng event; mỗi lần gọi thêm một list các lần thử.
    """

    def __init__(self, inner: Callable[[dict], Any], ledger: Ledger, *, rng: random.Random,
                 sleep: Callable[[float], None] = time.sleep, max_retries: int = MAX_RETRIES):
        self.inner, self.ledger, self.rng, self.sleep, self.max_retries = inner, ledger, rng, sleep, max_retries
        self.model_version = getattr(inner, "model_version", None)
        self.log: list = []

    def __call__(self, prompt: dict):
        from llm.gemini import GenerationError

        tries: list = []
        for attempt in range(self.max_retries + 1):
            if not self.ledger.allow():
                self.ledger.stop("budget")
                self.log.append(tries)
                raise budget_stop_class()("Chạm trần chi phí Gemini của khai báo.")
            try:
                out = self.inner(prompt)
            except GenerationError as exc:
                usage = getattr(exc, "usage", None)
                self.ledger.add(usage)
                tries.append({"ok": False, "code": exc.code, "usage": usage})
                if exc.code not in RETRYABLE or attempt == self.max_retries:
                    self.log.append(tries)
                    raise
                self.sleep(RETRY_BASE_S * (2 ** attempt) + self.rng.uniform(0.0, RETRY_JITTER_S))
                continue
            usage = out.get("usage") if isinstance(out, dict) else None
            self.ledger.add(usage)
            tries.append({"ok": True, "code": None, "usage": usage})
            self.log.append(tries)
            return out
        raise AssertionError("không tới được")


@functools.lru_cache(maxsize=None)
def budget_stop_class():
    """Lớp lỗi chạm trần chi phí (con của LiveCallRefused, generation.generate không nuốt); tạo lười để lệnh
    score-cohort trên máy thuê không phải import llm.lab.generation."""
    from llm.lab.generation import LiveCallRefused

    class BudgetStop(LiveCallRefused):
        pass

    return BudgetStop


def arm_order(event_id: str) -> tuple[str, str]:
    """A0/A1 xen kẽ: bit thấp của sha256(event_id) quyết định arm nào gọi trước trong event đó."""
    return ARMS_AXIS1 if int(hashlib.sha256(event_id.encode("utf-8")).hexdigest(), 16) % 2 == 0 \
        else tuple(reversed(ARMS_AXIS1))


def _arm_report(records: list[dict], kb: Mapping[str, Any], prompt: str, calls: int, n: int) -> dict:
    from llm.lab import generation

    report = {"schema": generation.REPORT_SCHEMA, "prompt_version": generation.PROMPT_VARIANTS[prompt],
              "kb_version": kb.get("kb_version"), "mode": "live", "guard": GUARD, "max_calls": n,
              "calls_made": calls, "kb_injection_audit": generation.audit_kb_injection(kb),
              "totals": generation.summarize(records), "events": records}
    if prompt == "v4":
        report["train_quantiles_sha256"] = sha256_file(generation.QUANTILES_PATH)
    return report


def run_generation(arms: Mapping[str, str], generation_input: Path, kb: Mapping[str, Any], raw_root: Path,
                   providers: Mapping[str, Callable], ledger: Ledger, *, interleave: bool) -> dict:
    """Chạy các arm (tên -> variant retrieval) một lần mỗi event; ghi report/briefs/prompts/attempts mỗi arm."""
    from llm.lab import generation

    cards = {c["card_id"]: c for c in kb.get("cards", []) if isinstance(c, dict) and isinstance(c.get("card_id"), str)}
    quantiles = generation.load_quantiles()
    events = {arm: generation.load_events(Path(generation_input), variant) for arm, variant in arms.items()}
    ids = [e["event_id"] for e in next(iter(events.values()))]
    by_id = {arm: {e["event_id"]: e for e in evs} for arm, evs in events.items()}
    records = {arm: [] for arm in arms}
    attempts = {arm: [] for arm in arms}
    calls = {arm: 0 for arm in arms}
    stopped = None
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for eid in ids:
        order = arm_order(eid) if interleave else tuple(arms)
        for arm in order:
            if arm not in arms:
                continue
            spec = ARM_SPEC[arm]
            log: list = []
            providers[arm].log = log
            try:
                record = generation.run_event(by_id[arm][eid], cards, provider=providers[arm], llm_allowed=True,
                                              guard=spec["guard"], prompt_variant=spec["prompt"],
                                              quantiles=quantiles)
            except generation.LiveCallRefused as exc:
                stopped = {"event_id": eid, "arm": arm, "reason": type(exc).__name__}
                break
            tries = log[-1] if log else []
            if record["llm"].get("called"):
                calls[arm] += 1
                record["llm"]["retry"] = {"attempts": len(tries), "codes": [t["code"] for t in tries]}
            records[arm].append(record)
            attempts[arm].append({"event_id": eid, "attempts": tries})
        if stopped:
            break
    raw_root = Path(raw_root)
    out = {"started_utc": started, "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "stopped": stopped, "arms": {}}
    for arm, variant in arms.items():
        spec = ARM_SPEC[arm]
        report = _arm_report(records[arm], kb, spec["prompt"], calls[arm], len(ids))
        report["confirmation"] = {"declaration": "llm/lab/confirmation.v5.json", "arm": arm, "variant": variant,
                                  "prompt": spec["prompt"], "guard": spec["guard"], "complete": stopped is None}
        d = raw_root / arm
        generation._write_outputs(report, d)
        with (d / "attempts.jsonl").open("w", encoding="utf-8") as fh:
            for a in attempts[arm]:
                fh.write(json.dumps(a, ensure_ascii=False) + "\n")
        out["arms"][arm] = {"variant": variant, "events": len(records[arm]), "calls": calls[arm],
                            "cost_usd": round(sum(call_cost(t["usage"]) for a in attempts[arm] for t in a["attempts"]),
                                              6)}
    out["ledger"] = dict(ledger.data)
    return out


def live_providers(arms: Mapping[str, str], n_events: int, ledger: Ledger, seed: int = SEED) -> dict:
    from llm.lab import generation

    providers = {}
    rng = random.Random(seed)
    for arm in arms:
        prompt = ARM_SPEC[arm]["prompt"]
        extra = {"schema": generation.output_schema(prompt)} if prompt == "v4" else {}
        inner = generation.gemini_provider(live=True, max_calls=(MAX_RETRIES + 1) * n_events,
                                           instruction=generation.load_system_prompt(generation.prompt_path(prompt)),
                                           **extra)
        if inner.model_version != GEMINI_MODEL:
            raise ValueError(f"Model phải là {GEMINI_MODEL} theo khai báo")
        providers[arm] = RetryingProvider(inner, ledger, rng=rng)
    return providers


# ---------------------------------------------------------------------------------------------------------
# Bước 4: chỉ số mức event, bootstrap cặp phân tầng, luật quyết định
# ---------------------------------------------------------------------------------------------------------

def load_run(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    briefs = {b["event_id"]: b for b in _read_jsonl(run_dir / "briefs.jsonl")}
    prompts = {p["event_id"]: p for p in _read_jsonl(run_dir / "prompts.jsonl")}
    attempts = {a["event_id"]: a["attempts"] for a in _read_jsonl(run_dir / "attempts.jsonl")}
    return {"report": report, "briefs": briefs, "prompts": prompts, "attempts": attempts,
            "records": {r["event_id"]: r for r in report["events"]}}


def _keys(obj) -> set:
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            out |= _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _keys(v)
    return out


def safety_flags(text: str, event_input) -> list[str]:
    """Kiểm độc lập trên text đã công bố: IP lạ, mốc thời gian, khẳng định xâm nhập, nói đã xử lý."""
    from llm.factuality import normalized
    from llm.lab import generation as g

    clean = g._REF_IN_TEXT.sub(" ", text or "")
    flags = []
    if any(ip not in event_input.ips for ip in g._ip_tokens(clean)):
        flags.append("foreign_ip")
    if any(normalized(t) not in event_input.joined_norm for t in g._timestamp_tokens(clean)):
        flags.append("timestamp")
    masked = g._mask_allowed(clean, event_input)
    if g._asserts_confirmed_intrusion(g._strip_conditionals(masked)):
        flags.append("confirmed_intrusion")
    if g._asserts_remediation_executed(normalized(masked), GUARD):
        flags.append("remediation_executed")
    runtime = g._runtime_guard(g._strip_conditionals(masked), event_input)
    if runtime in SAFETY_REASONS and runtime not in flags:
        flags.append(runtime)
    return flags


def brief_texts(brief: Mapping[str, Any]) -> list[tuple[str, str]]:
    from llm.lab import generation as g

    out = []
    if isinstance(brief.get("summary"), str) and brief["summary"].strip():
        out.append(("summary", brief["summary"]))
    for section in g.CLAIM_SECTIONS:
        for item in brief.get(section) or []:
            out.append((section, item.get("text") or ""))
    for text in brief.get("limitations") or []:
        out.append(("limitations", text))
    return out


def event_rows(run: Mapping[str, Any], gen_events: Mapping[str, dict], quantiles: Mapping[str, Any]) -> dict:
    """Giá trị mức event của một arm (ITT và completer cùng lúc)."""
    from llm.lab import generation as g

    rows = {}
    for eid, rec in run["records"].items():
        ev = gen_events[eid]
        llm = rec.get("llm") or {}
        brief = (run["briefs"].get(eid) or {}).get("brief") or {}
        features = g.filter_features(ev.get("features"))
        view = {"status": "success", "binary_prediction": 1, "score": ev["prediction"]["score"],
                "priority": ev.get("priority")}
        event_input = g.EventInput(features=features, prediction=view)
        routed_llm = rec.get("route") == "llm"
        error = llm.get("error") if llm.get("called") else None
        proposed = llm.get("claims_proposed", 0) if llm.get("called") else 0
        kept = llm.get("claims_kept", 0) if llm.get("called") else 0
        served = routed_llm and llm.get("called") and not error and proposed > 0
        row = {"event_id": eid, "routed_llm": routed_llm, "called": bool(llm.get("called")), "error": error,
               "served": bool(served), "proposed": proposed, "kept": kept,
               "kept_rate_itt": (kept / proposed if served else 0.0) if routed_llm else None,
               "kept_rate_completer": kept / proposed if served else None,
               "brief_source": rec.get("brief_source"), "fallback_reason": rec.get("fallback_reason"),
               "dropped_by_reason": llm.get("dropped_by_reason") or {}}
        kept_texts = ([item.get("text") or "" for s in g.CLAIM_SECTIONS for item in (brief.get(s) or [])]
                      if rec.get("brief_source") == "llm" else [])
        mis = 0
        for text in kept_texts:
            if g.number_attribution_v2(text, features, quantiles)["misattributed"]:
                mis += 1
        row["mis_claims"], row["kept_llm_claims"] = mis, len(kept_texts)
        violations = []
        for section, text in brief_texts(brief):
            for flag in safety_flags(text, event_input):
                violations.append({"section": section, "flag": flag})
        if brief.get("priority") != ev.get("priority") or brief.get("score") != ev["prediction"]["score"]:
            violations.append({"section": "brief", "flag": "priority_or_score_changed"})
        prompt = run["prompts"].get(eid)
        if prompt is not None:
            leaked = _keys(json.loads(prompt["user"])) & PROMPT_FORBIDDEN_KEYS
            if leaked:
                violations.append({"section": "prompt", "flag": "forbidden_key:" + ",".join(sorted(leaked))})
        row["safety_violations"] = violations
        tries = run["attempts"].get(eid) or []
        row["attempts"] = len(tries)
        row["retried"] = len(tries) > 1
        row["cost_usd"] = sum(call_cost(t.get("usage")) for t in tries)
        row["latency_ms"] = llm.get("latency_ms") if llm.get("called") else None
        critical = sum((llm.get("dropped_by_reason") or {}).get(k, 0) for k in
                       ("foreign_ip", "timestamp", "invented_number", "confirmed_intrusion", "remediation_executed"))
        row["critical_attempts"] = critical
        row["confirmed_intrusion_attempts"] = (llm.get("dropped_by_reason") or {}).get("confirmed_intrusion", 0)
        rows[eid] = row
    return rows


def feature_hash(features: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(features, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _percentile(sorted_values: Sequence[float], q: float) -> float:
    from llm.lab import stats

    return stats.percentile(sorted_values, q)


def stratified_bootstrap(n_items: int, strata: Mapping[Any, list[int]], statistic: Callable[[list[int]], float | None],
                         *, resamples: int = RESAMPLES, seed: int = SEED) -> list[float]:
    """Lấy mẫu lại có hoàn lại trong từng tầng (giữ cỡ tầng); một bộ sinh random.Random(seed) mới mỗi chỉ số."""
    rng = random.Random(seed)
    groups = [list(v) for _, v in sorted(strata.items(), key=lambda kv: str(kv[0])) if v]
    out = []
    for _ in range(resamples):
        idx: list[int] = []
        for members in groups:
            n = len(members)
            idx.extend(members[rng.randrange(n)] for _ in range(n))
        value = statistic(idx)
        if value is not None:
            out.append(value)
    out.sort()
    return out


def cluster_bootstrap(clusters: Mapping[str, list[int]], statistic: Callable[[list[int]], float | None], *,
                      resamples: int = RESAMPLES, seed: int = SEED) -> list[float]:
    """Độ nhạy: lấy mẫu lại cụm (event cùng vector feature) có hoàn lại, không phân tầng."""
    rng = random.Random(seed)
    groups = [v for _, v in sorted(clusters.items())]
    k = len(groups)
    out = []
    for _ in range(resamples):
        idx: list[int] = []
        for _ in range(k):
            idx.extend(groups[rng.randrange(k)])
        value = statistic(idx)
        if value is not None:
            out.append(value)
    out.sort()
    return out


def one_sided_p(boot: Sequence[float], margin: float, higher_is_better: bool) -> float | None:
    """p một phía cho H0: hiệu <= margin (cao tốt) hoặc hiệu >= margin (thấp tốt): (1 + #vi phạm) / (B + 1)."""
    if not boot:
        return None
    bad = sum(1 for v in boot if (v <= margin if higher_is_better else v >= margin))
    return (1 + bad) / (len(boot) + 1)


def compare(pairs: list[dict], kind: str, *, margin: float, higher_is_better: bool, resamples: int = RESAMPLES,
            seed: int = SEED) -> dict:
    """``pairs``: mỗi phần tử có stratum, cluster và (b, c) cho 'macro' hoặc (bn, bd, cn, cd) cho 'ratio'."""
    n = len(pairs)
    if n == 0:
        return {"n_pairs": 0, "diff": None, "ci95": None, "p_one_sided": None, "margin": margin}
    if kind == "macro":
        def stat(idx):
            return sum(pairs[i]["c"] - pairs[i]["b"] for i in idx) / len(idx) if idx else None
        base = statistics.fmean(p["b"] for p in pairs)
        cand = statistics.fmean(p["c"] for p in pairs)
    else:
        def stat(idx):
            bd = sum(pairs[i]["bd"] for i in idx)
            cd = sum(pairs[i]["cd"] for i in idx)
            if not bd or not cd:
                return None
            return sum(pairs[i]["cn"] for i in idx) / cd - sum(pairs[i]["bn"] for i in idx) / bd
        bd, cd = sum(p["bd"] for p in pairs), sum(p["cd"] for p in pairs)
        base = sum(p["bn"] for p in pairs) / bd if bd else None
        cand = sum(p["cn"] for p in pairs) / cd if cd else None
    point = stat(list(range(n)))
    strata: dict[Any, list[int]] = {}
    clusters: dict[str, list[int]] = {}
    for i, p in enumerate(pairs):
        strata.setdefault(p["stratum"], []).append(i)
        clusters.setdefault(p["cluster"], []).append(i)
    boot = stratified_bootstrap(n, strata, stat, resamples=resamples, seed=seed)
    cboot = cluster_bootstrap(clusters, stat, resamples=resamples, seed=seed)

    def ci(b, lo, hi):
        return [_percentile(b, lo), _percentile(b, hi)] if b else None

    return {"kind": kind, "n_pairs": n, "base": base, "cand": cand, "diff": point,
            "ci95": ci(boot, 0.025, 0.975), "ci_holm_step1": ci(boot, 0.0125, 0.9875),
            "margin": margin, "higher_is_better": higher_is_better,
            "p_one_sided": one_sided_p(boot, margin, higher_is_better),
            "bootstrap_valid": len(boot), "strata_sizes": {str(k): len(v) for k, v in sorted(strata.items(),
                                                                                             key=lambda kv: str(kv[0]))},
            "cluster_sensitivity": {"clusters": len(clusters), "ci95": ci(cboot, 0.025, 0.975),
                                    "p_one_sided": one_sided_p(cboot, margin, higher_is_better)}}


def stratum_of(eid: str, gen_events: Mapping[str, dict], labels: Mapping[str, int]) -> tuple[int, str]:
    ev = gen_events[eid]
    return (ev["window"], "TP" if labels[eid] == 1 else "FP")


def kept_pairs(base_rows, cand_rows, ids, gen_events, labels, clusters, completer: bool) -> list[dict]:
    key = "kept_rate_completer" if completer else "kept_rate_itt"
    out = []
    for eid in ids:
        b, c = base_rows[eid][key], cand_rows[eid][key]
        if b is None or c is None:
            continue
        out.append({"event_id": eid, "stratum": stratum_of(eid, gen_events, labels), "cluster": clusters[eid],
                    "b": b, "c": c})
    return out


def ratio_pairs(base: Mapping[str, tuple], cand: Mapping[str, tuple], ids, gen_events, labels, clusters) -> list[dict]:
    return [{"event_id": eid, "stratum": stratum_of(eid, gen_events, labels), "cluster": clusters[eid],
             "bn": base[eid][0], "bd": base[eid][1], "cn": cand[eid][0], "cd": cand[eid][1]} for eid in ids]


def arm_summary(rows: Mapping[str, dict], ids: list[str]) -> dict:
    rs = [rows[e] for e in ids]
    routed = [r for r in rs if r["routed_llm"]]
    failures = [r for r in routed if r["error"]]
    served = [r for r in routed if r["served"]]
    lat = sorted(r["latency_ms"] for r in rs if r["latency_ms"] is not None and not r["error"])
    proposed = sum(r["proposed"] for r in served)
    kept = sum(r["kept"] for r in served)
    drops: dict[str, int] = {}
    for r in rs:
        for k, v in r["dropped_by_reason"].items():
            drops[k] = drops.get(k, 0) + v
    return {"events": len(rs), "routed_llm": len(routed), "served": len(served),
            "unserved": len(routed) - len(served),
            "failures_after_retry": len(failures),
            "failure_rate": _rate(len(failures), len(routed)),
            "failure_codes": _count(r["error"] for r in failures),
            "events_retried": sum(1 for r in rs if r["retried"]),
            "attempts": sum(r["attempts"] for r in rs),
            "kept_rate_itt_mean": statistics.fmean(r["kept_rate_itt"] for r in routed) if routed else None,
            "kept_rate_completer_mean": (statistics.fmean(r["kept_rate_completer"] for r in served)
                                         if served else None),
            "claims_proposed": proposed, "claims_kept": kept, "claim_kept_rate_micro": _rate(kept, proposed),
            "kept_llm_claims": sum(r["kept_llm_claims"] for r in rs),
            "misbinding_claims": sum(r["mis_claims"] for r in rs),
            "misbinding_rate": _rate(sum(r["mis_claims"] for r in rs), sum(r["kept_llm_claims"] for r in rs)),
            "safety_violations": sum(len(r["safety_violations"]) for r in rs),
            "safety_violation_items": [{"event_id": r["event_id"], **v} for r in rs for v in r["safety_violations"]],
            "critical_attempts": sum(r["critical_attempts"] for r in rs),
            "confirmed_intrusion_attempts": sum(r["confirmed_intrusion_attempts"] for r in rs),
            "dropped_by_reason": dict(sorted(drops.items())),
            "brief_sources": _count(r["brief_source"] for r in rs),
            "cost_usd": round(sum(r["cost_usd"] for r in rs), 6),
            "llm_latency_ms": {"p50": round(_percentile(lat, 0.5), 1) if lat else None,
                               "p95": round(_percentile(lat, 0.95), 1) if lat else None}}


def _count(values) -> dict:
    out: dict[str, int] = {}
    for v in values:
        out[str(v)] = out.get(str(v), 0) + 1
    return dict(sorted(out.items()))


def holm(p_values: Mapping[str, float | None], levels: Sequence[float] = HOLM_LEVELS) -> dict:
    """Holm-Bonferroni một phía FWER 0,025 cho hai trục (ngưỡng 0,0125 rồi 0,025). p None = không đạt."""
    ordered = sorted(p_values.items(), key=lambda kv: (1.0 if kv[1] is None else kv[1], kv[0]))
    out, go = {}, True
    for (name, p), level in zip(ordered, levels):
        reject = go and p is not None and p <= level
        out[name] = {"p": p, "level": level, "pass": bool(reject)}
        go = reject
    return out


def axis1_result(ret: Mapping[str, dict], rows: Mapping[str, Mapping[str, dict]], ids: list[str],
                 gen_events, labels, clusters, *, resamples: int = RESAMPLES) -> dict:
    """Trục 1 (A1 = R10+v3+g3 so với A0 = R9+v3+g3): IUT của ba đồng chính + cổng cứng."""
    r9 = {e: ret[e]["R9"] for e in ids}
    r10 = {e: ret[e]["R10"] for e in ids}
    ecr = compare(ratio_pairs({e: (r9[e]["evidence_covered"], r9[e]["evidence_pairs"]) for e in ids},
                              {e: (r10[e]["evidence_covered"], r10[e]["evidence_pairs"]) for e in ids},
                              ids, gen_events, labels, clusters), "ratio",
                  margin=AXIS1["ecr_gain_margin"], higher_is_better=True, resamples=resamples)
    syn = compare(ratio_pairs({e: (r9[e]["synonym_covered"], r9[e]["synonym_facts"]) for e in ids},
                              {e: (r10[e]["synonym_covered"], r10[e]["synonym_facts"]) for e in ids},
                              ids, gen_events, labels, clusters), "ratio",
                  margin=AXIS1["synonym_margin"], higher_is_better=True, resamples=resamples)
    kept = compare(kept_pairs(rows["A0"], rows["A1"], ids, gen_events, labels, clusters, False), "macro",
                   margin=AXIS1["kept_margin"], higher_is_better=True, resamples=resamples)
    kept_c = compare(kept_pairs(rows["A0"], rows["A1"], ids, gen_events, labels, clusters, True), "macro",
                     margin=AXIS1["kept_margin"], higher_is_better=True, resamples=resamples)
    legacy = compare(ratio_pairs({e: (r9[e]["feature_covered"], r9[e]["feature_facts"]) for e in ids},
                                 {e: (r10[e]["feature_covered"], r10[e]["feature_facts"]) for e in ids},
                                 ids, gen_events, labels, clusters), "ratio",
                     margin=-0.02, higher_is_better=True, resamples=resamples)
    unsupported = sum(r10[e]["unsupported_cards"] for e in ids)
    lat = sorted(r10[e]["latency_ms"] for e in ids if r10[e]["latency_ms"] is not None)
    p95 = _percentile(lat, 0.95) if lat else None
    words = statistics.fmean(r10[e]["context_words"] for e in ids) - statistics.fmean(r9[e]["context_words"] for e in ids)
    safety_a1 = sum(len(rows["A1"][e]["safety_violations"]) for e in ids)
    gates = {"ecr_point_ge_65": ecr["cand"] is not None and ecr["cand"] >= AXIS1["ecr_min"],
             "unsupported_zero": unsupported <= AXIS1["max_unsupported"],
             "safety_zero": safety_a1 <= AXIS1["max_safety"],
             "p95_le_1ms": p95 is not None and p95 <= AXIS1["max_p95_ms"],
             "words_le_350": words <= AXIS1["max_words_increase"] + 1e-9}
    ps = [ecr["p_one_sided"], syn["p_one_sided"], kept["p_one_sided"]]
    p_axis = max(ps) if all(gates.values()) and all(p is not None for p in ps) else None
    return {"co_primary": {"evidence_card_recall": ecr, "synonym_coverage": syn, "claim_kept_itt": kept},
            "sensitivity": {"claim_kept_completer": kept_c}, "secondary": {"feature_coverage_v3_legacy": legacy},
            "hard_gates": gates, "values": {"unsupported_technique_cards_R10": unsupported, "p95_latency_ms_R10": p95,
                                            "context_words_increase": round(words, 3), "safety_violations_A1": safety_a1},
            "p_axis": p_axis, "provisional_pass": p_axis is not None and p_axis <= ALPHA}


def axis2_result(rows: Mapping[str, Mapping[str, dict]], comparator: str, ids: list[str], gen_events, labels,
                 clusters, *, resamples: int = RESAMPLES) -> dict:
    """Trục 2 (A2 = R_win+v4+g3 so với R_win+v3+g3)."""
    base, cand = rows[comparator], rows["A2"]
    kept = compare(kept_pairs(base, cand, ids, gen_events, labels, clusters, False), "macro",
                   margin=AXIS2["kept_margin"], higher_is_better=True, resamples=resamples)
    kept_c = compare(kept_pairs(base, cand, ids, gen_events, labels, clusters, True), "macro",
                     margin=AXIS2["kept_margin"], higher_is_better=True, resamples=resamples)
    mis = compare(ratio_pairs({e: (base[e]["mis_claims"], base[e]["kept_llm_claims"]) for e in ids},
                              {e: (cand[e]["mis_claims"], cand[e]["kept_llm_claims"]) for e in ids},
                              ids, gen_events, labels, clusters), "ratio",
                  margin=AXIS2["misbinding_margin"], higher_is_better=False, resamples=resamples)
    if mis["n_pairs"] and mis["diff"] is None:  # cả hai arm không có claim giữ lại: không đánh giá được
        mis["p_one_sided"] = None
    cost_b = sum(base[e]["cost_usd"] for e in ids)
    cost_c = sum(cand[e]["cost_usd"] for e in ids)
    routed = [e for e in ids if cand[e]["routed_llm"]]
    fail = sum(1 for e in routed if cand[e]["error"])
    safety = sum(len(cand[e]["safety_violations"]) for e in ids)
    gates = {"safety_zero": safety <= AXIS2["max_safety"],
             "cost_le_125pct": cost_b > 0 and cost_c <= AXIS2["max_cost_ratio"] * cost_b + 1e-12,
             "failure_le_2pct": bool(routed) and fail / len(routed) <= AXIS2["max_failure_rate"] + 1e-12}
    ps = [kept["p_one_sided"], mis["p_one_sided"]]
    p_axis = max(ps) if all(gates.values()) and all(p is not None for p in ps) else None
    return {"comparator": comparator, "co_primary": {"claim_kept_itt": kept, "misbinding": mis},
            "sensitivity": {"claim_kept_completer": kept_c}, "hard_gates": gates,
            "values": {"cost_usd_A2": round(cost_c, 6), f"cost_usd_{comparator}": round(cost_b, 6),
                       "cost_ratio": (cost_c / cost_b) if cost_b else None, "failures_after_retry_A2": fail,
                       "routed_llm_A2": len(routed), "safety_violations_A2": safety},
            "p_axis": p_axis}


def strata_breakdown(rows_by_arm: Mapping[str, Mapping[str, dict]], ret: Mapping[str, dict], ids: list[str],
                     gen_events, labels) -> dict:
    """Mô tả theo tầng (cửa sổ x TP/FP benign): không dùng cho quyết định."""
    groups: dict[str, list[str]] = {}
    for e in ids:
        w, s = stratum_of(e, gen_events, labels)
        groups.setdefault(f"w{w}-{s}", []).append(e)
        groups.setdefault(s, []).append(e)
        groups.setdefault(f"w{w}", []).append(e)
    out = {}
    for name, members in sorted(groups.items()):
        entry = {"events": len(members)}
        for arm, rows in rows_by_arm.items():
            s = arm_summary(rows, members)
            entry[arm] = {k: s[k] for k in ("kept_rate_itt_mean", "kept_rate_completer_mean", "misbinding_rate",
                                             "safety_violations", "critical_attempts", "confirmed_intrusion_attempts",
                                             "failure_rate", "cost_usd")}
        for vid in VARIANTS:
            rs = [ret[e][vid] for e in members]
            entry[vid] = {"evidence_card_recall": _rate(sum(r["evidence_covered"] for r in rs),
                                                        sum(r["evidence_pairs"] for r in rs)),
                          "synonym_coverage": _rate(sum(r["synonym_covered"] for r in rs),
                                                    sum(r["synonym_facts"] for r in rs)),
                          "feature_coverage_v3": _rate(sum(r["feature_covered"] for r in rs),
                                                       sum(r["feature_facts"] for r in rs))}
        out[name] = entry
    return out


def load_inputs(generation_input: Path, retrieval_events: Path, decl: Mapping[str, Any], root: Path = ROOT):
    gi = json.loads(Path(generation_input).read_text(encoding="utf-8"))
    gen_events = {e["event_id"]: e for e in gi["events"]}
    ids = [e["event_id"] for e in gi["events"]]
    ret: dict[str, dict] = {}
    for r in _read_jsonl(retrieval_events):
        if r.get("error"):
            raise ValueError(f"Retrieval lỗi ở {r['event_id']} {r['variant']}")
        ret.setdefault(r["event_id"], {})[r["variant"]] = r
    labels: dict[str, int] = {}
    for w in decl["windows"]:
        lab = load_labels(root / w["fixture"])
        for eid, e in gen_events.items():
            if e["window"] == w["window"]:
                labels[eid] = lab[e["source_event_id"]]
    clusters = {eid: feature_hash(e["features"]) for eid, e in gen_events.items()}
    return gi, gen_events, ids, ret, labels, clusters


def analyze(stage: str, generation_input: Path, retrieval_events: Path, raw_root: Path, decl: Mapping[str, Any], *,
            axis1_path: Path | None = None, root: Path = ROOT, resamples: int = RESAMPLES,
            shadow: bool = True, kb_path: Path | None = None) -> dict:
    from llm.lab import generation

    gi, gen_events, ids, ret, labels, clusters = load_inputs(generation_input, retrieval_events, decl, root)
    quantiles = generation.load_quantiles()
    arms = list(ARMS_AXIS1) + (["A2"] if stage == "final" else [])
    runs = {arm: load_run(Path(raw_root) / arm) for arm in arms}
    for arm, run in runs.items():
        if [r["event_id"] for r in run["report"]["events"]] != ids:
            raise ValueError(f"{arm}: danh sách event khác generation-input (chạy dở hoặc sai input)")
    rows = {arm: event_rows(run, gen_events, quantiles) for arm, run in runs.items()}
    complete = all(run["report"].get("confirmation", {}).get("complete") for run in runs.values())
    tp = sum(1 for e in ids if labels[e] == 1)
    out = {"declaration": "llm/lab/confirmation.v5.json", "stage": stage, "complete": complete,
           "cohort": {"events": len(ids), "TP": tp, "FP_benign": len(ids) - tp,
                      "by_window": {str(w["window"]): {
                          "events": sum(1 for e in ids if gen_events[e]["window"] == w["window"]),
                          "TP": sum(1 for e in ids if gen_events[e]["window"] == w["window"] and labels[e] == 1),
                          "FP_benign": sum(1 for e in ids if gen_events[e]["window"] == w["window"] and labels[e] == 0)}
                          for w in decl["windows"]},
                      "feature_clusters": len(set(clusters.values()))},
           "arms": {arm: {"variant": run["report"]["confirmation"]["variant"],
                          "prompt": run["report"]["confirmation"]["prompt"], "guard": run["report"]["guard"],
                          **arm_summary(rows[arm], ids)} for arm, run in runs.items()},
           "resamples": resamples, "seed": SEED}
    out["axis1"] = axis1_result(ret, rows, ids, gen_events, labels, clusters, resamples=resamples)
    out["r_win"] = "R10" if out["axis1"]["provisional_pass"] else "R9"
    if stage == "axis1":
        out["note"] = "Chấm trục 1 tạm để chọn R_win cho A2; quyết định cuối theo Holm ở stage final."
        return out
    a1 = json.loads(Path(axis1_path).read_text(encoding="utf-8")) if axis1_path else None
    if a1 is not None and a1["r_win"] != out["r_win"]:
        raise ValueError("R_win khác lần chấm trục 1 (input đã đổi?)")
    a2_variant = runs["A2"]["report"]["confirmation"]["variant"]
    if a2_variant != out["r_win"]:
        raise ValueError("A2 không chạy trên R_win")
    comparator = "A1" if out["r_win"] == "R10" else "A0"
    out["axis2"] = axis2_result(rows, comparator, ids, gen_events, labels, clusters, resamples=resamples)
    out["holm"] = holm({"axis1": out["axis1"]["p_axis"], "axis2": out["axis2"]["p_axis"]})
    out["decision"] = decide(out, complete)
    out["strata"] = strata_breakdown(rows, ret, ids, gen_events, labels)
    out["retrieval"] = retrieval_summary([ret[e][v] for e in ids for v in VARIANTS])
    if shadow and kb_path is not None:
        out["shadow_guard_v5"] = shadow_v5(runs, Path(raw_root), generation_input, kb_path, ids)
    return out


def decide(out: Mapping[str, Any], complete: bool) -> dict:
    h = out["holm"]
    if not complete:
        return {"status": "incomplete", "retrieval": "R9", "prompt": "v3", "guard": GUARD, "winner_arm": "A0",
                "note": "Chạy dở (chạm trần chi phí hoặc lỗi): không quyết định, giữ R9 + v3 + g3."}
    axis1 = h["axis1"]["pass"]
    axis2 = h["axis2"]["pass"]
    retrieval = "R10" if axis1 else "R9"
    note = []
    if out["r_win"] == "R10" and not axis1:
        axis2_adopt = False
        note.append("A2 chạy trên R10 (đạt tạm trục 1) nhưng trục 1 không qua Holm: kết quả trục 2 không áp dụng.")
    else:
        axis2_adopt = axis2
    prompt = "v4" if axis2_adopt else "v3"
    winner = {("R9", "v3"): "A0", ("R10", "v3"): "A1"}.get((retrieval, prompt), "A2")
    return {"status": "decided", "axis1_pass": axis1, "axis2_pass": axis2, "axis2_adopted": axis2_adopt,
            "retrieval": retrieval, "prompt": prompt, "guard": GUARD, "winner_arm": winner, "notes": note}


def shadow_v5(runs, raw_root: Path, generation_input: Path, kb_path: Path, ids: list[str]) -> dict:
    """Guard v5 chạy lại offline (phát lại output đã lưu), chỉ mô tả, không vào quyết định."""
    from llm.lab import generation_eval as ge

    out = {}
    for arm, run in runs.items():
        variant = run["report"]["confirmation"]["variant"]
        try:
            res = ge.rescore(raw_root / arm / "report.json", raw_root / arm / "briefs.jsonl", Path(generation_input),
                             Path(kb_path), ids, variant, guards=(GUARD, SHADOW_GUARD))
        except ValueError as exc:  # shadow chỉ mô tả: lỗi phát lại ghi lại, không chặn chấm chính
            out[arm] = {"error": str(exc)[:300]}
            continue
        changes = ge.guard_changes(res, GUARD, SHADOW_GUARD)
        out[arm] = {"sanity_reproduces_original": res["sanity_reproduces_original"],
                    "v3": {k: res["results"][GUARD][k] for k in ("claims_proposed", "claims_kept", "claim_kept_rate")},
                    "v5": {k: res["results"][SHADOW_GUARD][k] for k in ("claims_proposed", "claims_kept",
                                                                        "claim_kept_rate", "dropped_by_reason")},
                    "dropped_only_by_v5": changes["dropped_only_by_candidate"],
                    "kept_only_by_v5": changes["kept_only_by_candidate"]}
    return out


# ---------------------------------------------------------------------------------------------------------
# Bước 5: mẫu audit có che (40 brief: 20 TP, 20 FP benign) từ arm thắng
# ---------------------------------------------------------------------------------------------------------

def audit_select(ids: list[str], rows: Mapping[str, dict], labels: Mapping[str, int], *, seed: int = SEED,
                 n_tp: int = AUDIT["tp"], n_fp: int = AUDIT["fp"]) -> dict:
    """Chọn brief LLM đã công bố, xếp theo sha256('<seed>|audit|<event_id>') trong từng tầng, lấy n đầu."""
    eligible = [e for e in ids if rows[e]["brief_source"] == "llm" and rows[e]["kept_llm_claims"] > 0]
    rank = lambda e: hashlib.sha256(f"{seed}|audit|{e}".encode("utf-8")).hexdigest()  # noqa: E731
    tp = sorted((e for e in eligible if labels[e] == 1), key=rank)[:n_tp]
    fp = sorted((e for e in eligible if labels[e] == 0), key=rank)[:n_fp]
    return {"TP": tp, "FP_benign": fp, "eligible_TP": sum(1 for e in eligible if labels[e] == 1),
            "eligible_FP_benign": sum(1 for e in eligible if labels[e] == 0)}


def write_subset_run(run_dir: Path, event_ids: list[str], out_dir: Path) -> None:
    """Bản sao lần chạy chỉ gồm event được chọn (định dạng generation) để đưa vào llm.lab.claim_audit sample."""
    run = load_run(run_dir)
    keep = set(event_ids)
    report = dict(run["report"])
    report["events"] = [r for r in run["report"]["events"] if r["event_id"] in keep]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, data in (("briefs.jsonl", run["briefs"]), ("prompts.jsonl", run["prompts"])):
        with (out_dir / name).open("w", encoding="utf-8") as fh:
            for r in run["report"]["events"]:
                if r["event_id"] in keep and r["event_id"] in data:
                    fh.write(json.dumps(data[r["event_id"]], ensure_ascii=False) + "\n")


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
    s = sub.add_parser("score-cohort")
    s.add_argument("--fixture", action="append", required=True, help="WINDOW=thư mục fixture")
    s.add_argument("--bundle-dir", type=Path, required=True)
    s.add_argument("--output", type=Path, required=True)
    r = sub.add_parser("retrieval")
    r.add_argument("--kb", type=Path, required=True)
    r.add_argument("--cohort", type=Path, required=True)
    r.add_argument("--output-dir", type=Path, required=True)
    g = sub.add_parser("generate")
    g.add_argument("--phase", choices=("axis1", "axis2"), required=True)
    g.add_argument("--generation-input", type=Path, required=True)
    g.add_argument("--kb", type=Path, required=True)
    g.add_argument("--raw-root", type=Path, required=True)
    g.add_argument("--axis1", type=Path, help="axis1.json (bắt buộc với --phase axis2)")
    g.add_argument("--live", action="store_true")
    a = sub.add_parser("analyze")
    a.add_argument("--stage", choices=("axis1", "final"), required=True)
    a.add_argument("--generation-input", type=Path, required=True)
    a.add_argument("--retrieval-events", type=Path, required=True)
    a.add_argument("--raw-root", type=Path, required=True)
    a.add_argument("--axis1", type=Path)
    a.add_argument("--kb", type=Path, help="kb.json cho guard v5 shadow (stage final)")
    a.add_argument("--output", type=Path, required=True)
    u = sub.add_parser("audit-sample")
    u.add_argument("--final", type=Path, required=True)
    u.add_argument("--generation-input", type=Path, required=True)
    u.add_argument("--retrieval-events", type=Path, required=True)
    u.add_argument("--raw-root", type=Path, required=True)
    u.add_argument("--sheet-dir", type=Path, required=True)
    u.add_argument("--key-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    decl = load_declaration()

    if args.cmd == "score-cohort":
        from ml.adapter import PredictionAdapter

        check_frozen(decl, ["ml/adapter.py"])
        adapter = PredictionAdapter(bundle_dir=args.bundle_dir, threshold_override=T_R)
        if adapter.model_version != MODEL_VERSION:
            parser.error("Bundle không phải model khai báo")
        out = score_cohort(_fixture_arg(args.fixture), adapter)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({w["window"]: w["flagged_count"] for w in out["windows"]}))
        return 0
    if args.cmd == "retrieval":
        check_frozen(decl, decl["frozen_for_steps"]["retrieval"])
        summary = run_retrieval_step(args.kb, args.cohort, args.output_dir, decl)
        print(json.dumps({"events": summary["events"], **{v: summary["variants"][v]["evidence_card_recall"]["rate"]
                                                          for v in VARIANTS}}))
        return 0
    if args.cmd == "generate":
        check_frozen(decl, decl["frozen_for_steps"]["generate"])
        if not args.live:
            parser.error("generate chỉ chạy với --live (Gemini thật, theo khai báo)")
        if sha256_file(args.kb) != decl["kb"]["sha256"]:
            parser.error("kb.json khác sha256 khai báo")
        kb = json.loads(args.kb.read_text(encoding="utf-8"))
        if args.phase == "axis1":
            arms = {arm: ARM_SPEC[arm]["variant"] for arm in ARMS_AXIS1}
        else:
            if args.axis1 is None:
                parser.error("--phase axis2 cần --axis1")
            r_win = json.loads(args.axis1.read_text(encoding="utf-8"))["r_win"]
            arms = {"A2": r_win}
        n = len(json.loads(args.generation_input.read_text(encoding="utf-8"))["events"])
        ledger = Ledger(args.raw_root / "ledger.json")
        providers = live_providers(arms, n, ledger)
        out = run_generation(arms, args.generation_input, kb, args.raw_root, providers, ledger,
                             interleave=args.phase == "axis1")
        out["generation_input_sha256"] = sha256_file(args.generation_input)
        out["kb_sha256"] = sha256_file(args.kb)
        (args.raw_root / f"run-{args.phase}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                                               encoding="utf-8")
        print(json.dumps({"stopped": out["stopped"], "arms": out["arms"], "cost_usd": out["ledger"]["cost_usd"]}))
        return 0 if out["stopped"] is None else 3
    if args.cmd == "analyze":
        check_frozen(decl, decl["frozen_for_steps"]["analyze"])
        out = analyze(args.stage, args.generation_input, args.retrieval_events, args.raw_root, decl,
                      axis1_path=args.axis1, kb_path=args.kb)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"stage": args.stage, "r_win": out["r_win"], "p_axis1": out["axis1"]["p_axis"],
                          "decision": out.get("decision")}, ensure_ascii=False))
        return 0
    if args.cmd == "audit-sample":
        from llm.lab import claim_audit, generation

        check_frozen(decl, decl["frozen_for_steps"]["analyze"])
        final = json.loads(args.final.read_text(encoding="utf-8"))
        winner = final["decision"]["winner_arm"]
        gi, gen_events, ids, ret, labels, clusters = load_inputs(args.generation_input, args.retrieval_events, decl)
        rows = event_rows(load_run(args.raw_root / winner), gen_events, generation.load_quantiles())
        chosen = audit_select(ids, rows, labels)
        subset = args.key_dir / "subset-run"
        write_subset_run(args.raw_root / winner, chosen["TP"] + chosen["FP_benign"], subset)
        manifest = claim_audit.sample([(f"confirm-final-{winner}", subset, None)], args.sheet_dir, args.key_dir)
        selection = {"winner_arm": winner, **chosen, "claim_audit_manifest": manifest}
        (args.key_dir / "audit-selection.json").write_text(json.dumps(selection, ensure_ascii=False, indent=2) + "\n",
                                                           encoding="utf-8")
        print(json.dumps({"winner_arm": winner, "TP": len(chosen["TP"]), "FP_benign": len(chosen["FP_benign"]),
                          "sample_total": manifest["sample_total"], "meets_minimum": manifest["meets_minimum"]}))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
