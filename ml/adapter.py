import random

class PredictionAdapter:
    def __init__(self):
        # Khai báo version theo yêu cầu của contract
        self.model_version = "mock_v0.1.0"
        self.preprocessing_version = "mock_v0.1.0"

    def predict(self, event_payload):
        """
        Nhận event_payload từ Component A và trả về Prediction dictionary
        tuân thủ đúng contract Prediction v1 trong catalog.yaml.
        """
        # 1. Trích xuất ID và version từ đầu vào để duy trì tính truy xuất (traceability)
        run_id = event_payload.get("run_id", "unknown_run")
        event_id = event_payload.get("event_id", "unknown_event")
        schema_version = event_payload.get("schema_version", "1.0.0")

        # 2. Logic dự đoán giả (Mock Logic)
        # Sinh một số ngẫu nhiên từ 0.0 đến 1.0 làm điểm rủi ro
        score = round(random.uniform(0, 1), 4)
        # Nếu điểm >= 0.5 thì cho là độc hại (1), ngược lại là bình thường (0)
        binary_prediction = 1 if score >= 0.5 else 0

        # 3. Đóng gói kết quả đầu ra đúng chuẩn Prediction v1 Contract
        prediction_result = {
            "run_id": run_id,
            "event_id": event_id,
            "status": "success",
            "binary_prediction": binary_prediction,
            "score": score,
            "score_type": "probability",
            "model_version": self.model_version,
            "preprocessing_version": self.preprocessing_version,
            "feature_schema_version": schema_version,
            "error_code": None
        }

        return prediction_result