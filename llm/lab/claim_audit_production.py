"""Audit claim có che cho brief của cấu hình runtime production, theo ``llm/lab/claim-audit.v2.json``.

Ba bước, không gọi LLM trực tiếp, không dùng LLM judge, không đọc nhãn dataset:

    python -m llm.lab.claim_audit_production select --fixture DIR --fixture DIR --bundle-dir BUNDLE \\
        --threshold 0.617296224162088 --output selection.json
    python -m llm.lab.claim_audit_production drive --base-url http://127.0.0.1:PORT --selection selection.json \\
        --fixture DIR --fixture DIR --canary-fixture DIR --canary-event EVT --telemetry TELEMETRY.jsonl \\
        --price-in USD_PER_TOKEN --price-out USD_PER_TOKEN --output-dir RUN
    python -m llm.lab.claim_audit_production sheet --run-dir RUN --fixture DIR --fixture DIR \\
        --corpus llm/corpus/development.md --output-dir REPORT

``select`` chấm toàn bộ event của từng fixture bằng bundle production, lấy pool event được gắn cờ và rút mẫu theo
sha256 (khai báo trước). ``drive`` gửi canary rồi từng event mẫu vào backend đang chạy (server do người điều phối
khởi động, key chỉ nằm trong môi trường của process server), chờ brief kết thúc và ghi BriefResult cùng telemetry.
``sheet`` tách câu do model viết thành đơn vị chấm và ghi phiếu có che (cột như v1) cùng ``key.json`` định dạng v1
để dùng ``python -m llm.lab.claim_audit score``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Mapping, Sequence

from llm.brief_units import spans
from llm.lab.claim_audit import MAX_CITATIONS, _write_csv, sheet_columns, sheet_row

DECLARATION = Path(__file__).with_name("claim-audit.v2.json")
SEED = 20261210
SECTION_LABELS = {"summary": "tóm tắt", "uncertainty": "giới hạn"}
CORE_PREFIX = re.compile(
    r"^\s*(?:Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên [^.]+\."
    r"|Mô hình chưa gắn cờ luồng này; cần đối chiếu thêm ngữ cảnh để đánh giá\."
    r"|Luồng này chưa có kết quả phân loại đầy đủ để kết luận\.)\s*")
DISCLAIMERS = ("Corpus development chưa được duyệt, không phải playbook chung. ",
               "Corpus nguồn đã pin phiên bản; chưa thay playbook chung hoặc review ngữ nghĩa. ")
CITATION = re.compile(r"\[([^\[\]\n]+)\]")
HIDDEN_FEATURES = {"label", "attack_cat"}
TERMINAL = ("ready", "failed")
OK_PROVIDER_STATUS = "200_STOP"


def _sha(*parts: Any) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def _file_sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    with Path(path).open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def load_fixture(fixture: Path) -> tuple[str, dict[str, dict]]:
    """run_id và event_id -> Event (runtime, không nhãn) của một fixture."""
    events = _read_jsonl(Path(fixture) / "runtime" / "replay.jsonl")
    run_ids = {e["run_id"] for e in events}
    if len(run_ids) != 1:
        raise ValueError(f"{fixture}: cần đúng một run_id, có {sorted(run_ids)}")
    by_id = {e["event_id"]: e for e in events}
    if len(by_id) != len(events):
        raise ValueError(f"{fixture}: event_id trùng")
    return run_ids.pop(), by_id


# ---------------------------------------------------------------------------------------------------------
# select: pool event được gắn cờ và mẫu theo sha256
# ---------------------------------------------------------------------------------------------------------

def sample_order(run_id: str, event_ids: Sequence[str], seed: int = SEED) -> list[str]:
    return sorted(event_ids, key=lambda e: _sha(seed, "event", run_id, e))


def select(fixtures: Sequence[Path], predict, per_window: int, seed: int = SEED) -> dict:
    """``predict(event) -> dict`` theo Prediction v1 (status, binary_prediction)."""
    windows, sample = [], []
    for fixture in fixtures:
        run_id, events = load_fixture(fixture)
        flagged, errors = [], 0
        for event_id, event in events.items():
            pred = predict(event)
            if pred.get("status") != "success":
                errors += 1
            elif pred.get("binary_prediction") == 1:
                flagged.append(event_id)
        chosen = sample_order(run_id, flagged, seed)[:per_window]
        windows.append({"fixture": Path(fixture).name, "run_id": run_id,
                        "replay_sha256": _file_sha(Path(fixture) / "runtime" / "replay.jsonl"),
                        "events": len(events), "scoring_errors": errors, "flagged_count": len(flagged),
                        "flagged": sorted(flagged), "sampled": chosen})
        sample += [{"order": len(sample) + i + 1, "run_id": run_id, "event_id": e} for i, e in enumerate(chosen)]
    return {"declaration": DECLARATION.name, "seed": seed, "per_window": per_window,
            "rule": "sha256('<seed>|event|<run_id>|<event_id>') tăng dần trong pool flagged của từng fixture",
            "windows": windows, "sample": sample}


# ---------------------------------------------------------------------------------------------------------
# drive: gửi canary và mẫu vào backend đang chạy
# ---------------------------------------------------------------------------------------------------------

class Api:
    def __init__(self, base_url: str, timeout: float = 60.0):
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def __call__(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read() or b"null")
            except ValueError:
                return exc.code, None


def read_telemetry(path: Path) -> list[dict]:
    return _read_jsonl(path) if Path(path).exists() else []


def cost_usd(records: Sequence[Mapping[str, Any]], price_in: float, price_out: float) -> float:
    return round(sum(int(r.get("prompt_tokens") or 0) * price_in + int(r.get("completion_tokens") or 0) * price_out
                     for r in records), 8)


def wait_brief(api: Api, alert_id: str, wait_s: float, poll_s: float = 2.0, sleep=time.sleep,
               clock=time.monotonic) -> tuple[str | None, Any]:
    end = clock() + wait_s
    status = None
    while True:
        code, alert = api("GET", f"/api/v1/alerts/{alert_id}")
        status = alert.get("brief_status") if code == 200 and isinstance(alert, dict) else status
        if status in TERMINAL:
            _, brief = api("GET", f"/api/v1/alerts/{alert_id}/brief")
            return status, brief
        if clock() >= end:
            return status, None
        sleep(poll_s)


def send_event(api: Api, event: Mapping[str, Any], wait_s: float, **kw) -> dict:
    code, body = api("POST", "/api/v1/events", dict(event))
    out = {"run_id": event["run_id"], "event_id": event["event_id"], "http_status": code,
           "alert_id": body.get("alert_id") if isinstance(body, dict) else None,
           "ingest": {k: body.get(k) for k in ("status", "outcome", "priority", "brief_status")}
           if isinstance(body, dict) else None}
    if not out["alert_id"]:
        out.update(state="no_alert", brief_status=None, brief=None)
        return out
    status, brief = wait_brief(api, out["alert_id"], wait_s, **kw)
    out.update(state="terminal" if status in TERMINAL else "timeout", brief_status=status, brief=brief)
    code, trace = api("GET", f"/api/v1/runs/{event['run_id']}/events/{event['event_id']}")
    out["trace"] = trace if code == 200 else None
    return out


def _telemetry_for(records: Sequence[Mapping[str, Any]], alert_id: str | None) -> list[dict]:
    return [dict(r) for r in records if alert_id and r.get("alert_id") == alert_id]


def drive(api: Api, selection: Mapping[str, Any], fixtures: Mapping[str, Mapping[str, dict]],
          canary_event: Mapping[str, Any], telemetry_path: Path, *, price_in: float, price_out: float,
          cost_stop: float = 0.20, wait_s: float = 120.0, ok_status: str = OK_PROVIDER_STATUS, **kw) -> dict:
    status_code, status = api("GET", "/api/v1/status")
    keep = ("brief_worker", "provider", "provider_chain", "model_version", "policy_mode", "prompt_version",
            "corpus_version", "index_version")
    server = {k: status.get(k) for k in keep if isinstance(status, dict) and k in status}
    canary = send_event(api, canary_event, wait_s, **kw)
    canary["telemetry"] = _telemetry_for(read_telemetry(telemetry_path), canary["alert_id"])
    provider_ok = any(t.get("provider_status") == ok_status for t in canary["telemetry"])
    results, stop_reason = [], None
    if not provider_ok:
        stop_reason = "canary_provider_not_ok"
    for item in selection["sample"]:
        row = {"order": item["order"], "run_id": item["run_id"], "event_id": item["event_id"]}
        spent = cost_usd(read_telemetry(telemetry_path), price_in, price_out)
        if stop_reason is None and spent >= cost_stop:
            stop_reason = "cost_breaker"
        if stop_reason is not None:
            results.append({**row, "state": "not_run", "brief_status": None, "brief": None, "telemetry": []})
            continue
        sent = send_event(api, fixtures[item["run_id"]][item["event_id"]], wait_s, **kw)
        sent["telemetry"] = _telemetry_for(read_telemetry(telemetry_path), sent["alert_id"])
        results.append({**row, **sent})
    records = read_telemetry(telemetry_path)
    return {"server_status_http": status_code, "server": server, "canary": canary,
            "canary_provider_ok": provider_ok, "stop_reason": stop_reason, "results": results,
            "telemetry_records": len(records),
            "cost": {"price_in_usd_per_token": price_in, "price_out_usd_per_token": price_out,
                     "prompt_tokens": sum(int(r.get("prompt_tokens") or 0) for r in records),
                     "completion_tokens": sum(int(r.get("completion_tokens") or 0) for r in records),
                     "calls_with_attempt": sum(1 for r in records if int(r.get("attempts") or 0) > 0),
                     "estimated_usd": cost_usd(records, price_in, price_out)}}


# ---------------------------------------------------------------------------------------------------------
# sheet: đơn vị chấm, phiếu có che, khóa định dạng v1
# ---------------------------------------------------------------------------------------------------------

def model_text(section: str, text: str) -> str:
    """Bỏ phần do code gắn: câu kết luận core ở đầu summary, disclaimer retriever ở đầu uncertainty."""
    if section == "summary":
        return CORE_PREFIX.sub("", text, count=1)
    for prefix in DISCLAIMERS:
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def extract_units(brief: Mapping[str, Any]) -> tuple[list[dict], int, int]:
    """(đơn vị, số bản trùng đã bỏ, số checklist không chấm) từ một BriefResult success."""
    units, seen, dup = [], set(), 0
    for section in ("summary", "uncertainty"):
        text = model_text(section, brief.get(section) or "")
        for index, (start, end) in enumerate(spans(text)):
            sentence = text[start:end].strip()
            key = _norm(sentence)
            if not key:
                continue
            if key in seen:
                dup += 1
                continue
            seen.add(key)
            refs = list(dict.fromkeys(CITATION.findall(sentence)))
            if len(refs) > MAX_CITATIONS:
                raise ValueError(f"Câu có {len(refs)} citation, vượt {MAX_CITATIONS}: {sentence[:80]}")
            units.append({"section": section, "index": index, "text": sentence, "refs": refs})
    return units, dup, len(brief.get("checklist") or [])


def corpus_cards(corpus: Path) -> dict[str, str]:
    from llm.retrieval import Retriever
    return {p.source_id: p.text for p in Retriever(corpus).passages}


def build_sheet(run: Mapping[str, Any], events: Mapping[str, Mapping[str, dict]], cards: Mapping[str, str],
                protocol: Mapping[str, Any], seed: int = SEED) -> tuple[list[dict], dict]:
    size = protocol["sample_size"]
    pool, counts = [], {"briefs": 0, "success": 0, "failure_or_other": 0, "duplicates_removed": 0,
                        "checklist_items_not_rated": 0, "units_by_section": {s: 0 for s in SECTION_LABELS}}
    for r in run["results"]:
        counts["briefs"] += 1
        brief = r.get("brief")
        if r.get("brief_status") != "ready" or not isinstance(brief, dict) or brief.get("status") != "success":
            counts["failure_or_other"] += 1
            continue
        counts["success"] += 1
        units, dup, n_check = extract_units(brief)
        counts["duplicates_removed"] += dup
        counts["checklist_items_not_rated"] += n_check
        features = {k: v for k, v in events[r["run_id"]][r["event_id"]]["features"].items()
                    if k not in HIDDEN_FEATURES}
        info = {"ml_state": "flagged", "profile_observations": [], "features": features}
        for u in units:
            counts["units_by_section"][u["section"]] += 1
            item_id = "K" + _sha(seed, "item", r["run_id"], r["event_id"], u["section"], u["index"], u["text"])[:8]
            pool.append({"item_id": item_id, "run": r["run_id"], "event_id": r["event_id"],
                         "event_code": "E" + _sha(seed, "event", r["run_id"], r["event_id"])[:6],
                         "section": u["section"], "index": u["index"], "text": u["text"],
                         "citations": [{"ref": ref, "title": ref, "quote": "",
                                        "card_text": cards.get(ref, "(không có thẻ này trong ngữ cảnh)")}
                                       for ref in u["refs"]],
                         "event_info": info})
    if len({p["item_id"] for p in pool}) != len(pool):
        raise ValueError("item_id trùng")
    target = int(size.get("target_total", 300))
    items = pool if len(pool) <= target else sorted(
        pool, key=lambda p: _sha(seed, "kept", p["run"], p["event_id"], p["section"], p["index"]))[:target]
    items = sorted(items, key=lambda p: _sha(seed, "order", p["item_id"]))
    events_with_items = len({(p["run"], p["event_id"]) for p in items})
    meta = {"pool_sizes": {"kept": len(pool)}, "sample_sizes": {"kept": len(items)},
            "events_with_items": events_with_items,
            "meets_minimum": len(items) >= size["min_total"] and events_with_items >= size["min_events_with_items"],
            "minimum": {"min_total": size["min_total"], "min_events_with_items": size["min_events_with_items"]},
            "counts": counts}
    return items, meta


def write_sheet(items: Sequence[Mapping[str, Any]], meta: Mapping[str, Any], output_dir: Path,
                protocol: Mapping[str, Any], seed: int = SEED) -> dict:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    records = [{"item_id": i["item_id"], "event_code": i["event_code"], "loai_claim": SECTION_LABELS[i["section"]],
                "claim": i["text"], "citations": i["citations"], "event_info": i["event_info"]} for i in items]
    _write_csv(out / "sheet.csv", sheet_columns(), [sheet_row(r) for r in records])
    _write_jsonl(out / "sheet.jsonl", records)
    key = {"protocol": protocol["name"], "seed": seed, **meta,
           "items": [{"item_id": i["item_id"], "event_code": i["event_code"], "run": i["run"],
                      "event_id": i["event_id"], "section": i["section"], "index": i["index"],
                      "stratum": "kept", "reason": None, "card_ids": [c["ref"] for c in i["citations"]]}
                     for i in items]}
    (out / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = {"protocol": protocol["name"], "declaration": DECLARATION.name, "seed": seed, **meta,
                "sha256": {n: _file_sha(out / n) for n in ("sheet.csv", "sheet.jsonl", "key.json")}}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


# ---------------------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------------------

def _fixtures(paths: Sequence[Path]) -> dict[str, dict[str, dict]]:
    out = {}
    for p in paths:
        run_id, events = load_fixture(p)
        out[run_id] = events
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m llm.lab.claim_audit_production", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--fixture", type=Path, action="append", required=True)
    s.add_argument("--bundle-dir", required=True)
    s.add_argument("--threshold", type=float, required=True)
    s.add_argument("--per-window", type=int, default=20)
    s.add_argument("--output", type=Path, required=True)
    d = sub.add_parser("drive")
    d.add_argument("--base-url", required=True)
    d.add_argument("--selection", type=Path, required=True)
    d.add_argument("--fixture", type=Path, action="append", required=True)
    d.add_argument("--canary-fixture", type=Path, required=True)
    d.add_argument("--canary-event", required=True)
    d.add_argument("--telemetry", type=Path, required=True)
    d.add_argument("--price-in", type=float, required=True, help="USD mỗi token vào")
    d.add_argument("--price-out", type=float, required=True, help="USD mỗi token ra")
    d.add_argument("--cost-stop", type=float, default=0.20)
    d.add_argument("--wait-seconds", type=float, default=120.0)
    d.add_argument("--canary-ok-status", default=OK_PROVIDER_STATUS,
                   help="provider_status coi là provider trả lời (mặc định 200_STOP của OpenRouter; SUCCESS chỉ để thử với stub)")
    d.add_argument("--output-dir", type=Path, required=True)
    h = sub.add_parser("sheet")
    h.add_argument("--run-dir", type=Path, required=True)
    h.add_argument("--fixture", type=Path, action="append", required=True)
    h.add_argument("--corpus", type=Path, required=True)
    h.add_argument("--output-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    protocol = json.loads(DECLARATION.read_text(encoding="utf-8"))

    if args.cmd == "select":
        from ml.adapter import PredictionAdapter
        adapter = PredictionAdapter(bundle_dir=args.bundle_dir, threshold_override=args.threshold)
        result = select(args.fixture, adapter.predict, args.per_window)
        result["model_version"] = adapter.model_version
        result["threshold"] = args.threshold
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({w["run_id"]: [w["flagged_count"], len(w["sampled"])] for w in result["windows"]}))
        return 0
    if args.cmd == "drive":
        selection = json.loads(args.selection.read_text(encoding="utf-8"))
        _, canary_events = load_fixture(args.canary_fixture)
        run = drive(Api(args.base_url), selection, _fixtures(args.fixture), canary_events[args.canary_event],
                    args.telemetry, price_in=args.price_in, price_out=args.price_out, cost_stop=args.cost_stop,
                    wait_s=args.wait_seconds, ok_status=args.canary_ok_status)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=2) + "\n",
                                                  encoding="utf-8")
        states: dict[str, int] = {}
        for r in run["results"]:
            k = f"{r['state']}:{r.get('brief_status')}"
            states[k] = states.get(k, 0) + 1
        print(json.dumps({"canary_provider_ok": run["canary_provider_ok"], "stop_reason": run["stop_reason"],
                          "states": states, "cost": run["cost"]}, ensure_ascii=False))
        return 0
    run = json.loads((args.run_dir / "run.json").read_text(encoding="utf-8"))
    items, meta = build_sheet(run, _fixtures(args.fixture), corpus_cards(args.corpus), protocol)
    manifest = write_sheet(items, meta, args.output_dir, protocol)
    print(json.dumps({k: manifest[k] for k in ("pool_sizes", "sample_sizes", "events_with_items", "meets_minimum")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
