"""Smoke test profile compose `monitoring` (Prometheus + Grafana), chỉ thư viện chuẩn.

Chạy sau `docker compose --profile monitoring up -d` và `container_smoke.py seed` (để có event):

    GRAFANA_ADMIN_PASSWORD=... python3 deployment/monitoring_smoke.py --summary-file report.md

Mật khẩu Grafana đọc từ biến môi trường, không in ra. Kiểm:
- Prometheus /-/ready; `up{job="soc-backend"} == 1` (scrape /metrics bằng token reader thành công);
  `soc_events_total >= 1`; `soc_model_info` khớp model stage production trong
  ml/registry/models.v1.json (model_version, threshold, policy, đúng giá trị Grafana hiển thị); mọi luật trong EXPECTED_ALERTS đã nạp (/api/v1/rules) và health ok;
- Grafana /api/health database ok; API không đăng nhập bị từ chối (anonymous tắt); datasource
  Prometheus provision sẵn truy vấn được; dashboard DASHBOARD_UID và OPS_DASHBOARD_UID có trong
  /api/search.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from container_smoke import REGISTRY, SmokeError, as_json, check, model_info_matches, production_model

# Khớp deployment/monitoring/alerts.yml và grafana/dashboards/*.json (test tĩnh kiểm).
EXPECTED_ALERTS = (
    "SocBackendDown",
    "SocPredictionErrorsIncreasing",
    "SocBriefFailuresIncreasing",
    "SocBriefFallbackRateHigh",
    "SocBriefQueueBacklog",
    "SocBriefQueueStale",
    "SocTTLDriftDegraded",
    "SocMonitorModelMismatch",
    "SocMonitorUnavailable",
    "SocMonitorStale",
)
DASHBOARD_UID = "soc-overview"
OPS_DASHBOARD_UID = "soc-operations"
DATASOURCE_UID = "soc-prometheus"
BACKEND_JOB = "soc-backend"


def get(url, headers=None, timeout=10):
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        return 0, str(exc)


def poll(fn, deadline_s, interval_s=3.0):
    """Gọi fn() tới khi trả giá trị truthy hoặc hết hạn; trả kết quả cuối (có thể falsy)."""
    end = time.monotonic() + deadline_s
    result = None
    while True:
        result = fn()
        if result or time.monotonic() >= end:
            return result
        time.sleep(interval_s)


def prom_query(prom, expr):
    code, text = get(f"{prom}/api/v1/query?" + urllib.parse.urlencode({"query": expr}))
    body = as_json(text) or {}
    if code != 200 or body.get("status") != "success":
        return []
    return body.get("data", {}).get("result", [])


def prom_scalar(prom, expr):
    result = prom_query(prom, expr)
    return float(result[0]["value"][1]) if result else None


def basic_auth(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")}


def check_prometheus(prom, deadline_s, report, expected):
    ready = poll(lambda: get(f"{prom}/-/ready")[0] == 200, deadline_s)
    check(ready, "Prometheus /-/ready 200")

    up = poll(lambda: prom_scalar(prom, f'up{{job="{BACKEND_JOB}"}}') == 1.0, deadline_s)
    targets = []
    if not up:
        # lastError cho biết lý do (401 = token reader sai, connection refused = backend chưa chạy).
        _, text = get(f"{prom}/api/v1/targets?state=active")
        targets = [{"job": t.get("labels", {}).get("job"), "health": t.get("health"), "error": t.get("lastError")}
                   for t in (as_json(text) or {}).get("data", {}).get("activeTargets", [])]
    check(up, f'up{{job="{BACKEND_JOB}"}} == 1 (scrape /metrics bằng token reader), targets={targets}')
    report.append(("Prometheus target `soc-backend`", "up = 1"))

    def events_seen():
        value = prom_scalar(prom, "soc_events_total")
        return value if value is not None and value >= 1 else None

    events = poll(events_seen, deadline_s)
    check(events is not None, f"soc_events_total = {events} (>= 1 sau phase seed)")
    report.append(("`soc_events_total` qua Prometheus", f"{events:.0f}"))

    def model_info():
        series = [item.get("metric", {}) for item in prom_query(prom, "soc_model_info")]
        return series if len(series) == 1 and model_info_matches(series[0], expected) else None

    series = poll(model_info, deadline_s) or [item.get("metric", {}) for item in prom_query(prom, "soc_model_info")]
    check(len(series) == 1 and model_info_matches(series[0], expected),
          f"soc_model_info qua Prometheus khớp registry production ({expected['model_version']}, "
          f"threshold={expected['threshold']!r}, policy {expected['policy_mode']}), thấy {series}")
    report.append(("`soc_model_info` (bảng model trên Grafana)",
                   f"`{series[0].get('model_version')}`, ngưỡng {series[0].get('threshold')}, "
                   f"{series[0].get('policy_version')}"))

    def alert_rules():
        code, text = get(f"{prom}/api/v1/rules?type=alert")
        groups = (as_json(text) or {}).get("data", {}).get("groups", []) if code == 200 else []
        return {rule.get("name"): rule for group in groups for rule in group.get("rules", [])}

    def all_rules_ok():
        rules = alert_rules()
        return rules if all(rules.get(name, {}).get("health") == "ok" for name in EXPECTED_ALERTS) else None

    # Luật có health "unknown" tới lần đánh giá đầu (evaluation_interval 15s): chờ tới khi đủ và "ok".
    rules = poll(all_rules_ok, deadline_s) or alert_rules()
    missing = sorted(set(EXPECTED_ALERTS) - set(rules))
    check(not missing, f"/api/v1/rules có đủ {len(EXPECTED_ALERTS)} luật cảnh báo (thiếu: {missing})")
    unhealthy = {name: rules[name].get("lastError") or rules[name].get("health")
                 for name in EXPECTED_ALERTS if rules[name].get("health") != "ok"}
    check(not unhealthy, f"luật cảnh báo đánh giá không lỗi (lỗi: {unhealthy})")
    firing = sorted(name for name, rule in rules.items() if rule.get("state") == "firing")
    report.append(("Luật cảnh báo đã nạp", f"{len(rules)} ({', '.join(sorted(rules))})"))
    report.append(("Luật đang firing", ", ".join(firing) or "không có"))


def check_grafana(grafana, user, password, deadline_s, report):
    def health():
        code, text = get(f"{grafana}/api/health")
        return code == 200 and (as_json(text) or {}).get("database") == "ok"

    check(poll(health, deadline_s), "Grafana /api/health database ok")

    code, _ = get(f"{grafana}/api/search?type=dash-db")
    check(code in (401, 403), f"Grafana /api/search không đăng nhập bị từ chối ({code}, anonymous tắt)")
    auth = basic_auth(user, password)

    def datasource_ok():
        code, text = get(f"{grafana}/api/datasources/uid/{DATASOURCE_UID}/health", auth)
        return code == 200 and str((as_json(text) or {}).get("status", "")).upper() == "OK"

    check(poll(datasource_ok, deadline_s), f"datasource {DATASOURCE_UID} truy vấn được Prometheus")

    for uid in (DASHBOARD_UID, OPS_DASHBOARD_UID):
        def dashboard_found(uid=uid):
            code, text = get(f"{grafana}/api/search?type=dash-db", auth)
            hits = as_json(text) if code == 200 else None
            return next((hit for hit in hits or [] if hit.get("uid") == uid), None)

        hit = poll(dashboard_found, deadline_s)
        check(hit is not None, f"dashboard {uid} đã provision")
        report.append(("Grafana dashboard", f"`{uid}` ({hit.get('title')})"))


def write_summary(path, report, ok, error=None):
    lines = ["### Monitoring smoke (Prometheus + Grafana)", "",
             f"Kết quả: {'đạt' if ok else 'KHÔNG đạt'}", "", "| Kiểm tra | Giá trị |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in report]
    if error:
        lines += ["", f"Lỗi: {error}"]
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--prometheus-url", default=os.environ.get("SMOKE_PROMETHEUS_URL", "http://127.0.0.1:9090"))
    parser.add_argument("--grafana-url", default=os.environ.get("SMOKE_GRAFANA_URL", "http://127.0.0.1:3000"))
    parser.add_argument("--deadline-s", type=float, default=120.0, help="hạn chờ cho mỗi bước poll")
    parser.add_argument("--summary-file", type=Path, help="nối bảng tóm tắt Markdown vào file này")
    parser.add_argument("--registry", type=Path, default=REGISTRY,
                        help="registry model B; soc_model_info phải khớp model stage production")
    args = parser.parse_args(argv)
    report = []
    try:
        password = os.environ.get("GRAFANA_ADMIN_PASSWORD", "")
        if not password:
            raise SmokeError("Thiếu biến môi trường GRAFANA_ADMIN_PASSWORD")
        user = os.environ.get("GRAFANA_ADMIN_USER", "admin")
        check_prometheus(args.prometheus_url.rstrip("/"), args.deadline_s, report, production_model(args.registry))
        check_grafana(args.grafana_url.rstrip("/"), user, password, args.deadline_s, report)
    except (SmokeError, OSError, ValueError, KeyError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        if args.summary_file:
            write_summary(args.summary_file, report, False, str(exc))
        return 1
    if args.summary_file:
        write_summary(args.summary_file, report, True)
    print(json.dumps({"ok": True, "checks": len(report)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
