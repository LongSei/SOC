"""Smoke test cho container backend C (chỉ thư viện chuẩn, không gọi LLM).

Dùng trong .github/workflows/container.yml và có thể chạy tay sau `docker compose up`:

    SMOKE_INGEST_TOKEN=... SMOKE_READER_TOKEN=... python3 deployment/container_smoke.py seed
    SMOKE_READER_TOKEN=... python3 deployment/container_smoke.py persisted --event-id evt-0013

Token đọc từ biến môi trường, không in ra. Phase `seed`:
- /health 200, /ready 200 với mọi check true; / phục vụ dashboard đã build;
- POST /api/v1/events không token -> 401 (fail closed trong container);
- gửi lần lượt event từ fixture replay của A tới khi có alert (201), gửi lại event đó phải là
  duplicate; poll /api/v1/runs/{run_id}/events/{event_id} tới khi Prediction success, có alert,
  job brief `done` (worker stub + retrieval thật trong image);
- /api/v1/metrics có alert và event đã ghi;
- model đang chạy là model stage production trong ml/registry/models.v1.json: /api/v1/status
  (model_version, policy_mode), Prediction.model_version và /metrics `soc_model_info`
  (model_version, threshold, policy_version) khớp registry; registry ghi t_H tắt thì không có
  alert High/Critical.
Phase `persisted` (sau `docker restart`): trace của event đó vẫn còn (SQLite nằm trên volume).
Phase `model`: chỉ kiểm model production theo registry (/ready 200, /api/v1/status và /metrics), cần
token reader. `--stage shadow` kiểm đích rollback (cấu hình rollback, RUNBOOK mục 7): entry có
`rollback_target: true` trong registry (protocol model-promotion v2); registry không đánh dấu entry nào thì
giữ hành vi cũ, cần đúng 1 model stage shadow.
Phase `blocked`: cặp (bundle, ngưỡng) sai (ví dụ bundle cũ + ngưỡng DEC04) phải bị chặn: /ready 503
với `reasons.ml_adapter_loaded` = `--expect-reason`, event gửi vào thành Unscored (cần token ingest).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl"
REGISTRY = ROOT / "ml/registry/models.v1.json"


class SmokeError(RuntimeError):
    pass


def request(base, method, path, token=None, body=None, timeout=15):
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def as_json(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


def check(condition, message):
    if not condition:
        raise SmokeError(message)
    print(f"OK  {message}")


def token(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise SmokeError(f"Thiếu biến môi trường {name}")
    return value


def rollback_rows(models):
    """Đích rollback: entry ``rollback_target: true`` (protocol model-promotion v2), tối đa một, ở stage shadow.

    Không entry nào có trường ``rollback_target``: hành vi cũ, mọi model stage shadow (smoke cần đúng 1).
    """
    marked = [m for m in models if "rollback_target" in m]
    if not marked:
        return [m for m in models if m.get("stage") == "shadow"]
    if len(marked) > 1 or marked[0].get("rollback_target") is not True or marked[0].get("stage") != "shadow":
        raise SmokeError("rollback_target cần đúng 1 entry, giá trị true, stage shadow; registry có "
                         + ", ".join(f"{m.get('model_version')} ({m.get('stage')}, {m.get('rollback_target')!r})"
                                     for m in marked))
    return marked


def production_model(registry_path=REGISTRY, stage="production"):
    """Model ``stage`` trong registry B (#127); smoke không sửa registry.

    ``production``: model production duy nhất. ``shadow``: đích rollback (``rollback_rows``); registry có thể
    có thêm candidate shadow khác (vd V3, #209) mà không đổi đích rollback.
    """
    data = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    models = [m for m in data.get("models", []) if isinstance(m, dict)]
    rows = rollback_rows(models) if stage == "shadow" else [m for m in models if m.get("stage") == stage]
    if len(rows) != 1:
        raise SmokeError(f"registry cần đúng 1 model {stage}, có {len(rows)}")
    row = rows[0]
    return {"model_version": row["model_version"], "threshold": float(row["threshold"]),
            "policy_mode": row.get("policy_mode", "binary-review"), "high_tier": row.get("high_tier")}


def metric_samples(text, name):
    """[(labels, value)] của metric ``name`` trong text Prometheus do backend xuất."""
    out = []
    for line in text.splitlines():
        if not line.startswith(name + "{") and not line.startswith(name + " "):
            continue
        head, _, value = line.rpartition(" ")
        body = head[len(name) + 1:-1] if head.startswith(name + "{") else ""
        labels = {k: re.sub(r'\\(.)', r'\1', v) for k, v in re.findall(r'(\w+)="((?:[^"\\]|\\.)*)"', body)}
        out.append((labels, float(value)))
    return out


def model_info_matches(info, expected):
    """True khi labels ``soc_model_info`` khớp model production của registry."""
    try:
        threshold = float(info.get("threshold", ""))
    except ValueError:
        return False
    return (info.get("ml_adapter") == "bundle" and info.get("model_version") == expected["model_version"]
            and threshold == expected["threshold"]
            and info.get("policy_version", "").startswith(expected["policy_mode"]))


def check_production_model(base, reader, expected):
    code, text = request(base, "GET", "/ready")
    ready = as_json(text) or {}
    check(code == 200 and ready.get("ready") is True, f"/ready 200, checks={ready.get('checks')}")
    code, text = request(base, "GET", "/api/v1/status", reader)
    status = as_json(text) or {}
    check(code == 200 and status.get("ml_adapter") == "bundle"
          and status.get("model_version") == expected["model_version"],
          f"/api/v1/status model_version={status.get('model_version')} "
          f"(registry production: {expected['model_version']})")
    check(status.get("policy_mode") == expected["policy_mode"],
          f"/api/v1/status policy_mode={status.get('policy_mode')} (registry: {expected['policy_mode']})")
    code, text = request(base, "GET", "/metrics", reader)
    check(code == 200, f"GET /metrics bằng token reader -> {code}")
    infos = [labels for labels, value in metric_samples(text, "soc_model_info") if value == 1]
    check(len(infos) == 1 and model_info_matches(infos[0], expected),
          f"/metrics soc_model_info={infos} khớp registry (model_version={expected['model_version']}, "
          f"threshold={expected['threshold']!r}, policy {expected['policy_mode']})")
    if expected["high_tier"] == "disabled":
        high = sum(value for labels, value in metric_samples(text, "soc_alerts_total")
                   if labels.get("priority") in ("High", "Critical"))
        check(high == 0, f"t_H tắt theo registry: alert High/Critical = {high:.0f}")


def poll_trace(base, reader, run_id, event_id, deadline_s):
    end = time.monotonic() + deadline_s
    trace = None
    while time.monotonic() < end:
        code, text = request(base, "GET", f"/api/v1/runs/{run_id}/events/{event_id}", reader)
        trace = as_json(text) if code == 200 else None
        if trace and trace.get("job_status") in ("done", "failed"):
            return trace
        time.sleep(1)
    return trace


def seed(base, brief_deadline_s, expected):
    ingest, reader = token("SMOKE_INGEST_TOKEN"), token("SMOKE_READER_TOKEN")

    code, text = request(base, "GET", "/health")
    check(code == 200 and (as_json(text) or {}).get("status") == "healthy", "/health 200 healthy")
    code, text = request(base, "GET", "/ready")
    ready = as_json(text) or {}
    check(code == 200 and ready.get("ready") is True and all(ready.get("checks", {}).values()),
          f"/ready 200, checks={ready.get('checks')}")
    code, text = request(base, "GET", "/")
    check(code == 200 and 'id="root"' in text and "/assets/" in text, "/ phục vụ dashboard React đã build")

    events = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]
    check(len(events) > 0, f"fixture replay có {len(events)} event")
    code, _ = request(base, "POST", "/api/v1/events", body=events[0])
    check(code == 401, "POST /api/v1/events không token -> 401")
    code, _ = request(base, "GET", "/api/v1/metrics")
    check(code == 401, "GET /api/v1/metrics không token -> 401")

    alert_event = None
    for event in events:
        code, text = request(base, "POST", "/api/v1/events", ingest, event)
        check(code in (200, 201), f"ingest {event['event_id']} -> {code}")
        if code == 201:
            alert_event = event
            break
    check(alert_event is not None, "có ít nhất một event tạo alert")
    run_id, event_id = alert_event["run_id"], alert_event["event_id"]

    code, text = request(base, "POST", "/api/v1/events", ingest, alert_event)
    check(code == 201 and (as_json(text) or {}).get("duplicate") is True, "gửi lại cùng event -> duplicate, không tạo alert mới")

    trace = poll_trace(base, reader, run_id, event_id, brief_deadline_s)
    check(trace is not None, f"trace {run_id}/{event_id} tồn tại")
    prediction = trace.get("prediction") or {}
    check(prediction.get("status") == "success"
          and prediction.get("model_version") == expected["model_version"],
          f"prediction success, model_version={prediction.get('model_version')} "
          f"(registry production: {expected['model_version']})")
    check(bool(trace.get("alert_id")) and bool(trace.get("job_id")), f"alert {trace.get('alert_id')} có job brief")
    check(trace.get("job_status") == "done", f"brief job done (worker stub), state={trace.get('state')}")

    code, text = request(base, "GET", "/api/v1/metrics", reader)
    durable = (as_json(text) or {}).get("durable", {})
    check(code == 200 and durable.get("alerts_total", 0) >= 1 and durable.get("events_total", 0) >= 1,
          f"/api/v1/metrics events_total={durable.get('events_total')} alerts_total={durable.get('alerts_total')}")
    check_production_model(base, reader, expected)
    print(json.dumps({"run_id": run_id, "event_id": event_id, "alert_id": trace.get("alert_id")}))
    return event_id


def wait_ready_response(base, deadline_s):
    """Chờ tới khi /ready trả lời (200 hoặc 503); container mới chạy có thể chưa mở cổng."""
    deadline = time.time() + deadline_s
    while True:
        try:
            code, text = request(base, "GET", "/ready", timeout=5)
            body = as_json(text) or {}
            if code in (200, 503) and "checks" in body:
                if code == 503 and body["checks"].get("ml_adapter_loaded") is not False and time.time() < deadline:
                    time.sleep(2)  # 503 vì lý do khác (worker chưa chạy): chờ tiếp
                    continue
                return code, body
        except OSError:
            pass
        if time.time() >= deadline:
            raise SmokeError(f"/ready không trả lời trong {deadline_s:.0f} s")
        time.sleep(2)


def blocked(base, expect_reason, deadline_s):
    """Cấu hình (bundle, ngưỡng) không khớp registry: không được báo sẵn sàng, không chấm điểm."""
    ingest = token("SMOKE_INGEST_TOKEN")
    code, body = wait_ready_response(base, deadline_s)
    check(code == 503 and body["checks"].get("ml_adapter_loaded") is False,
          f"/ready {code}, checks={body.get('checks')}")
    reason = (body.get("reasons") or {}).get("ml_adapter_loaded")
    check(reason == expect_reason, f"/ready reasons.ml_adapter_loaded={reason} (kỳ vọng {expect_reason})")
    event = json.loads(FIXTURE.read_text(encoding="utf-8").splitlines()[0])
    code, text = request(base, "POST", "/api/v1/events", ingest, event)
    outcome = (as_json(text) or {}).get("outcome")
    check(code == 201 and outcome == "Unscored", f"ingest {event['event_id']} -> {code}, outcome={outcome}")


def persisted(base, run_id, event_id):
    reader = token("SMOKE_READER_TOKEN")
    code, text = request(base, "GET", "/ready")
    check(code == 200, "/ready 200 sau restart")
    code, text = request(base, "GET", f"/api/v1/runs/{run_id}/events/{event_id}", reader)
    trace = as_json(text) or {}
    check(code == 200 and bool(trace.get("alert_id")), f"trace {run_id}/{event_id} còn sau restart (volume /data)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("phase", choices=("seed", "persisted", "model", "blocked"))
    parser.add_argument("--base-url", default=os.environ.get("SMOKE_BASE_URL", "http://127.0.0.1:30100"))
    parser.add_argument("--run-id", default="dev-unsw-v2-50")
    parser.add_argument("--event-id")
    parser.add_argument("--brief-deadline-s", type=float, default=90.0)
    parser.add_argument("--event-id-file", type=Path, help="phase seed: ghi event_id tạo alert vào file này")
    parser.add_argument("--registry", type=Path, default=REGISTRY,
                        help="registry model B; phase seed kiểm server chạy đúng model stage production")
    parser.add_argument("--stage", default="production", choices=("production", "shadow"),
                        help="phase model: stage registry kỳ vọng (shadow = đích rollback, entry rollback_target)")
    parser.add_argument("--expect-reason", default="THRESHOLD_OVERRIDE_REGISTRY_MISMATCH",
                        help="phase blocked: mã lỗi kỳ vọng trong /ready reasons.ml_adapter_loaded")
    parser.add_argument("--ready-deadline-s", type=float, default=120.0)
    args = parser.parse_args(argv)
    base = args.base_url.rstrip("/")
    try:
        if args.phase == "seed":
            event_id = seed(base, args.brief_deadline_s, production_model(args.registry))
            if args.event_id_file:
                args.event_id_file.write_text(event_id + "\n", encoding="utf-8")
        elif args.phase == "model":
            check_production_model(base, token("SMOKE_READER_TOKEN"), production_model(args.registry, args.stage))
        elif args.phase == "blocked":
            blocked(base, args.expect_reason, args.ready_deadline_s)
        else:
            if not args.event_id:
                raise SmokeError("phase persisted cần --event-id")
            persisted(base, args.run_id, args.event_id)
    except (SmokeError, OSError, ValueError, KeyError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
