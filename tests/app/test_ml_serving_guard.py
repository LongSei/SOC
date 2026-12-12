"""Review #165: cặp (bundle, ngưỡng) phải khớp registry trước khi /ready 200.

A. Bundle cũ ml/bundle + override t_R DEC04 -> /ready 503, event Unscored (không chấm âm thầm).
B. Bundle DEC04 + override rỗng -> /ready 503 THRESHOLD_NOT_CONFIGURED.
C. Cấu hình DEC04 đúng -> 200; rollback ml/bundle bằng cách bỏ cả hai override -> 200.

Nạp bundle thật đã commit (chỉ inference, không train).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.application import create_app
from app.backend.core.database import init_db
from app.backend.services import ml_adapter as ml_adapter_module
from app.backend.services import ml_serving_guard as guard

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "ml" / "registry" / "models.v1.json"
FIXTURE_DIR = ROOT / "data" / "fixtures" / "unsw-v2-development" / "runtime"
TOKENS = {"reader": "reader-token-0123456789", "ingest": "ingest-token-0123456789"}


def _registry_entry(stage):
    rows = [m for m in json.loads(REGISTRY.read_text(encoding="utf-8"))["models"] if m["stage"] == stage]
    assert len(rows) == 1
    return rows[0]


def _rollback_entry():
    """Đích rollback: entry ``rollback_target: true`` (protocol model-promotion v2), không có thì shadow duy nhất.

    Registry có thể có thêm candidate shadow (V3, #209); rollback vẫn là bundle cũ ml/bundle.
    """
    models = json.loads(REGISTRY.read_text(encoding="utf-8"))["models"]
    rows = [m for m in models if m.get("rollback_target") is True] or [m for m in models if m["stage"] == "shadow"]
    assert len(rows) == 1 and rows[0]["stage"] == "shadow"
    return rows[0]


PRODUCTION = _registry_entry("production")
SHADOW = _rollback_entry()


def bearer(role):
    return {"Authorization": f"Bearer {TOKENS[role]}"}


@pytest.fixture
def bundle_app(tmp_path, override_settings, monkeypatch):
    for entry in (PRODUCTION, SHADOW):
        if not (ROOT / entry["bundle_dir"] / "model.joblib").exists():
            pytest.skip("bundle B không có trong checkout")
    db = tmp_path / "guard.sqlite"
    override_settings(database_url=f"sqlite:///{db}", auth_mode="keys", api_key="", ingest_api_key="",
                      worker_api_key="", auth_tokens=",".join(f"{r}:{r}-user:{t}" for r, t in TOKENS.items()),
                      ml_adapter="bundle", policy_mode="binary-review", auto_dispatch_brief=False,
                      ml_registry_path="ml/registry/models.v1.json")
    init_db(str(db))
    monkeypatch.setattr(ml_adapter_module, "_bundle_adapter", None)

    def configure(bundle_dir, threshold_override):
        override_settings(ml_bundle_dir=bundle_dir, ml_threshold_override=threshold_override)
        monkeypatch.setattr(ml_adapter_module, "_bundle_adapter", None)

    return configure


def _ready(client):
    res = client.get("/ready")
    return res.status_code, res.json()


def _first_fixture_event():
    with (FIXTURE_DIR / "replay.jsonl").open(encoding="utf-8") as fh:
        return json.loads(fh.readline())


def test_old_bundle_with_dec04_override_is_not_ready_and_unscored(bundle_app, override_settings, caplog):
    bundle_app(SHADOW["bundle_dir"], repr(float(PRODUCTION["threshold"])))
    override_settings(event_schema_path=str(FIXTURE_DIR / "event.schema.json"))
    with TestClient(create_app()) as c:
        code, body = _ready(c)
        assert code == 503 and body["checks"]["ml_adapter_loaded"] is False
        assert body["reasons"] == {"ml_adapter_loaded": guard.OVERRIDE_REGISTRY_MISMATCH}
        assert SHADOW["bundle_dir"] not in json.dumps(body) and SHADOW["model_version"] not in json.dumps(body)

        status = c.get("/api/v1/status", headers=bearer("reader")).json()
        serving = status["ml_serving"]
        assert serving["ok"] is False and serving["code"] == guard.OVERRIDE_REGISTRY_MISMATCH
        assert serving["model_version"] == SHADOW["model_version"]
        assert serving["registry_entries_for_threshold"] == [PRODUCTION["model_version"]]

        # Không chấm âm thầm bằng ngưỡng của model khác: event thành Unscored, alert vẫn ghi.
        res = c.post("/api/v1/events", json=_first_fixture_event(), headers=bearer("ingest"))
        assert res.status_code == 201 and res.json()["outcome"] == "Unscored"
    assert any(guard.OVERRIDE_REGISTRY_MISMATCH in r.getMessage() for r in caplog.records)


def test_dec04_bundle_with_empty_override_is_not_ready(bundle_app):
    bundle_app(PRODUCTION["bundle_dir"], "")
    with TestClient(create_app()) as c:
        code, body = _ready(c)
    assert code == 503 and body["checks"]["ml_adapter_loaded"] is False
    assert body["reasons"] == {"ml_adapter_loaded": guard.THRESHOLD_NOT_CONFIGURED}


def test_dec04_bundle_with_registry_threshold_is_ready(bundle_app):
    bundle_app(PRODUCTION["bundle_dir"], "0.617296224162088")
    with TestClient(create_app()) as c:
        code, body = _ready(c)
        status = c.get("/api/v1/status", headers=bearer("reader")).json()
    assert code == 200 and all(body["checks"].values()) and "reasons" not in body
    assert status["model_version"] == PRODUCTION["model_version"]
    assert status["ml_serving"]["ok"] is True and status["ml_serving"]["registry_stage"] == "production"
    assert status["ml_serving"]["threshold"] == pytest.approx(PRODUCTION["threshold"], abs=0)


def test_shadow_bundle_with_explicit_own_threshold_is_not_ready(bundle_app):
    # Shadow chỉ được rollback theo runbook khi bỏ cả hai override; không được ép threshold tường minh.
    bundle_app(SHADOW["bundle_dir"], "0.85")
    with TestClient(create_app()) as c:
        code, body = _ready(c)
        status = c.get("/api/v1/status", headers=bearer("reader")).json()
    assert code == 503
    assert body["reasons"] == {"ml_adapter_loaded": guard.MODEL_NOT_PRODUCTION}
    assert status["ml_serving"]["ok"] is False
    assert status["ml_serving"]["code"] == guard.MODEL_NOT_PRODUCTION
    assert status["ml_serving"]["registry_stage"] == "shadow"


@pytest.mark.parametrize("override", [""])
def test_rollback_old_bundle_with_its_threshold_is_ready(bundle_app, override):
    bundle_app(SHADOW["bundle_dir"], override)
    with TestClient(create_app()) as c:
        code, body = _ready(c)
        status = c.get("/api/v1/status", headers=bearer("reader")).json()
        metrics = c.get("/metrics", headers=bearer("reader")).text
    assert code == 200 and all(body["checks"].values())
    assert status["model_version"] == SHADOW["model_version"]
    assert status["ml_serving"]["ok"] is True
    assert status["ml_serving"]["threshold"] == pytest.approx(0.85, abs=1e-9)
    assert f'model_version="{SHADOW["model_version"]}"' in metrics


def test_override_without_readable_registry_fails_closed(bundle_app, override_settings, tmp_path):
    bundle_app(PRODUCTION["bundle_dir"], "0.617296224162088")
    override_settings(ml_registry_path=str(tmp_path / "missing.json"))
    with TestClient(create_app()) as c:
        code, body = _ready(c)
    assert code == 503 and body["reasons"] == {"ml_adapter_loaded": guard.OVERRIDE_REGISTRY_UNAVAILABLE}


# ---- Luật guard trên adapter giả (không nạp model) ----
class FakeAdapter:
    def __init__(self, bundle_dir, model_version, threshold):
        self.bundle_dir, self.model_version, self.threshold = bundle_dir, model_version, threshold


def _fake_registry(tmp_path, manifest_sha):
    path = tmp_path / "models.v1.json"
    path.write_text(json.dumps({"models": [
        {"model_version": "m-prod", "stage": "production", "threshold": 0.6, "manifest_sha256": manifest_sha},
        {"model_version": "m-exp", "stage": "experiment", "threshold": None, "manifest_sha256": None},
    ]}), encoding="utf-8")
    return path


def test_guard_requires_matching_manifest_sha(tmp_path):
    import hashlib

    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "manifest.json").write_text('{"model_version": "m-prod"}', encoding="utf-8")
    sha = hashlib.sha256((bundle / "manifest.json").read_bytes()).hexdigest()

    ok = guard.check_serving(FakeAdapter(bundle, "m-prod", 0.6), 0.6, _fake_registry(tmp_path, sha))
    assert ok.ok and ok.detail["registry_model_version"] == "m-prod"
    # Cùng model_version nhưng bundle khác byte (manifest khác sha) -> không được phục vụ.
    bad_sha = guard.check_serving(FakeAdapter(bundle, "m-prod", 0.6), 0.6, _fake_registry(tmp_path, "0" * 64))
    assert not bad_sha.ok and bad_sha.code == guard.OVERRIDE_REGISTRY_MISMATCH
    # Ngưỡng không thuộc mục registry nào.
    other = guard.check_serving(FakeAdapter(bundle, "m-prod", 0.7), 0.7, _fake_registry(tmp_path, sha))
    assert not other.ok and other.detail["registry_entries_for_threshold"] == []
    # Không override: ngưỡng của bundle, không cần registry.
    own = guard.check_serving(FakeAdapter(bundle, "m-x", 0.85), None, tmp_path / "missing.json")
    assert own.ok
    assert guard.check_serving(FakeAdapter(bundle, "m-x", None), None, tmp_path / "missing.json").code == \
        guard.THRESHOLD_NOT_CONFIGURED


@pytest.mark.parametrize("invalid_sha", ["<missing>", None, "", "not-a-sha256"])
def test_guard_rejects_registry_entry_without_valid_manifest_sha(tmp_path, invalid_sha):
    import hashlib

    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "manifest.json").write_text('{"model_version": "m-prod"}', encoding="utf-8")
    sha = hashlib.sha256((bundle / "manifest.json").read_bytes()).hexdigest()
    registry = _fake_registry(tmp_path, sha)
    data = json.loads(registry.read_text(encoding="utf-8"))
    production = next(row for row in data["models"] if row["model_version"] == "m-prod")
    if invalid_sha == "<missing>":
        production.pop("manifest_sha256")
    else:
        production["manifest_sha256"] = invalid_sha
    registry.write_text(json.dumps(data), encoding="utf-8")

    result = guard.check_serving(FakeAdapter(bundle, "m-prod", 0.6), 0.6, registry)
    assert not result.ok
    assert result.code == guard.OVERRIDE_REGISTRY_MISMATCH

def test_injected_adapter_skips_registry_check():
    wrapped = ml_adapter_module.BundlePredictionAdapter(adapter=FakeAdapter(None, "m", 0.5))
    assert wrapped.serving_check.ok
