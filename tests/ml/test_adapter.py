import unittest
import sys
import os

# Thêm thư mục gốc vào đường dẫn để Python hiểu được module 'ml'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../../')))

from ml.adapter import PredictionAdapter

class TestPredictionAdapter(unittest.TestCase):
    def setUp(self):
        # Khởi tạo adapter trước mỗi test
        self.adapter = PredictionAdapter()
        # Tạo một event giả lập (mock event) giống Component A gửi tới
        self.sample_event = {
            "run_id": "test_run_123",
            "event_id": "evt_999",
            "schema_version": "1.0.0",
            "features": {"sbytes": 500, "dbytes": 1000} # Vài feature giả
        }

    def test_predict_returns_correct_contract(self):
        """Kiểm tra đầu ra của predict có khớp 100% với Prediction v1 Contract không."""
        result = self.adapter.predict(self.sample_event)
        
        # Kiểm tra các trường bắt buộc phải tồn tại
        expected_keys = [
            "run_id", "event_id", "status", "binary_prediction", 
            "score", "score_type", "model_version", 
            "preprocessing_version", "feature_schema_version", "error_code"
        ]
        for key in expected_keys:
            self.assertIn(key, result, f"Thiếu trường bắt buộc: {key}")
            
        # Kiểm tra giá trị của một số trường quan trọng
        self.assertEqual(result["run_id"], "test_run_123")
        self.assertEqual(result["event_id"], "evt_999")
        self.assertEqual(result["status"], "success")
        self.assertIn(result["binary_prediction"], [0, 1], "binary_prediction phải là 0 hoặc 1")
        self.assertTrue(0.0 <= result["score"] <= 1.0, "score phải nằm trong khoảng 0.0 - 1.0")

if __name__ == '__main__':
    unittest.main()