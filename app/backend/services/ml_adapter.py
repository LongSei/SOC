from app.backend.models.contracts import PredictionResult
from ml.adapter import PredictionAdapter

class MLPredictionAdapter:
    def __init__(self):
        # Sử dụng nguyên bản core inference của Component B
        self.base_adapter = PredictionAdapter()

    def predict(self, run_id: str, event_id: str, features: dict) -> PredictionResult:
        # 1. Đóng gói 3 tham số từ C thành payload dictionary cho B
        payload = {
            "run_id": run_id,
            "event_id": event_id,
            "schema_version": "1.0.0",
            "features": features
        }
        
        # 2. Gọi core ML inference
        result_dict = self.base_adapter.predict(payload)
        
        # 3. Ép kiểu dictionary thành Pydantic Object theo đúng Contract
        return PredictionResult(**result_dict)
