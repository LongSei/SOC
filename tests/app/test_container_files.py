"""Kiểm tĩnh file container của backend C (không chạy Docker, xác định)."""
from __future__ import annotations

import re
import shlex
from pathlib import Path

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
    assert any(re.match(r"python:3\.11\.\d+-slim", base) for base in bases), "base Python phải pin patch version"
    assert all(":latest" not in base and ":" in base.split()[0] for base in bases)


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
    assert env["GEMINI_API_KEY"] == ""
    assert env["SOC_BRIEF_WORKER"] == "stub" and env["SOC_ML_ADAPTER"] == "bundle"
    assert env["DATABASE_URL"].startswith("sqlite:////data/")
    known = set(re.findall(r'os\.getenv\(\s*"([A-Z0-9_]+)"',
                           (ROOT / "app/backend/core/config.py").read_text(encoding="utf-8")))
    known |= {"D_RETRIEVAL_CONFIG", "GEMINI_API_KEY"}
    assert set(env) <= known, set(env) - known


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


def test_ci_checks_guard_and_rollback_in_real_container():
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["build-smoke"]["steps"]
    runs = "\n".join(step.get("run", "") for step in steps)
    assert "container_smoke.py blocked" in runs and "THRESHOLD_OVERRIDE_REGISTRY_MISMATCH" in runs
    assert "container_smoke.py model --stage shadow" in runs and "SOC_ML_THRESHOLD_OVERRIDE= " in runs
