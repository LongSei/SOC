import unittest
from pydantic import ValidationError
from app.backend.models.contracts import PredictionResult

class TestPredictionContracts(unittest.TestCase):
    def test_prediction_result_success_valid(self):
        data = PredictionResult(
            run_id="run1", event_id="evt1", status="success",
            binary_prediction=1, score=0.95,
            model_version="v0.1.0", preprocessing_version="p1"
        )
        self.assertEqual(data.status, "success")
        self.assertEqual(data.score, 0.95)

    def test_prediction_result_error_valid(self):
        data = PredictionResult(
            run_id="run1", event_id="evt1", status="error",
            error_code="INFERENCE_FAILED",
            model_version="v0.1.0", preprocessing_version="p1"
        )
        self.assertEqual(data.status, "error")
        self.assertEqual(data.error_code, "INFERENCE_FAILED")

    def test_prediction_result_success_missing_score(self):
        with self.assertRaises(ValidationError) as context:
            PredictionResult(
                run_id="run1", event_id="evt1", status="success",
                model_version="v0.1.0", preprocessing_version="p1"
            )
        self.assertIn("must include 'score' and 'binary_prediction'", str(context.exception))

    def test_prediction_result_error_with_score(self):
        with self.assertRaises(ValidationError) as context:
            PredictionResult(
                run_id="run1", event_id="evt1", status="error",
                binary_prediction=0, score=0.1, error_code=None,
                model_version="v0.1.0", preprocessing_version="p1"
            )
        self.assertIn("must not include 'score'", str(context.exception))
        
    def test_prediction_result_error_missing_error_code(self):
        with self.assertRaises(ValidationError) as context:
            PredictionResult(
                run_id="run1", event_id="evt1", status="error",
                model_version="v0.1.0", preprocessing_version="p1"
            )
        self.assertIn("must include an 'error_code'", str(context.exception))

if __name__ == '__main__':
    unittest.main()
