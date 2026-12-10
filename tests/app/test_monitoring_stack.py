"""Kiểm tĩnh stack giám sát (profile compose `monitoring`): không chạy Docker, xác định.

- Metric/label trong luật cảnh báo và dashboard Grafana phải có trong GET /metrics
  (app/backend/api/metrics.py), chỉ cho phép thêm `up` và label target của Prometheus.
- Prometheus đọc token reader từ credentials_file; compose không chứa mật khẩu/token literal.
- Service giám sát chỉ chạy với profile `monitoring`, bind 127.0.0.1, image pin digest.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
import yaml

from app.backend.api.metrics import render_prometheus

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deployment"
MONITORING = DEPLOY / "monitoring"
COMPOSE = DEPLOY / "docker-compose.yml"
PROMETHEUS = MONITORING / "prometheus.yml"
ALERTS = MONITORING / "alerts.yml"
DATASOURCE = MONITORING / "grafana" / "provisioning" / "datasources" / "prometheus.yml"
DASH_PROVIDER = MONITORING / "grafana" / "provisioning" / "dashboards" / "soc-copilot.yml"
DASHBOARD = MONITORING / "grafana" / "dashboards" / "soc-overview.json"
OPS_DASHBOARD = MONITORING / "grafana" / "dashboards" / "soc-operations.json"
DASHBOARDS = sorted((MONITORING / "grafana" / "dashboards").glob("*.json"))
SMOKE = DEPLOY / "monitoring_smoke.py"
MONITOR_FIXTURE = ROOT / "tests" / "app" / "fixtures" / "monitor_status" / "monitor-status.ttl_shift.json"
WORKFLOW = ROOT / ".github" / "workflows" / "container.yml"
MONITORING_SERVICES = ("prometheus", "grafana")
# Label Prometheus gắn khi scrape (job/instance) và label tĩnh trong static_configs.
TARGET_LABELS = {"job", "instance", "service"}
EXTRA_METRICS = {"up": TARGET_LABELS}
PROMQL_WORDS = {"by", "without", "on", "ignoring", "group_left", "group_right", "bool", "and", "or",
                "unless", "offset"}
GROUPING = re.compile(r"\b(?:by|without|on|ignoring)\s*\(([^)]*)\)")
# Biến Grafana ($window, ${window}, $__rate_interval) không phải metric.
GRAFANA_VAR = re.compile(r"\$\{?\w+\}?")


def _exported_metrics() -> dict:
    """{metric: set(label)} đúng như GET /metrics render (mỗi map có một giá trị để có label)."""
    one = {"x": 1}
    snapshot = {
        "durable": {
            "events_total": 1, "predictions_by_status": one, "ml_errors_by_code": one,
            "alerts_by_priority": one, "alerts_by_brief_status": one, "alerts_by_case_status": one,
            "analyst_actions_by_type": one, "audit_by_event_type": one,
            "brief_queue": {"jobs_by_status": one, "depth": 1, "oldest_active_age_s": 1.0,
                            "terminal_errors": one, "jobs_retried": 1},
        },
        "process": {"since_ms": 1000, "counters": {"ingest_http_201": 1, "http_500": 1}},
    }
    info = {"ml_adapter": "bundle", "policy_version": "p", "model_version": "m", "threshold": "0.5"}
    # Trạng thái monitor có đủ kênh và degraded để mọi họ soc_monitor_* có sample và label.
    monitor = json.loads(MONITOR_FIXTURE.read_text(encoding="utf-8"))
    metrics: dict = {}
    for line in render_prometheus(snapshot, info, monitor).splitlines():
        if line.startswith("# TYPE "):
            metrics.setdefault(line.split(" ")[2], set())
        elif not line.startswith("#"):
            name, _, rest = line.partition("{")
            name = name.split(" ")[0]
            metrics.setdefault(name, set()).update(re.findall(r'([a-zA-Z_][a-zA-Z0-9_]*)="', rest))
    return metrics


EXPORTED = _exported_metrics()


def parse_promql(expr: str):
    """(metric names, label names) dùng trong biểu thức PromQL đơn giản của repo này."""
    text = GRAFANA_VAR.sub(" 1m ", re.sub(r'"(?:[^"\\]|\\.)*"', '""', expr))
    labels = set()
    for body in re.findall(r"\{([^}]*)\}", text):
        labels |= set(re.findall(r"([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:=~|!~|!=|=)", body))
    for group in GROUPING.findall(text):
        labels |= {item.strip() for item in group.split(",") if item.strip()}
    bare = GROUPING.sub(" ", re.sub(r"\[[^\]]*\]", " ", re.sub(r"\{[^}]*\}", " ", text)))
    names = set()
    for match in re.finditer(r"(?<![\w.])([a-zA-Z_:][a-zA-Z0-9_:]*)", bare):
        word = match.group(1)
        if word in PROMQL_WORDS or re.match(r"\s*\(", bare[match.end():]):
            continue
        names.add(word)
    return names, labels


def _balanced(expr: str) -> bool:
    """Ngoặc (), [], {} cân bằng ngoài chuỗi (kiểm cú pháp tối thiểu, không thay promtool)."""
    stack, pairs = [], {")": "(", "]": "[", "}": "{"}
    for char in re.sub(r'"(?:[^"\\]|\\.)*"', '""', expr):
        if char in "([{":
            stack.append(char)
        elif char in pairs and (not stack or stack.pop() != pairs[char]):
            return False
    return not stack


def _assert_known(expr: str, legend: str = "") -> set:
    assert _balanced(expr), f"ngoặc không cân bằng: {expr}"
    names, labels = parse_promql(expr)
    assert names, f"không tìm thấy metric trong {expr!r}"
    known = {**EXPORTED, **EXTRA_METRICS}
    unknown = {name for name in names if name not in known}
    assert not unknown, f"metric không có trong app/backend/api/metrics.py: {unknown} ({expr})"
    assert all(name.startswith("soc_") or name == "up" for name in names), expr
    allowed = TARGET_LABELS.union(*(known[name] for name in names))
    labels |= set(re.findall(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}", legend))
    assert labels <= allowed, f"label không có: {labels - allowed} ({expr})"
    return names


def _alert_rules():
    groups = yaml.safe_load(ALERTS.read_text(encoding="utf-8"))["groups"]
    return [rule for group in groups for rule in group["rules"]]


def _dashboard_targets(path=DASHBOARD):
    dashboard = json.loads(path.read_text(encoding="utf-8"))
    return [(panel, target) for panel in dashboard["panels"] for target in panel.get("targets", [])]


def _compose():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def _mounts(service):
    return [mount for mount in service.get("volumes", []) if isinstance(mount, dict)]


def test_parser_sanity():
    names, labels = parse_promql('sum by (status) (rate(soc_predictions_total{status="error"}[5m])) '
                                 '/ clamp_min(sum(up{job="x"}), 1)')
    assert names == {"soc_predictions_total", "up"} and labels == {"status", "job"}
    assert "soc_events_total" in EXPORTED and EXPORTED["soc_alerts_total"] == {"priority"}


def test_alert_rules_use_only_exported_metrics():
    rules = _alert_rules()
    used = set()
    for rule in rules:
        used |= _assert_known(rule["expr"])
    assert "up" in used and {"soc_predictions_total", "soc_brief_jobs", "soc_brief_queue_depth",
                             "soc_brief_queue_oldest_active_age_seconds"} <= used
    for rule in rules:
        if "up" in parse_promql(rule["expr"])[0]:
            assert 'job="soc-backend"' in rule["expr"]


def test_alert_rules_shape_and_match_smoke_test():
    rules = _alert_rules()
    names = [rule["alert"] for rule in rules]
    assert len(names) == len(set(names))
    for rule in rules:
        assert re.fullmatch(r"\d+m", rule["for"]), rule
        assert rule["labels"]["severity"] in ("warning", "critical")
        assert rule["annotations"]["summary"].strip() and rule["annotations"]["description"].strip()
    tree = ast.parse(SMOKE.read_text(encoding="utf-8"))
    consts = {node.targets[0].id: ast.literal_eval(node.value) for node in tree.body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
              and node.targets[0].id in ("EXPECTED_ALERTS", "DASHBOARD_UID", "OPS_DASHBOARD_UID",
                                         "DATASOURCE_UID")}
    assert set(consts["EXPECTED_ALERTS"]) == set(names)
    assert consts["DASHBOARD_UID"] == json.loads(DASHBOARD.read_text(encoding="utf-8"))["uid"]
    assert consts["OPS_DASHBOARD_UID"] == json.loads(OPS_DASHBOARD.read_text(encoding="utf-8"))["uid"]
    assert consts["DATASOURCE_UID"] == yaml.safe_load(DATASOURCE.read_text(encoding="utf-8"))["datasources"][0]["uid"]


def test_dashboard_uses_only_exported_metrics_and_required_panels():
    targets = _dashboard_targets()
    used = set()
    for _, target in targets:
        used |= _assert_known(target["expr"], target.get("legendFormat", ""))
    required = {"soc_events_total", "soc_predictions_total", "soc_prediction_errors_total", "soc_alerts_total",
                "soc_brief_jobs", "soc_brief_queue_depth", "soc_brief_queue_oldest_active_age_seconds",
                "soc_analyst_actions_total", "soc_model_info"}
    assert required <= used, required - used
    dashboard = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    ids = [panel["id"] for panel in dashboard["panels"]]
    assert len(ids) == len(set(ids))
    datasource_uid = yaml.safe_load(DATASOURCE.read_text(encoding="utf-8"))["datasources"][0]["uid"]
    for panel, target in targets:
        assert panel["datasource"]["uid"] == datasource_uid == target["datasource"]["uid"]


@pytest.mark.parametrize("path", DASHBOARDS, ids=lambda p: p.name)
def test_every_dashboard_uses_exported_metrics_and_provisioned_datasource(path):
    dashboard = json.loads(path.read_text(encoding="utf-8"))
    assert dashboard["editable"] is False and dashboard["uid"]
    ids = [panel["id"] for panel in dashboard["panels"]]
    assert len(ids) == len(set(ids))
    datasource_uid = yaml.safe_load(DATASOURCE.read_text(encoding="utf-8"))["datasources"][0]["uid"]
    targets = _dashboard_targets(path)
    assert targets
    for panel, target in targets:
        _assert_known(target["expr"], target.get("legendFormat", ""))
        assert panel["datasource"]["uid"] == datasource_uid == target["datasource"]["uid"]
    variables = {var["name"] for var in dashboard.get("templating", {}).get("list", [])}
    for _, target in targets:
        used = set(re.findall(r"\$\{?(\w+)\}?", target["expr"])) - {"__rate_interval", "__interval", "__range"}
        assert used <= variables, (path.name, used - variables)


def test_dashboard_uids_unique():
    uids = [json.loads(path.read_text(encoding="utf-8"))["uid"] for path in DASHBOARDS]
    assert len(uids) == len(set(uids)) and {"soc-overview", "soc-operations"} <= set(uids)


def _percent_refs(panel):
    """refId hiển thị dạng phần trăm (unit mặc định của panel hoặc override theo refId)."""
    refs = {target["refId"] for target in panel.get("targets", [])}
    defaults = panel["fieldConfig"]["defaults"].get("unit")
    percent = set(refs) if defaults in ("percent", "percentunit") else set()
    for override in panel["fieldConfig"].get("overrides", []):
        if override["matcher"]["id"] != "byFrameRefID":
            continue
        for prop in override["properties"]:
            if prop["id"] == "unit":
                (percent.add if prop["value"] in ("percent", "percentunit") else percent.discard)(
                    override["matcher"]["options"])
    return percent


def test_ops_dashboard_content_rules():
    """AGENTS.md mục 7: không hiện score như xác suất, Not flagged không phải an toàn, tỉ lệ kèm số đếm."""
    dashboard = json.loads(OPS_DASHBOARD.read_text(encoding="utf-8"))
    panels = dashboard["panels"]
    for panel in panels:
        targets = panel.get("targets", [])
        # Không có metric/label score; không nhóm theo category tấn công.
        used = set().union(*(set().union(*parse_promql(target["expr"])) for target in targets)) if targets else set()
        assert not {word for word in used if re.search(r"score|attack|categor", word, re.I)}, panel["title"]
        percent = _percent_refs(panel) if targets else set()
        ratio_refs = {target["refId"] for target in targets if re.search(r"\)\s*/\s*\(", target["expr"])}
        # Mọi tỉ lệ hiển thị dạng phần trăm, và panel đó có ít nhất một series số đếm (mẫu số/tử số).
        assert ratio_refs <= percent, (panel["title"], ratio_refs - percent)
        if percent:
            counts = {target["refId"] for target in targets} - percent
            assert counts, f"tỉ lệ không kèm số đếm: {panel['title']}"
        # Mẫu số bằng 0 không được hiện thành 0%: tỉ lệ chia cho (mẫu số > 0), không clamp_min(..., 1).
        for target in targets:
            if target["refId"] in ratio_refs:
                assert "> 0)" in target["expr"], panel["title"]
        title = panel["title"].lower()
        assert "an toàn" not in title and "normal" not in title and "safe" not in title, panel["title"]
    text = next(panel for panel in panels if panel["type"] == "text")["options"]["content"]
    for phrase in ("không hiển thị score", "Score không phải xác suất", "Not flagged",
                   "Không chứng minh lưu lượng an toàn", "Chưa có metric"):
        assert phrase in text, phrase


def test_fallback_rule_counts_brief_result_failures():
    """Fallback theo brief job: counter BriefResult (gồm failure job done) + job failed/expired ở hàng đợi.

    Không dùng hiệu gauge brief_status của alert (sai khi retry/tạo lại brief, bị clamp).
    """
    rule = next(rule for rule in _alert_rules() if rule["alert"] == "SocBriefFallbackRateHigh")
    expr = rule["expr"]
    names, labels = parse_promql(expr)
    assert names == {"soc_brief_results_total", "soc_brief_jobs"} and labels == {"status"}
    assert 'increase(soc_brief_results_total{status="failure"}[30m])' in expr
    assert 'delta(soc_brief_jobs{status=~"failed|expired"}[30m])' in expr
    assert re.search(r"\)\s*>=\s*10\s*$", expr) and " and " in expr and "> 0)" in expr


def _ops_panel(panel_id):
    dashboard = json.loads(OPS_DASHBOARD.read_text(encoding="utf-8"))
    return next(panel for panel in dashboard["panels"] if panel["id"] == panel_id)


def test_ops_fallback_panels_use_brief_result_counter_and_consistent_ratio():
    """Lý do fallback lấy error_code từ soc_brief_results_total; tỉ lệ dùng đúng biểu thức số đếm."""
    reasons = {t["refId"]: t for t in _ops_panel(23)["targets"]}
    assert reasons["B"]["expr"] == ('round(sum by (error_code) (increase(soc_brief_results_total'
                                    '{status="failure"}[$window]))) > 0')
    assert "{{error_code}}" in reasons["B"]["legendFormat"]
    assert "chưa export" not in json.dumps(_ops_panel(23), ensure_ascii=False)
    counts = {t["refId"]: t["expr"] for t in _ops_panel(21)["targets"]}
    series = {t["refId"]: t["expr"] for t in _ops_panel(22)["targets"]}
    failed, ratio = counts["B"], counts["C"]
    assert ratio == series["A"] and ratio.startswith(failed + " / (")
    assert ratio == f"{failed} / ({series['B']} > 0)"
    for expr in (*counts.values(), *series.values()):
        assert "soc_alerts_by_brief_status" not in expr and "offset" not in expr
    text = _ops_panel(1)["options"]["content"]
    assert "`error_code` của BriefResult lỗi" not in text and "soc_brief_results_total" in text


def test_prometheus_scrapes_backend_with_credentials_file_only():
    text = PROMETHEUS.read_text(encoding="utf-8")
    config = yaml.safe_load(text)
    jobs = {job["job_name"]: job for job in config["scrape_configs"]}
    job = jobs["soc-backend"]
    assert job["metrics_path"] == "/metrics" and job["scrape_interval"] == "15s"
    assert job["static_configs"][0]["targets"] == ["backend:30100"]
    assert job["authorization"] == {"type": "Bearer", "credentials_file": "/etc/prometheus/reader_token"}
    for scrape in config["scrape_configs"]:
        auth = scrape.get("authorization", {})
        assert "credentials" not in auth and "bearer_token" not in scrape and "basic_auth" not in scrape
    assert not re.search(r"(?m)^\s*(credentials|bearer_token|password)\s*:", text)
    assert config["rule_files"] == ["/etc/prometheus/alerts.yml"]
    mounts = {m["target"]: m for m in _mounts(_compose()["services"]["prometheus"])}
    assert mounts["/etc/prometheus/alerts.yml"]["source"] == "./monitoring/alerts.yml"
    token = mounts[job["authorization"]["credentials_file"]]
    assert token["read_only"] is True and token["type"] == "bind"
    assert re.fullmatch(r"\$\{SOC_PROMETHEUS_READER_TOKEN_FILE:-\./monitoring/secrets/[\w.-]+\}", token["source"])


def test_monitoring_services_profile_ports_images_and_mounts():
    compose = _compose()
    services = compose["services"]
    assert "profiles" not in services["backend"]
    for name in MONITORING_SERVICES:
        service = services[name]
        assert service["profiles"] == ["monitoring"], name
        assert re.fullmatch(r"[a-z0-9./-]+:v?\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", service["image"]), service["image"]
        for port in service["ports"]:
            assert str(port).startswith("127.0.0.1:"), port
        binds = _mounts(service)
        assert binds and all(m["type"] == "bind" and m["read_only"] is True for m in binds), name
        named = [m for m in service["volumes"] if isinstance(m, str)]
        assert len(named) == 1 and named[0].split(":")[0] in compose["volumes"], name
    for name, service in services.items():
        for port in service.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), (name, port)


def test_grafana_auth_and_no_password_literal():
    text = COMPOSE.read_text(encoding="utf-8")
    grafana = _compose()["services"]["grafana"]
    env = grafana["environment"]
    assert env["GF_AUTH_ANONYMOUS_ENABLED"] == "false"
    assert env["GF_USERS_ALLOW_SIGN_UP"] == "false"
    # Mật khẩu chỉ từ biến môi trường, không có giá trị mặc định trong repo; entrypoint chặn rỗng/admin.
    assert env["GF_SECURITY_ADMIN_PASSWORD"] in ("${GRAFANA_ADMIN_PASSWORD:-}", "${GRAFANA_ADMIN_PASSWORD}") or \
        env["GF_SECURITY_ADMIN_PASSWORD"].startswith("${GRAFANA_ADMIN_PASSWORD:?")
    script = " ".join(grafana["entrypoint"])
    assert '-z "$${GF_SECURITY_ADMIN_PASSWORD}"' in script and "exit 64" in script and "exec /run.sh" in script
    for line in text.splitlines():
        if line.strip().startswith(("#", "-")):
            continue
        key, sep, value = line.strip().partition(":")
        if sep and re.search(r"(?i)password|secret|token", key) and value.strip():
            assert value.strip().startswith("${"), line
    mounts = {m["target"]: m["source"] for m in _mounts(grafana)}
    provider = yaml.safe_load(DASH_PROVIDER.read_text(encoding="utf-8"))["providers"][0]
    assert mounts[provider["options"]["path"]] == "./monitoring/grafana/dashboards"
    assert mounts["/etc/grafana/provisioning/datasources"] == "./monitoring/grafana/provisioning/datasources"
    datasource = yaml.safe_load(DATASOURCE.read_text(encoding="utf-8"))["datasources"][0]
    assert datasource["url"] == "http://prometheus:9090" and datasource["type"] == "prometheus"


def test_workflow_monitoring_smoke_job():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["monitoring-smoke"]
    for key, value in job["env"].items():
        if re.search(r"TOKEN|PASSWORD", key):
            assert value.startswith("dev-only-") and value.endswith("-not-a-secret"), key
    runs = [step.get("run", "") for step in job["steps"]]
    joined = "\n".join(runs)
    assert "--profile monitoring up -d" in joined
    assert "container_smoke.py seed" in joined and "monitoring_smoke.py" in joined
    assert "GITHUB_STEP_SUMMARY" in joined
    assert "docker push" not in joined and "docker login" not in joined
    last = job["steps"][-1]
    assert last.get("if") == "always()" and "down -v" in last["run"]
    assert "build-smoke" in workflow["jobs"]


@pytest.mark.parametrize("path", [PROMETHEUS, ALERTS, DATASOURCE, DASH_PROVIDER, DASHBOARD, OPS_DASHBOARD, SMOKE, COMPOSE,
                                  DEPLOY / "RUNBOOK.md", WORKFLOW])
def test_monitoring_files_have_no_em_dash_or_local_paths(path):
    text = path.read_text(encoding="utf-8")
    assert "\u2014" not in text
    assert not re.search(r"/(Users|home|Volumes)/[\w.-]+", text)


def test_token_directory_is_ignored():
    assert "deployment/monitoring/secrets/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "deployment/monitoring/secrets" in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert not (MONITORING / "secrets").exists() or not any((MONITORING / "secrets").iterdir())


MONITOR_ROW = "Sức khỏe model (monitor drift theo lô)"
STALE_SECONDS = 900  # 3 x SOC_MONITOR_EVERY_S mặc định (300 s) của service monitor (alerts.yml)


def test_ops_dashboard_model_health_row():
    """Một hàng Sức khỏe model trên dashboard vận hành, chỉ dùng soc_monitor_*; không thêm dashboard."""
    assert {path.name for path in DASHBOARDS} == {"soc-overview.json", "soc-operations.json"}
    panels = json.loads(OPS_DASHBOARD.read_text(encoding="utf-8"))["panels"]
    rows = [panel for panel in panels if panel["type"] == "row" and "Sức khỏe model" in panel["title"]]
    assert [row["title"] for row in rows] == [MONITOR_ROW]
    start = panels.index(rows[0])
    following = panels[start + 1:]
    assert following and all(panel["type"] != "row" for panel in following)
    used = set()
    for panel in following:
        for target in panel["targets"]:
            names = _assert_known(target["expr"], target.get("legendFormat", ""))
            assert all(name.startswith("soc_monitor_") for name in names), target["expr"]
            used |= names
    assert used == {"soc_monitor_degraded", "soc_monitor_channel_alarm", "soc_monitor_last_run_timestamp_seconds",
                    "soc_monitor_windows_total", "soc_monitor_status_available", "soc_monitor_channel_statistic",
                    "soc_monitor_channel_threshold", "soc_monitor_model_matches_serving"}
    assert not any("shadow" in json.dumps(panel).lower() for panel in following)
    degraded = next(panel for panel in following if panel["targets"][0]["expr"] == "soc_monitor_degraded")
    texts = {m["text"] for mapping in degraded["fieldConfig"]["defaults"]["mappings"] for m in mapping["options"].values()}
    assert "Detector suy giảm: rủi ro bỏ sót tăng" in texts
    age = next(panel for panel in following if any("time() -" in t["expr"] for t in panel["targets"]))
    assert age["fieldConfig"]["defaults"]["thresholds"]["steps"][-1]["value"] == STALE_SECONDS
    for panel in following:
        if panel["type"] == "timeseries":
            assert panel["fieldConfig"]["defaults"]["unit"] not in ("percent", "percentunit")


def test_model_health_alerts():
    rules = {rule["alert"]: rule for rule in _alert_rules()}
    degraded, stale = rules["SocTTLDriftDegraded"], rules["SocMonitorStale"]
    mismatch, unavailable = rules["SocMonitorModelMismatch"], rules["SocMonitorUnavailable"]
    # Degraded chỉ báo khi file thuộc đúng model đang phục vụ.
    assert degraded["expr"].strip() == "soc_monitor_degraded == 1 and on() soc_monitor_model_matches_serving == 1"
    assert mismatch["expr"].strip() == "soc_monitor_model_matches_serving == 0"
    assert mismatch["labels"]["severity"] == "warning"
    # File thiếu/hỏng: luật riêng chờ ngắn để degraded tự resolve không im lặng.
    assert unavailable["expr"].strip() == "soc_monitor_status_available == 0"
    assert unavailable["labels"]["severity"] == "warning" and int(unavailable["for"][:-1]) <= 5
    # Stale chỉ theo thời gian: không có sample khi chưa từng có file, nên stack mới không báo trùng.
    assert parse_promql(stale["expr"])[0] == {"soc_monitor_last_run_timestamp_seconds"}
    assert stale["expr"].strip() == f"time() - soc_monitor_last_run_timestamp_seconds > {STALE_SECONDS}"
    for rule in (degraded, stale, mismatch, unavailable):
        text = rule["annotations"]["summary"] + rule["annotations"]["description"]
        assert "RUNBOOK-degraded-mode.md" in text and "RUNBOOK.md mục 8" in text
    assert "Detector suy giảm: rủi ro bỏ sót tăng" in degraded["annotations"]["summary"]
    assert "không suy ra detector ổn" in unavailable["annotations"]["summary"]
    monitor_rules = [name for name, rule in rules.items() if "soc_monitor_" in rule["expr"]]
    assert sorted(monitor_rules) == ["SocMonitorModelMismatch", "SocMonitorStale", "SocMonitorUnavailable",
                                     "SocTTLDriftDegraded"]
    comments = ALERTS.read_text(encoding="utf-8")
    assert "Không tự tắt khi file cũ" not in comments and "TỰ RESOLVE" in comments


def test_monitor_status_dir_created_before_compose_up():
    """create_host_path tạo thư mục owner root: RUNBOOK phải mkdir trước mọi lệnh compose up có backend."""
    text = (DEPLOY / "RUNBOOK.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    ups = [i for i, line in enumerate(lines) if line.startswith("docker compose") and " up -d" in line
           or line.strip().endswith("up -d --build") and "docker compose" in lines[i - 1]]
    assert ups
    for i in ups:
        before = "\n".join(lines[max(0, i - 12):i])
        assert "mkdir -p deployment/monitor-status" in before, lines[i]
    assert "compose tạo rỗng" not in COMPOSE.read_text(encoding="utf-8")
