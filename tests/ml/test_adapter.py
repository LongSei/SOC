import unittest
from copy import deepcopy
from ml.adapter import PredictionAdapter

class TestPredictionAdapter(unittest.TestCase):
    def setUp(self):
        self.adapter = PredictionAdapter()
        self.valid_payload = {
            'run_id': 'run_prod_01', 'event_id': 'evt_999', 'schema_version': '1.0.0',
            'features': {
                'sport': 80, 'dsport': 4433, 'proto': 'tcp', 'state': 'FIN', 'dur': 0.1, 
                'sbytes': 1000, 'dbytes': 2000, 'sttl': 64, 'dttl': 64, 'sloss': 0, 'dloss': 0, 
                'service': 'http', 'sload': 1000.0, 'dload': 2000.0, 'spkts': 5, 'dpkts': 5, 
                'swin': 255, 'dwin': 255, 'stcpb': 12345, 'dtcpb': 67890, 'smean': 64, 'dmean': 64, 
                'trans_depth': 1, 'response_body_len': 0, 'ct_srv_src': 1, 'ct_state_ttl': 1, 
                'ct_dst_ltm': 1, 'ct_src_dport_ltm': 1, 'ct_dst_sport_ltm': 1, 'ct_dst_src_ltm': 1, 
                'is_ftp_login': 0, 'ct_ftp_cmd': 0, 'ct_flw_http_mthd': 1, 'ct_src_ltm': 1, 
                'ct_srv_dst': 1, 'is_sm_ips_ports': 0, 'tcprtt': 0.0, 'synack': 0.0, 'ackdat': 0.0, 
                'is_guest_login': 0
            }
        }

    def test_valid_payload(self):
        res = self.adapter.predict(self.valid_payload)
        self.assertEqual(res['status'], 'success')
        self.assertIsNone(res['error_code'])
        self.assertIn(res['binary_prediction'], [0, 1])
        self.assertTrue(0.0 <= res['score'] <= 1.0)

    def test_missing_mandatory_feature(self):
        del self.valid_payload['features']['dur']
        res = self.adapter.predict(self.valid_payload)
        self.assertEqual(res['status'], 'error')
        self.assertIn('INFERENCE_FAILED', res['error_code'])

    def test_invalid_schema_version(self):
        self.valid_payload['schema_version'] = '9.9.9'
        res = self.adapter.predict(self.valid_payload)
        self.assertEqual(res['status'], 'error')
        self.assertIn('VERSION_MISMATCH', res['error_code'])

    def test_alias_mapping_does_not_change_caller_payload(self):
        before = deepcopy(self.valid_payload)
        self.assertEqual(self.adapter.predict(self.valid_payload)['status'], 'success')
        self.assertEqual(self.valid_payload, before)

    def test_malformed_features_return_error_instead_of_raising(self):
        self.valid_payload['features'] = 'not-an-object'
        res = self.adapter.predict(self.valid_payload)
        self.assertEqual(res['status'], 'error')
        self.assertIsNone(res['score'])
        self.assertIsNone(res['binary_prediction'])

if __name__ == '__main__':
    unittest.main()
