import unittest
from app.backend.services.ml_adapter import BundlePredictionAdapter
from app.backend.models.contracts import PredictionResult, EventInput

class TestMLPredictionAdapter(unittest.TestCase):
    def setUp(self):
        self.adapter = BundlePredictionAdapter()
        # Synthetic canonical UNSW-NB15 v2 fixture: exact 43-feature schema.
        self.valid_features = {
            "sport": 80,
            "dsport": 4433,
            "proto": "tcp",
            "state": "FIN",
            "dur": 0.1,
            "sbytes": 1000,
            "dbytes": 2000,
            "sttl": 64,
            "dttl": 64,
            "sloss": 0,
            "dloss": 0,
            "service": "http",
            "sload": 1000.0,
            "dload": 2000.0,
            "spkts": 5,
            "dpkts": 5,
            "swin": 255,
            "dwin": 255,
            "stcpb": 12345,
            "dtcpb": 67890,
            "smeansz": 64,
            "dmeansz": 64,
            "trans_depth": 1,
            "res_bdy_len": 0,
            "sjit": 0.0,
            "djit": 0.0,
            "sintpkt": 0.0,
            "dintpkt": 0.0,
            "tcprtt": 0.0,
            "synack": 0.0,
            "ackdat": 0.0,
            "is_sm_ips_ports": 0,
            "ct_state_ttl": 1,
            "ct_flw_http_mthd": 1,
            "is_ftp_login": 0,
            "ct_ftp_cmd": 0,
            "ct_srv_src": 1,
            "ct_srv_dst": 1,
            "ct_dst_ltm": 1,
            "ct_src_ltm": 1,
            "ct_src_dport_ltm": 1,
            "ct_dst_sport_ltm": 1,
            "ct_dst_src_ltm": 1,
        }

    def test_fixture_matches_bundle_schema(self):
        expected = set(self.adapter._adapter.event_feature_columns)
        self.assertEqual(set(self.valid_features), expected)
        self.assertEqual(len(self.valid_features), 43)

    def test_predict_success(self):
        result = self.adapter.score_event(EventInput(
            run_id="run_wrapper_01", 
            event_id="evt_wrapper_01", 
            features=self.valid_features
        ))
        self.assertIsInstance(result, PredictionResult)
        self.assertEqual(result.run_id, "run_wrapper_01")
        self.assertEqual(result.event_id, "evt_wrapper_01")
        self.assertEqual(result.status, "success")
        self.assertIsInstance(result.score, float)
        self.assertIn(result.binary_prediction, [0, 1])

    def test_predict_missing_mandatory_feature(self):
        invalid_features = self.valid_features.copy()
        del invalid_features['dur']
        result = self.adapter.score_event(EventInput(
            run_id="run_wrapper_02", 
            event_id="evt_wrapper_02", 
            features=invalid_features
        ))
        self.assertIsInstance(result, PredictionResult)
        self.assertEqual(result.status, "error")
        self.assertIn("INFERENCE_FAILED", result.error_code)

if __name__ == '__main__':
    unittest.main()
