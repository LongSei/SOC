import os
import json
import tempfile
import unittest
from ml.provenance import generate_training_receipt, calculate_file_hash

class TestTrainingProvenance(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.bundle_dir = self.temp_dir.name
        
        # Tạo mock artifacts để test cơ chế băm file
        self.dummy_model_path = os.path.join(self.bundle_dir, "model.joblib")
        with open(self.dummy_model_path, "wb") as f:
            f.write(b"dummy_model_data")
            
        self.expected_hash = calculate_file_hash(self.dummy_model_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_receipt_generation_structure(self):
        """Test Training Receipt có đủ các trường bắt buộc và hash đúng."""
        dataset_info = {"dataset_name": "Test_DS", "features_count": 39}
        config_info = {"random_seed": 1234}
        eval_info = {"selected_threshold": 0.85}

        receipt = generate_training_receipt(
            "v1.0.0-test", self.bundle_dir, dataset_info, config_info, eval_info
        )
        
        # Xác minh schema
        self.assertIn("model_identification", receipt)
        self.assertIn("environment", receipt)
        self.assertIn("training_configuration", receipt)
        
        # Xác minh giá trị không bị điền giả
        self.assertEqual(receipt["training_configuration"]["random_seed"], 1234)
        
        # Xác minh cơ chế hash artifact
        artifacts = receipt["model_identification"]["artifacts"]
        self.assertEqual(artifacts["model.joblib"]["sha256"], self.expected_hash)
        
        # Xác minh file missing được đánh dấu not_found (không crash)
        self.assertEqual(artifacts["preprocessor.joblib"]["sha256"], "not_found")

    def test_missing_info_handling(self):
        """Test thông tin thiếu không bị tự động điền giả."""
        receipt = generate_training_receipt("v1", self.bundle_dir, {}, {}, {})
        self.assertEqual(receipt["training_configuration"]["random_seed"], "not_recorded")

if __name__ == '__main__':
    unittest.main()