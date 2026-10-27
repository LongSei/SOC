import json
import joblib
import pandas as pd
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]

class PredictionAdapter:
    def __init__(self, bundle_dir: Path = None):
        if bundle_dir is None:
            bundle_dir = ROOT_DIR / "ml" / "bundle"
        
        self.bundle_dir = Path(bundle_dir)
        meta_path = self.bundle_dir / "metadata.json"
        model_path = self.bundle_dir / "model.joblib"
        prep_path = self.bundle_dir / "preprocessor.joblib"

        # Khong dung mock fallback: Bắt buộc dừng nếu thiếu Model Bundle thật
        if not (meta_path.exists() and model_path.exists() and prep_path.exists()):
            raise FileNotFoundError(
                f"[ERROR] Khong tim thấy Model Bundle tai {self.bundle_dir}. "
                "Quy định SOC: Bat buoc dung mo hinh that duoc huan luyen tu UNSW-NB15 v2!"
            )

        with open(meta_path, "r", encoding="utf-8") as f:
            self.metadata = json.load(f)

        self.model = joblib.load(model_path)
        self.preprocessor = joblib.load(prep_path)
        self.threshold = float(self.metadata.get("threshold", 0.5))
        self.model_version = self.metadata.get("model_version", "v0.2.0")
        self.preprocessing_version = self.metadata.get("preprocessing_version", "preproc_v0.2.0")

    def predict_proba_df(self, df: pd.DataFrame) -> pd.Series:
        """Dự đoán xác suất cho DataFrame."""
        df_clean = self.preprocessor.transform(df)
        for col in df_clean.select_dtypes(include=['object', 'category']).columns:
            df_clean[col] = df_clean[col].astype('category')
        probs = self.model.predict_proba(df_clean)[:, 1]
        return pd.Series(probs, index=df.index)

    def predict_df(self, df: pd.DataFrame) -> pd.Series:
        """Dự đoán nhãn nhị phân (0/1) dựa theo threshold tối ưu F2."""
        probs = self.predict_proba_df(df)
        return (probs >= self.threshold).astype(int)

    def predict(self, event_payload: dict) -> dict:
        """API tuân thủ Prediction v1 contract cho 1 mẫu payload."""
        run_id = event_payload.get("run_id", "unknown_run")
        event_id = event_payload.get("event_id", "unknown_event")
        schema_version = event_payload.get("schema_version", "1.0.0")

        # Trích xuất các trường feature ngoại trừ metadata
        forbidden = {"run_id", "event_id", "schema_version", "srcip", "dstip", "stime", "ltime", "record_id", "label", "attack_cat"}
        features = {k: v for k, v in event_payload.items() if k not in forbidden}
        
        df_single = pd.DataFrame([features])
        score = float(self.predict_proba_df(df_single).iloc[0])
        binary_pred = int(score >= self.threshold)

        return {
            "run_id": run_id,
            "event_id": event_id,
            "status": "success",
            "binary_prediction": binary_pred,
            "score": round(score, 4),
            "score_type": "probability",
            "model_version": self.model_version,
            "preprocessing_version": self.preprocessing_version,
            "feature_schema_version": schema_version,
            "error_code": None
        }