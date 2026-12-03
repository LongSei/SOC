from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import joblib
import pandas as pd

from ml.features import transform_for_model
from ml.schema import feature_schema_sha256


ROOT_DIR = Path(__file__).resolve().parents[1]


class PredictionAdapter:
    def __init__(self, bundle_dir: Path = None, *, threshold_override=None):
        if bundle_dir is None:
            bundle_dir = ROOT_DIR / "ml" / "bundle"

        self.bundle_dir = Path(bundle_dir)
        meta_path = self.bundle_dir / "metadata.json"
        model_path = self.bundle_dir / "model.joblib"
        prep_path = self.bundle_dir / "preprocessor.joblib"
        manifest_path = self.bundle_dir / "manifest.json"

        required = (meta_path, model_path, prep_path)
        missing_files = [str(path.name) for path in required if not path.is_file()]
        if missing_files:
            raise FileNotFoundError(
                "Missing bundle files: " + ", ".join(missing_files)
            )

        self.manifest = {}
        if manifest_path.is_file():
            self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

            for name, details in self.manifest.get("artifacts", {}).items():
                artifact_path = self.bundle_dir / name
                if not artifact_path.is_file():
                    raise FileNotFoundError("Missing bundle artifact: " + name)

                expected = details.get("sha256")
                if expected:
                    actual = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
                    if actual != expected:
                        raise ValueError("Bundle checksum mismatch: " + name)

        self.metadata = json.loads(meta_path.read_text(encoding="utf-8"))

        for key in ("model_version", "preprocessing_version"):
            manifest_value = self.manifest.get(key)
            metadata_value = self.metadata.get(key)
            if (
                manifest_value is not None
                and metadata_value is not None
                and manifest_value != metadata_value
            ):
                raise ValueError("Bundle metadata mismatch: " + key)

        self.model = joblib.load(model_path)
        self.preprocessor = joblib.load(prep_path)

        actual_model_columns = getattr(self.model, "feature_names_in_", None)
        if actual_model_columns is not None:
            actual_model_columns = list(actual_model_columns)

        self.model_feature_columns = list(
            self.manifest.get("model_feature_columns")
            or actual_model_columns
            or []
        )
        if not self.model_feature_columns:
            raise ValueError("Bundle has no model feature schema")

        if (
            actual_model_columns is not None
            and actual_model_columns != self.model_feature_columns
        ):
            raise ValueError("Model feature columns do not match bundle manifest")

        declared_event_columns = self.manifest.get("event_feature_columns")
        self.strict_event_schema = declared_event_columns is not None

        if declared_event_columns is not None:
            self.event_feature_columns = list(declared_event_columns)
        else:
            fitted_columns = getattr(self.preprocessor, "feature_columns", None)
            self.event_feature_columns = list(
                fitted_columns or self.model_feature_columns
            )

        if len(self.model_feature_columns) != len(set(self.model_feature_columns)):
            raise ValueError("Duplicate model feature columns in bundle")
        if len(self.event_feature_columns) != len(set(self.event_feature_columns)):
            raise ValueError("Duplicate event feature columns in bundle")

        if self.manifest.get("model_feature_count") not in (
            None, len(self.model_feature_columns)
        ):
            raise ValueError("Model feature count does not match manifest")

        if self.manifest.get("event_feature_count") not in (
            None, len(self.event_feature_columns)
        ):
            raise ValueError("Event feature count does not match manifest")

        fitted_columns = getattr(self.preprocessor, "feature_columns", None)
        if (
            fitted_columns
            and list(fitted_columns) != self.event_feature_columns
        ):
            raise ValueError("Preprocessor input schema does not match manifest")

        # Verify schema hash for the new versioned bundle.
        compatibility = self.manifest.get("compatibility", {})
        expected_schema_hash = compatibility.get("model_feature_schema_sha256")
        if expected_schema_hash:
            actual_schema_hash = feature_schema_sha256(
                self.event_feature_columns,
                self.model_feature_columns,
            )
            if actual_schema_hash != expected_schema_hash:
                raise ValueError("Bundle feature schema checksum mismatch")

        self.model_version = self.metadata.get(
            "model_version", self.manifest.get("model_version", "legacy-unknown")
        )
        self.preprocessing_version = self.metadata.get(
            "preprocessing_version",
            self.manifest.get("preprocessing_version", "legacy-unknown"),
        )
        self.event_schema_version = (
            self.manifest.get("event_schema_version")
            or self.metadata.get("event_schema_version")
            or "1.0.0"
        )
        dataset_version = (
            self.manifest.get("dataset_version")
            or self.metadata.get("dataset_version")
        )

        if len(self.event_feature_columns) == 43 and len(self.model_feature_columns) == 43:
            derived_schema_version = (
                f"unsw-nb15-v{dataset_version}-43f"
                if dataset_version
                else "unsw-nb15-43f"
            )
        else:
            derived_schema_version = f"legacy-{len(self.model_feature_columns)}f"

        self.feature_schema_version = (
            self.manifest.get("feature_schema_version")
            or self.metadata.get("feature_schema_version")
            or derived_schema_version
        )
        self.aliases = self.manifest.get("aliases", {})

        self.score_type = (
            self.metadata.get("score_type")
            or self.manifest.get("score_type")
            or "uncalibrated_predict_proba"
        )

        if threshold_override is not None:
            if (
                isinstance(threshold_override, bool)
                or not isinstance(threshold_override, (int, float))
                or not 0.0 <= float(threshold_override) <= 1.0
            ):
                raise ValueError("threshold_override must be a number in [0, 1]")
            self.threshold = float(threshold_override)
            self.threshold_source = "diagnostic_override"
        else:
            saved_threshold = self.metadata.get("threshold")
            self.threshold = (
                None if saved_threshold is None else float(saved_threshold)
            )
            self.threshold_source = (
                "bundle_metadata" if self.threshold is not None else "not_configured"
            )

    def predict_proba_df(self, df: pd.DataFrame) -> pd.Series:
        clean = transform_for_model(
            self.preprocessor,
            df,
            self.model_feature_columns,
        )
        class_values = list(self.model.classes_)
        if 1 not in class_values:
            raise ValueError("Model does not contain positive class 1")

        positive_index = class_values.index(1)
        probabilities = self.model.predict_proba(clean)[:, positive_index]

        return pd.Series(probabilities, index=df.index, dtype=float)

    def predict_df(self, df: pd.DataFrame) -> pd.Series:
        if self.threshold is None:
            raise RuntimeError("THRESHOLD_NOT_CONFIGURED")
        scores = self.predict_proba_df(df)
        return (scores >= self.threshold).astype(int)

    def _error_result(self, event_payload, error_code, started):
        return {
            "run_id": event_payload.get("run_id", "unknown_run"),
            "event_id": event_payload.get("event_id", "unknown_event"),
            "status": "error",
            "binary_prediction": None,
            "score": None,
            "score_type": self.score_type,
            "model_version": self.model_version,
            "preprocessing_version": self.preprocessing_version,
            "feature_schema_version": self.feature_schema_version,
            "error_code": error_code,
            "inference_latency_ms": round(
                (time.perf_counter() - started) * 1000, 3
            ),
        }

    def predict(self, event_payload: dict) -> dict:
        started = time.perf_counter()

        if not isinstance(event_payload, dict):
            return self._error_result({}, "INFERENCE_FAILED", started)

        schema_version = event_payload.get("schema_version", "1.0.0")
        if (
            not isinstance(schema_version, str)
            or schema_version != self.event_schema_version
        ):
            return self._error_result(
                event_payload, "VERSION_MISMATCH", started
            )

        # Bundle mới chưa có threshold production khi DEC04 còn mở.
        # Chỉ cho phép serving chẩn đoán khi caller truyền override tường minh.
        if self.threshold is None:
            return self._error_result(
                event_payload, "THRESHOLD_NOT_CONFIGURED", started
            )

        try:
            if "features" in event_payload:
                raw_features = event_payload["features"]
            else:
                excluded = {
                    "run_id", "event_id", "schema_version",
                    "replay_timestamp", "record_id",
                    "srcip", "dstip", "stime", "ltime",
                    "label", "attack_cat",
                }
                raw_features = {
                    key: value for key, value in event_payload.items()
                    if key not in excluded
                }

            if not isinstance(raw_features, dict):
                raise ValueError("Features must be an object")

            raw_features = dict(raw_features)

            forbidden = {
                "srcip", "dstip", "stime", "ltime",
                "label", "attack_cat", "record_id",
            }
            if forbidden.intersection(raw_features):
                raise ValueError("Runtime features contain forbidden fields")

            for source, target in self.aliases.items():
                if source in raw_features:
                    if target in raw_features:
                        raise ValueError("Both alias and canonical field supplied")
                    raw_features[target] = raw_features.pop(source)

            missing = [
                name for name in self.event_feature_columns
                if name not in raw_features
            ]
            if missing:
                raise ValueError("Missing required event features")

            if self.strict_event_schema:
                unexpected = [
                    name for name in raw_features
                    if name not in self.event_feature_columns
                ]
                if unexpected:
                    raise ValueError("Unexpected event features")

            frame = pd.DataFrame([
                {name: raw_features[name] for name in self.event_feature_columns}
            ])

            score = float(self.predict_proba_df(frame).iloc[0])
            if not 0.0 <= score <= 1.0:
                raise ValueError("Model returned a score outside [0, 1]")

            binary_prediction = int(score >= self.threshold)

            return {
                "run_id": event_payload.get("run_id", "unknown_run"),
                "event_id": event_payload.get("event_id", "unknown_event"),
                "status": "success",
                "binary_prediction": binary_prediction,
                "score": round(score, 4),
                "score_type": self.score_type,
                "model_version": self.model_version,
                "preprocessing_version": self.preprocessing_version,
                "feature_schema_version": self.feature_schema_version,
                "error_code": None,
                "inference_latency_ms": round(
                    (time.perf_counter() - started) * 1000, 3
                ),
            }

        except Exception:
            # Không đưa exception nội bộ/đường dẫn/file/chi tiết dữ liệu ra response.
            return self._error_result(
                event_payload, "INFERENCE_FAILED", started
            )
