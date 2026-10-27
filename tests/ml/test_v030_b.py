import sys
import time
import pandas as pd
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR))

from ml.adapter import PredictionAdapter
from data.load_dataset import load_split

def test_batch_serving_equivalence():
    """Kiểm tra tính nhất quán giữa Batch prediction và Serving prediction."""
    adapter = PredictionAdapter()
    data_dir = ROOT_DIR / "data" / "processed" / "unsw-dataset-v2"
    
    # Đọc 50 mẫu ngẫu nhiên từ tập validation
    X_val, _, _ = load_split(data_dir, "validation", with_labels=False)
    sample_df = X_val.head(50)

    # 1. Dự đoán theo Batch
    batch_scores = adapter.predict_proba_df(sample_df).tolist()
    batch_preds = adapter.predict_df(sample_df).tolist()

    # 2. Dự đoán theo Serving từng mẫu (Payload)
    serving_scores = []
    serving_preds = []
    for idx, row in sample_df.iterrows():
        payload = row.to_dict()
        payload["event_id"] = f"event_{idx}"
        payload["schema_version"] = "2.0.0"
        
        res = adapter.predict(payload)
        assert res["status"] == "success"
        serving_scores.append(res["score"])
        serving_preds.append(res["binary_prediction"])

    # Đảm bảo độ đồng nhất tuyệt đối giữa Batch và Serving
    for i in range(len(sample_df)):
        assert abs(batch_scores[i] - serving_scores[i]) < 1e-3, f"Mismatch score tại mẫu {i}"
        assert batch_preds[i] == serving_preds[i], f"Mismatch binary_prediction tại mẫu {i}"
    
    print("\n[PASS] Batch vs Serving equivalence test passed 100%!")

def test_version_mismatch_handling():
    """Kiểm tra xử lý lỗi khi version schema không tương thích."""
    adapter = PredictionAdapter()
    invalid_payload = {
        "event_id": "test_err",
        "schema_version": "999.0.0" # Version không tồn tại
    }
    res = adapter.predict(invalid_payload)
    assert res["status"] == "error"
    assert "VERSION_MISMATCH" in res["error_code"]
    print("[PASS] Version mismatch handling test passed!")

def test_inference_latency_benchmark():
    """Đo đạc độ trễ suy luận (Inference Latency)."""
    adapter = PredictionAdapter()
    data_dir = ROOT_DIR / "data" / "processed" / "unsw-dataset-v2"
    X_val, _, _ = load_split(data_dir, "validation", with_labels=False)
    
    single_payload = X_val.iloc[0].to_dict()
    single_payload["schema_version"] = "2.0.0"

    # Warmup
    _ = adapter.predict(single_payload)

    # Benchmark 100 lượt
    latencies = []
    for _ in range(100):
        res = adapter.predict(single_payload)
        latencies.append(res["inference_latency_ms"])

    avg_latency = sum(latencies) / len(latencies)
    print(f"\n[BENCHMARK] Inference Latency trung bình cho 1 Event: {avg_latency:.2f} ms")
    assert avg_latency < 50.0, "Độ trễ xử lý quá cao (> 50ms)"

if __name__ == "__main__":
    test_batch_serving_equivalence()
    test_version_mismatch_handling()
    test_inference_latency_benchmark()