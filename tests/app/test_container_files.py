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
