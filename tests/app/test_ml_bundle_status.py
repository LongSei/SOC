import json

from app.backend.api.health import _bundle_model_version


def test_bundle_model_version_reads_configured_directory(
    client, override_settings, tmp_path
):
    metadata = {
        "model_version": "test-custom-43-feature-model",
        "preprocessing_version": "test-preprocessing",
    }
    (tmp_path / "metadata.json").write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    override_settings(
        ml_adapter="bundle",
        ml_bundle_dir=str(tmp_path),
    )

    response = client.get("/api/v1/status")
    assert response.status_code == 200
    assert response.json()["model_version"] == "test-custom-43-feature-model"


def test_bundle_model_version_returns_none_when_metadata_missing(
    override_settings, tmp_path
):
    override_settings(
        ml_adapter="bundle",
        ml_bundle_dir=str(tmp_path),
    )

    assert _bundle_model_version() is None
