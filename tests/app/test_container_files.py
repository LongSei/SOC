"""Kiểm tĩnh file container của backend C (không chạy Docker, xác định)."""
from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "deployment" / "Dockerfile"
DOCKERIGNORE = ROOT / ".dockerignore"
COMPOSE = ROOT / "deployment" / "docker-compose.yml"
WORKFLOW = ROOT / ".github" / "workflows" / "container.yml"
LOCKS = {"prototype/requirements.lock.txt", "llm/requirements-corpus.txt"}


def _instructions():
    """(KEYWORD, args) của Dockerfile, đã nối dòng tiếp nối `\\` và bỏ comment."""
    out, buf = [], ""
    for raw in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not buf and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        buf += line
        keyword, _, args = buf.partition(" ")
        out.append((keyword.upper(), args.strip()))
        buf = ""
    return out


def test_pip_installs_only_from_the_two_lock_files():
    instructions = _instructions()
    copied = {}
    for keyword, args in instructions:
        if keyword == "COPY" and not args.startswith("--from"):
            parts = args.split()
            if len(parts) == 2:
                copied[parts[1]] = parts[0]
    installs = [args for keyword, args in instructions if keyword == "RUN" and "pip install" in args]
    assert installs, "Dockerfile phải cài dependency bằng pip"
    sources = set()
    for args in installs:
        for command in args.split("&&"):
            tokens = shlex.split(command)
            if "install" not in tokens:
                continue
            rest = tokens[tokens.index("install") + 1:]
            i = 0
            while i < len(rest):
                if rest[i] == "-r":
                    sources.add(copied.get(rest[i + 1], rest[i + 1]))
                    i += 2
                    continue
                assert rest[i].startswith("-"), f"pip install có package ngoài lock: {rest[i]}"
                assert rest[i] not in ("-e", "--editable", "--index-url", "--extra-index-url", "-i")
                i += 1
    assert sources == LOCKS


def test_runs_as_non_root_with_healthcheck_on_ready():
    instructions = _instructions()
    users = [args for keyword, args in instructions if keyword == "USER"]
    assert users and users[-1].split(":")[0] not in ("root", "0")
    healthchecks = [args for keyword, args in instructions if keyword == "HEALTHCHECK"]
    assert len(healthchecks) == 1 and "/ready" in healthchecks[0]
    bases = [args for keyword, args in instructions if keyword == "FROM"]
    stages = {base.split()[-1] for base in bases if " AS " in base}
    external = [base for base in bases if base.split()[0] not in stages]
    assert any(re.match(r"python:3\.11\.\d+-slim", base) for base in external), "base Python phải pin patch version"
    assert all(":latest" not in base and "@sha256:" in base.split()[0] for base in external)


def test_dockerignore_excludes_secrets_and_local_data():
    entries = {line.strip() for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
               if line.strip() and not line.startswith("#")}
    for required in (".git", ".env", "deployment/server.env", ".venv", "data/processed",
                     "artifacts", "runs", "app/ui/node_modules"):
        assert required in entries, required


def test_compose_has_no_real_token_and_uses_known_env_names():
    text = COMPOSE.read_text(encoding="utf-8")
    # role:user_id:token (token >= 16 ký tự) là dạng credential của SOC_AUTH_TOKENS.
    assert not re.search(r"(reader|analyst|ingest|worker):[\w.-]+:[\w-]{16,}", text)
    assert not re.search(r"(?i)(api[_-]?key|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}", text)
    env = yaml.safe_load(text)["services"]["backend"]["environment"]
    assert env["SOC_AUTH_TOKENS"].startswith("${") and env["SOC_AUTH_TOKENS"].endswith("}")
    # Key LLM chỉ từ env file/shell, mặc định rỗng (fail closed); worker mặc định stub.
    for key in ("GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        assert env[key] == f"${{{key}:-}}", key
    assert _compose_default(env["SOC_BRIEF_WORKER"]) == "stub" and env["SOC_ML_ADAPTER"] == "bundle"
    assert env["DATABASE_URL"].startswith("sqlite:////data/")
    assert set(env) <= _known_env_names(), set(env) - _known_env_names()


def _known_env_names():
    """Biến backend (config.py) và worker LLM của D (llm/*.py) đọc từ môi trường."""
    known = set(re.findall(r'os\.getenv\(\s*"([A-Z0-9_]+)"',
                           (ROOT / "app/backend/core/config.py").read_text(encoding="utf-8")))
    for name in ("config.py", "providers.py", "openrouter.py", "runtime_config.py"):
        path = ROOT / "llm" / name
        if path.is_file():
            known |= set(re.findall(r'(?:values|os\.environ|file_values)\.get\(\s*"([A-Z0-9_]+)"',
                                    path.read_text(encoding="utf-8")))
    # SOC_EXPOSE_API_DOCS: app/backend/core/config.py trên main (#171); branch chưa gộp main thì backend bỏ qua.
    return known | {"SOC_EXPOSE_API_DOCS"}


def test_workflow_is_read_only_and_does_not_push():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert workflow["permissions"] == {"contents": "read"}
    assert "docker push" not in text and "docker login" not in text
    assert workflow["jobs"]["build-smoke"]["env"]["GEMINI_API_KEY"] == ""


def test_runbook_container_backup_keeps_wal_files():
    """DB WAL: hướng dẫn backup container phải lấy nguyên /data và dùng backup API."""
    text = (ROOT / "deployment" / "RUNBOOK.md").read_text(encoding="utf-8")
    assert 'docker cp "$CID":/data artifacts/soc-data-copy' in text
    assert "deployment/db.sh backup artifacts/soc-data-copy/soc_app.db" in text
    assert "rm -f /data/soc_app.db-wal /data/soc_app.db-shm" in text
    assert "bản sao file DB lấy" not in text


# ---- Model production theo registry (#127, #132): compose/image phải phục vụ đúng model đó ----
REGISTRY = ROOT / "ml" / "registry" / "models.v1.json"


def _production():
    import json

    rows = [m for m in json.loads(REGISTRY.read_text(encoding="utf-8"))["models"] if m["stage"] == "production"]
    assert len(rows) == 1
    return rows[0]


def _dockerfile_env():
    env = {}
    for keyword, args in _instructions():
        if keyword == "ENV":
            for token in shlex.split(args):
                key, sep, value = token.partition("=")
                if sep:
                    env[key] = value
    return env


def _compose_default(value):
    """Giá trị mặc định của ``${VAR:-x}``/``${VAR-x}`` (docker compose config khi VAR chưa đặt)."""
    match = re.fullmatch(r"\$\{(\w+):?-(.*)\}", value)
    assert match, value
    return match.group(2)


def test_image_and_compose_default_to_registry_production_model():
    prod = _production()
    assert prod.get("policy_mode") == "binary-review" and prod.get("high_tier") == "disabled"
    bundle_dir, threshold = prod["bundle_dir"], float(prod["threshold"])

    env = _dockerfile_env()
    assert env["SOC_ML_ADAPTER"] == "bundle" and env["SOC_POLICY_MODE"] == prod["policy_mode"]
    assert env["SOC_ML_BUNDLE_DIR"] == bundle_dir
    assert float(env["SOC_ML_THRESHOLD_OVERRIDE"]) == threshold

    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["backend"]["environment"]
    assert compose["SOC_ML_ADAPTER"] == "bundle" and compose["SOC_POLICY_MODE"] == prod["policy_mode"]
    assert _compose_default(compose["SOC_ML_BUNDLE_DIR"]) == bundle_dir
    assert float(_compose_default(compose["SOC_ML_THRESHOLD_OVERRIDE"])) == threshold
    # Rỗng phải tắt override (rollback về ngưỡng của bundle), nên ngưỡng dùng `-` chứ không `:-`.
    assert compose["SOC_ML_THRESHOLD_OVERRIDE"].startswith("${SOC_ML_THRESHOLD_OVERRIDE-")


def test_image_contains_production_and_rollback_bundles():
    import hashlib

    prod = _production()
    bundle_dir = prod["bundle_dir"].rstrip("/")
    copies = {tuple(args.split()) for keyword, args in _instructions()
              if keyword == "COPY" and not args.startswith("--from")}
    assert (f"{bundle_dir}/", f"{bundle_dir}/") in copies
    assert ("ml/bundle/", "ml/bundle/") in copies  # bundle shadow, giữ để rollback
    entries = [line.strip() for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
               if line.strip() and not line.startswith("#")]
    excluded_parent = next((e for e in entries if not e.startswith("!") and bundle_dir.startswith(e + "/")), None)
    if excluded_parent is not None:
        assert entries.index(f"!{bundle_dir}") > entries.index(excluded_parent)
    manifest = ROOT / bundle_dir / "manifest.json"
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == prod["manifest_sha256"]
    for name in ("metadata.json", "model.joblib", "preprocessor.joblib"):
        assert (ROOT / bundle_dir / name).is_file()
    # Guard ngưỡng (review #165) đọc registry trong image; .dockerignore không được loại nó.
    assert ("ml/registry/models.v1.json", "ml/registry/models.v1.json") in copies
    assert not any(e in ("ml/registry", "ml/registry/models.v1.json", "ml") for e in entries)


def test_smoke_reads_expected_model_from_registry_and_parses_model_info():
    import importlib.util

    spec = importlib.util.spec_from_file_location("container_smoke", ROOT / "deployment" / "container_smoke.py")
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    prod = _production()
    expected = smoke.production_model()
    assert expected == {"model_version": prod["model_version"], "threshold": float(prod["threshold"]),
                        "policy_mode": "binary-review", "high_tier": "disabled"}

    from app.backend.api.metrics import render_prometheus

    snapshot = {
        "durable": {
            "events_total": 3, "predictions_by_status": {"success": 3}, "ml_errors_by_code": {},
            "alerts_by_priority": {"Medium": 1}, "alerts_by_brief_status": {}, "alerts_by_case_status": {},
            "analyst_actions_by_type": {}, "audit_by_event_type": {},
            "brief_queue": {"jobs_by_status": {}, "depth": 0, "oldest_active_age_s": None,
                            "terminal_errors": {}, "jobs_retried": 0},
        },
        "process": {"since_ms": 1000, "counters": {}},
    }
    good = {"ml_adapter": "bundle", "policy_version": "binary-review-v1-dev",
            "model_version": prod["model_version"], "threshold": repr(float(prod["threshold"]))}
    text = render_prometheus(snapshot, good)
    infos = [labels for labels, value in smoke.metric_samples(text, "soc_model_info") if value == 1]
    assert infos == [good] and smoke.model_info_matches(infos[0], expected)
    high = [v for labels, v in smoke.metric_samples(text, "soc_alerts_total") if labels.get("priority") in ("High", "Critical")]
    assert sum(high) == 0
    # Bundle cũ (ảnh Grafana S10: v0.2.0_f2_optimized, 0,85) phải bị smoke bắt.
    old = {**good, "model_version": "v0.2.0_f2_optimized", "threshold": "0.8500000000000002"}
    assert not smoke.model_info_matches(old, expected)
    assert not smoke.model_info_matches({**good, "threshold": "0.85"}, expected)
    # Rollback (RUNBOOK mục 7): phase model --stage shadow kỳ vọng bundle cũ ở ngưỡng của nó.
    shadow = smoke.production_model(stage="shadow")
    assert shadow["model_version"] == "v0.2.0_f2_optimized" and abs(shadow["threshold"] - 0.85) < 1e-9
    assert smoke.model_info_matches(old, shadow)


def _smoke_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("container_smoke", ROOT / "deployment" / "container_smoke.py")
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    return smoke


def _registry_file(tmp_path, models):
    import json

    path = tmp_path / "models.v1.json"
    path.write_text(json.dumps({"registry_version": 1, "models": models}), encoding="utf-8")
    return path


def _entry(version, stage, threshold, **extra):
    return {"model_version": version, "stage": stage, "threshold": threshold, **extra}


def test_smoke_rollback_picks_marked_entry_when_two_shadows(tmp_path):
    smoke = _smoke_module()
    models = [_entry("cand-v3", "shadow", 0.72), _entry("old-f2", "shadow", 0.85, rollback_target=True),
              _entry("prod", "production", 0.61, policy_mode="binary-review", high_tier="disabled")]
    shadow = smoke.production_model(_registry_file(tmp_path, models), stage="shadow")
    assert shadow["model_version"] == "old-f2" and shadow["threshold"] == 0.85
    # Thứ tự entry không đổi đích rollback.
    shadow = smoke.production_model(_registry_file(tmp_path, models[::-1]), stage="shadow")
    assert shadow["model_version"] == "old-f2"
    assert smoke.production_model(_registry_file(tmp_path, models))["model_version"] == "prod"


def test_smoke_rollback_keeps_old_behaviour_without_marker(tmp_path):
    smoke = _smoke_module()
    prod = _entry("prod", "production", 0.61)
    one = smoke.production_model(_registry_file(tmp_path, [_entry("old-f2", "shadow", 0.85), prod]), stage="shadow")
    assert one["model_version"] == "old-f2"
    two = _registry_file(tmp_path, [_entry("cand-v3", "shadow", 0.72), _entry("old-f2", "shadow", 0.85), prod])
    with pytest.raises(smoke.SmokeError, match="đúng 1 model shadow, có 2"):
        smoke.production_model(two, stage="shadow")


@pytest.mark.parametrize("models", [
    [_entry("a", "shadow", 0.7, rollback_target=True), _entry("b", "shadow", 0.8, rollback_target=True)],
    [_entry("a", "production", 0.7, rollback_target=True), _entry("b", "shadow", 0.8)],
    [_entry("a", "shadow", 0.7, rollback_target=False), _entry("b", "shadow", 0.8)],
])
def test_smoke_rejects_invalid_rollback_marker(tmp_path, models):
    smoke = _smoke_module()
    with pytest.raises(smoke.SmokeError, match="rollback_target"):
        smoke.production_model(_registry_file(tmp_path, models), stage="shadow")


def test_ci_checks_guard_and_rollback_in_real_container():
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["build-smoke"]["steps"]
    runs = "\n".join(step.get("run", "") for step in steps)
    assert "container_smoke.py blocked" in runs and "THRESHOLD_OVERRIDE_REGISTRY_MISMATCH" in runs
    assert "container_smoke.py model --stage shadow" in runs and "SOC_ML_THRESHOLD_OVERRIDE= " in runs


# ---- LLM thật theo env, service monitor và quickstart Docker ----
LLM_ENV_DEFAULTS = {
    "SOC_BRIEF_WORKER": "stub",
    "LLM_PROVIDER": "gemini",
    "GEMINI_API_KEY": "",
    "GEMINI_MODEL": "",
    "OPENROUTER_API_KEY": "",
    "OPENROUTER_MODEL": "",
    "SOC_LLM_MAX_CALLS": "",
    "D_RETRIEVAL_CONFIG": "llm/runtime/legacy-development.v1.json",
}
MONITOR_COMMAND = ["python", "-m", "evaluation.monitor_follow", "--base-url", "http://backend:30100",
                   "--run-id", "${SOC_MONITOR_RUN_ID:-}", "--token-file", "/run/secrets/soc_reader_token",
                   "--every", "${SOC_MONITOR_EVERY_S:-300}", "--output", "/monitor-status/monitor-status.json"]


def _compose():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def _stages():
    """{tên stage: [(KEYWORD, args)]} theo thứ tự trong Dockerfile."""
    stages, current = {}, None
    for keyword, args in _instructions():
        if keyword == "FROM":
            current = args.split()[-1]
            stages[current] = []
        stages[current].append((keyword, args))
    return stages


def test_compose_passes_llm_env_with_safe_defaults():
    env = _compose()["services"]["backend"]["environment"]
    for key, default in LLM_ENV_DEFAULTS.items():
        assert env[key].startswith(f"${{{key}:-") and _compose_default(env[key]) == default, key
    telemetry = env["SOC_LLM_TELEMETRY_PATH"]
    # `-` (không `:-`): đặt rỗng để tắt telemetry; mặc định nằm dưới artifacts/ (llm/telemetry.py bắt buộc).
    assert telemetry.startswith("${SOC_LLM_TELEMETRY_PATH-") and _compose_default(telemetry).startswith("artifacts/")
    mounts = [v for v in _compose()["services"]["backend"]["volumes"] if isinstance(v, str)]
    assert "soc-artifacts:/app/artifacts" in mounts
    # Không literal key nào trong compose: chỉ ${VAR:-} rỗng.
    text = COMPOSE.read_text(encoding="utf-8")
    assert not re.search(r"(?i)(AIza[0-9A-Za-z_-]{20,}|sk-or-[0-9A-Za-z-]{10,})", text)


def test_llm_defaults_match_d_runtime():
    """Mặc định compose khớp D: provider hợp lệ, model rỗng thì D dùng model mặc định của nó."""
    from llm import providers

    env = _compose()["services"]["backend"]["environment"]
    assert _compose_default(env["LLM_PROVIDER"]) == providers.DEFAULT_PROVIDER
    assert (ROOT / _compose_default(env["D_RETRIEVAL_CONFIG"])).is_file()


def test_monitor_service_interface_profile_secret_and_volumes():
    compose = _compose()
    services = compose["services"]
    monitor = services["monitor"]
    assert monitor["profiles"] == ["monitoring"]
    assert "profiles" not in services["backend"]
    assert monitor["build"]["target"] == "monitor" and services["backend"]["build"]["target"] == "runtime"
    assert monitor["command"] == MONITOR_COMMAND
    assert "ports" not in monitor
    assert monitor["secrets"] == ["soc_reader_token"]
    secret_file = compose["secrets"]["soc_reader_token"]["file"]
    assert secret_file.startswith("${SOC_MONITOR_READER_TOKEN_FILE:-${SOC_PROMETHEUS_READER_TOKEN_FILE:-./monitoring/secrets/")
    assert monitor["depends_on"]["backend"]["condition"] == "service_healthy"
    # Cùng thư mục trạng thái: monitor ghi được, backend chỉ đọc; mặc định là named volume monitor-status.
    status = "${SOC_MONITOR_STATUS_DIR:-monitor-status}:/monitor-status"
    assert status in monitor["volumes"] and status + ":ro" in services["backend"]["volumes"]
    assert "monitor-status" in compose["volumes"] and "soc-artifacts" in compose["volumes"]
    env = services["backend"]["environment"]
    assert env["SOC_MONITOR_STATUS_PATH"] == MONITOR_COMMAND[-1]
    # Banner "đã cũ" khớp SocMonitorStale: 3 x chu kỳ mặc định.
    assert int(_compose_default(env["SOC_MONITOR_STALE_AFTER_S"])) == 3 * int(_compose_default(MONITOR_COMMAND[MONITOR_COMMAND.index("--every") + 1]))


def test_backend_port_matches_monitor_base_url():
    instructions = _instructions()
    cmd = [args for keyword, args in instructions if keyword == "CMD"][-1]
    assert '"--port", "30100"' in cmd
    assert MONITOR_COMMAND[4].endswith(":30100")


def test_dockerfile_monitor_stage_contents_and_runtime_is_last():
    stages = _stages()
    assert list(stages)[-1] == "runtime", "docker build không --target phải ra image backend"
    monitor = stages["monitor"]
    assert monitor[0] == ("FROM", "pybase AS monitor") and stages["runtime"][0] == ("FROM", "pybase AS runtime")
    copies = {tuple(args.split()) for keyword, args in monitor if keyword == "COPY"}
    for src in ("evaluation/", "data/protocols/", "ml/registry/",
                "data/reports/unsw-nb15-dataset-v2/split_manifest.json", "simulator/*.py"):
        assert any(c[0] == src for c in copies), src
    assert not any(c[0].startswith(("app/", "llm/")) for c in copies)
    users = [args for keyword, args in monitor if keyword == "USER"]
    assert users and users[-1].split(":")[0] not in ("root", "0")
    assert not any(keyword == "HEALTHCHECK" for keyword, _ in monitor)
    for path in ("data/protocols", "data/reports/unsw-nb15-dataset-v2/split_manifest.json", "ml/registry/models.v1.json"):
        assert (ROOT / path).exists(), path
    # Thư mục mount volume có owner soc trong stage chung (volume mới tạo nhận quyền ghi).
    base = " ".join(args for keyword, args in stages["pybase"] if keyword == "RUN")
    for path in ("/data", "/app/artifacts", "/monitor-status"):
        assert path in base


def test_dockerignore_monitor_exceptions_are_minimal():
    entries = [line.strip() for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
               if line.strip() and not line.startswith("#")]
    assert "evaluation/reports" in entries and "evaluation/fixtures" in entries
    exceptions = [e[1:] for e in entries if e.startswith("!evaluation/")]
    assert exceptions, "cần ngoại lệ cho file ngưỡng monitor"
    for path in exceptions:
        assert path.startswith("evaluation/reports/") and path.endswith(".json"), path
        assert "*" not in path and "ground_truth" not in path, path
        assert entries.index("!" + path) > entries.index("evaluation/reports")


def test_server_env_example_lists_llm_provider_vars_without_values():
    text = (ROOT / "deployment" / "server.env.example").read_text(encoding="utf-8")
    for key in ("LLM_PROVIDER", "OPENROUTER_API_KEY", "OPENROUTER_MODEL"):
        lines = [line for line in text.splitlines() if re.match(rf"#?\s*{key}=", line)]
        assert lines == [f"# {key}="], key


def _readme_quickstart():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    start = text.index("## Chạy nhanh bằng Docker")
    return text[start:text.index("\n## ", start + 1)]


def test_readme_quickstart_commands_and_env_table():
    section = _readme_quickstart()
    for needle in ("--env-file .env up -d --build", "--profile monitoring up -d --build",
                   "deployment/monitoring/secrets/reader_token", "SOC_MONITOR_RUN_ID",
                   "brief_llm_configured=false", "gemini_then_openrouter", "RUNBOOK mục 7"):
        assert needle in section, needle
    # Mọi biến compose thế từ env file/shell đều có trong bảng (cột đầu của mỗi dòng bảng).
    first_cells = " ".join(re.findall(r"^\| ([^|]+) \|", section, flags=re.M))
    table = set(re.findall(r"`([A-Z0-9_]+)`", first_cells))
    code = "\n".join(line for line in COMPOSE.read_text(encoding="utf-8").splitlines()
                     if not line.strip().startswith("#"))
    interpolated = set(re.findall(r"\$\{([A-Z0-9_]+)[:-]", code))
    missing = interpolated - table - {"GRAFANA_ADMIN_USER"}  # user Grafana mặc định admin, RUNBOOK mục 8
    assert not missing, sorted(missing)


def _replay_cli_options():
    source = (ROOT / "simulator" / "http_replay.py").read_text(encoding="utf-8")
    options = dict(re.findall(r'add_argument\("(--[\w-]+)"([^)]*)\)', source))
    return options, {name for name, rest in options.items() if "required=True" in rest}


def test_readme_simulator_commands_use_real_cli_options():
    """Mọi lệnh simulator.http_replay trong README chỉ dùng tham số có thật và đủ tham số bắt buộc."""
    options, required = _replay_cli_options()
    text = (ROOT / "README.md").read_text(encoding="utf-8").replace("\\\n", " ")
    commands = [line for line in text.splitlines() if "-m simulator.http_replay" in line]
    assert len(commands) >= 2
    for command in commands:
        used = set(re.findall(r"(?<!\S)(--[a-z][\w-]*)", command))
        assert used <= set(options), used - set(options)
        assert required <= used, required - used


def test_runbook_container_backup_keeps_wal_files():
    """DB WAL: hướng dẫn backup container phải lấy nguyên /data và dùng backup API."""
    text = (ROOT / "deployment" / "RUNBOOK.md").read_text(encoding="utf-8")
    assert 'docker cp "$CID":/data artifacts/soc-data-copy' in text
    assert "deployment/db.sh backup artifacts/soc-data-copy/soc_app.db" in text
    assert "rm -f /data/soc_app.db-wal /data/soc_app.db-shm" in text
    assert "bản sao file DB lấy" not in text
