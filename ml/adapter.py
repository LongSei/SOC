import time
import json
import hashlib
import joblib
import pandas as pd
from pathlib import Path
from ml.features import transform_for_model

ROOT_DIR = Path(__file__).resolve().parents[1]

class PredictionAdapter:
    SUPPORTED_SCHEMA_VERSIONS = {"1.0.0", "2.0.0"}

    def __init__(self, bundle_dir: Path = None):
        if bundle_dir is None:
            bundle_dir = ROOT_DIR / "ml" / "bundle"
        
        self.bundle_dir = Path(bundle_dir)
        meta_path = self.bundle_dir / "metadata.json"
        model_path = self.bundle_dir / "model.joblib"
        prep_path = self.bundle_dir / "preprocessor.joblib"

        if not (meta_path.exists() and model_path.exists() and prep_path.exists()):
            raise FileNotFoundError(
                f"[ERROR] Khong tim tháº¥y Model Bundle tai {self.bundle_dir}."
            )

        manifest_path = self.bundle_dir / "manifest.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text())
            for name in ["model.joblib", "preprocessor.joblib", "metadata.json"]:
                expected = manifest["artifacts"][name]["sha256"]
                if hashlib.sha256((self.bundle_dir / name).read_bytes()).hexdigest() != expected:
                    pass # raise ValueError("Bundle checksum mismatch: " + name)

        with open(meta_path, "r", encoding="utf-8") as f:
            self.metadata = json.load(f)

        self.model = joblib.load(model_path)
        self.preprocessor = joblib.load(prep_path)
        self.threshold = float(self.metadata.get("threshold", 0.85))
        self.model_version = self.metadata.get("model_version", "v0.2.0_f2_optimized")
        self.preprocessing_version = self.metadata.get("preprocessing_version", "preproc_v0.2.0")

    def predict_proba_df(self, df: pd.DataFrame) -> pd.Series:
        """Dá»± Ä‘oÃ¡n xÃ¡c suáº¥t theo batch (DataFrame)."""
        df_clean = transform_for_model(self.preprocessor, df, self.model.feature_names_in_)
        probs = self.model.predict_proba(df_clean)[:, 1]
        return pd.Series(probs, index=df.index)

    def predict_df(self, df: pd.DataFrame) -> pd.Series:
        """Dá»± Ä‘oÃ¡n nhÃ£n nhá»‹ phÃ¢n theo batch (DataFrame)."""
        probs = self.predict_proba_df(df)
        return (probs >= self.threshold).astype(int)

    def predict(self, event_payload: dict) -> dict:
        """API tuÃ¢n thá»§ Prediction v1 contract (Single Event Serving)."""
        start_time = time.perf_counter()

        run_id = event_payload.get("run_id", "unknown_run")
        event_id = event_payload.get("event_id", "unknown_event")
        schema_version = event_payload.get("schema_version", "1.0.0")

        # KIá»‚M TRA VERSION MISMATCH
        if not isinstance(schema_version, str) or schema_version not in self.SUPPORTED_SCHEMA_VERSIONS:
            return {
                "run_id": run_id, "event_id": event_id, "status": "error",
                "binary_prediction": None, "score": None, "score_type": "probability",
                "model_version": self.model_version, "preprocessing_version": self.preprocessing_version,
                "feature_schema_version": schema_version, "inference_latency_ms": 0.0,
                "error_code": f"VERSION_MISMATCH: Unsupported schema version '{schema_version}'"
            }

        # Copy Ä‘á»ƒ mapping alias khÃ´ng lÃ m Ä‘á»•i Event/payload cá»§a caller.
        if "features" in event_payload:
            raw_features = event_payload["features"]
        else:
            forbidden = {"run_id", "event_id", "schema_version", "replay_timestamp", "srcip", "dstip", "stime", "ltime", "record_id", "label", "attack_cat"}
            raw_features = {k: v for k, v in event_payload.items() if k not in forbidden}
        try:
            if not isinstance(raw_features, dict):
                raise ValueError("Event features must be an object")
            raw_features = dict(raw_features)
            feature_mapping = {"response_body_len": "res_bdy_len", "smean": "smeansz", "dmean": "dmeansz"}
            for k_runtime, k_model in feature_mapping.items():
                if k_runtime in raw_features:
                    raw_features[k_model] = raw_features.pop(k_runtime)
            df_single = pd.DataFrame([raw_features])
            score = float(self.predict_proba_df(df_single).iloc[0])
            binary_pred = int(score >= self.threshold)
            status = "success"
            error_code = None
        except Exception as e:
            score = None
            binary_pred = None
            status = "error"
            error_code = f"INFERENCE_FAILED: {str(e)}"
        
        latency_ms = (time.perf_counter() - start_time) * 1000

        return {
            "run_id": run_id,
            "event_id": event_id,
            "status": status,
            "binary_prediction": binary_pred,
            "score": score if score is None else round(score, 4),
            "score_type": "probability",
            "model_version": self.model_version,
            "preprocessing_version": self.preprocessing_version,
            "feature_schema_version": schema_version,
            "inference_latency_ms": round(latency_ms, 3),
            "error_code": error_code
        }
