"""Unit test bộ trích feature với output Argus/Zeek giả lập nhỏ (tự tạo)."""
import json
import unittest

from simulator.attack_testbed.features import (FEATURE_COLUMNS, build_records,
                                               normalize_port, ConnectionCounters)


ARGUS_ROWS = [
    # http flow (client -> victim :80)
    {"stime": "100.0", "ltime": "101.0", "saddr": "10.77.1.3", "sport": "40000",
     "daddr": "10.77.1.2", "dport": "80", "proto": "tcp", "state": "FIN",
     "dur": "1.0", "sbytes": "500", "dbytes": "800", "sttl": "64", "dttl": "63",
     "sloss": "0", "dloss": "0", "sload": "4000", "dload": "6400", "spkts": "6",
     "dpkts": "8", "swin": "255", "dwin": "255", "stcpb": "123", "dtcpb": "456",
     "smeansz": "83", "dmeansz": "100", "sjit": "1.2", "djit": "0.9",
     "sintpkt": "20.0", "dintpkt": "15.0", "tcprtt": "0.002", "synack": "0.001",
     "ackdat": "0.001"},
    # dns flow (udp)
    {"stime": "102.0", "ltime": "102.1", "saddr": "10.77.1.3", "sport": "5353",
     "daddr": "10.77.1.1", "dport": "53", "proto": "udp", "state": "CON",
     "dur": "0.001", "sbytes": "80", "dbytes": "120", "sttl": "64", "dttl": "63",
     "sloss": "0", "dloss": "0", "sload": "0", "dload": "0", "spkts": "1",
     "dpkts": "1", "swin": "0", "dwin": "0", "stcpb": "0", "dtcpb": "0",
     "smeansz": "80", "dmeansz": "120", "sjit": "0", "djit": "0",
     "sintpkt": "0", "dintpkt": "0", "tcprtt": "0", "synack": "0", "ackdat": "0"},
    # scan flow (attacker -> victim, short, missing some fields -> blank)
    {"stime": "110.0", "ltime": "110.05", "saddr": "10.77.1.6", "sport": "60000",
     "daddr": "10.77.1.2", "dport": "22", "proto": "tcp", "state": "INT",
     "dur": "", "sbytes": "", "dbytes": "0", "sttl": "255", "dttl": "0",
     "sloss": "0", "dloss": "0", "sload": "", "dload": "0", "spkts": "1",
     "dpkts": "0", "swin": "1024", "dwin": "0", "stcpb": "0", "dtcpb": "0",
     "smeansz": "0", "dmeansz": "0", "sjit": "0", "djit": "0", "sintpkt": "0",
     "dintpkt": "0", "tcprtt": "0", "synack": "0", "ackdat": "0"},
]

CONN_ROWS = [
    {"id.orig_h": "10.77.1.3", "id.orig_p": "40000", "id.resp_h": "10.77.1.2",
     "id.resp_p": "80", "proto": "tcp", "service": "http"},
    {"id.orig_h": "10.77.1.3", "id.orig_p": "5353", "id.resp_h": "10.77.1.1",
     "id.resp_p": "53", "proto": "udp", "service": "dns"},
    {"id.orig_h": "10.77.1.6", "id.orig_p": "60000", "id.resp_h": "10.77.1.2",
     "id.resp_p": "22", "proto": "tcp", "service": ""},
]

HTTP_ROWS = [
    {"id.orig_h": "10.77.1.3", "id.orig_p": "40000", "id.resp_h": "10.77.1.2",
     "id.resp_p": "80", "trans_depth": "2", "method": "GET",
     "response_body_len": "700"},
    {"id.orig_h": "10.77.1.3", "id.orig_p": "40000", "id.resp_h": "10.77.1.2",
     "id.resp_p": "80", "trans_depth": "1", "method": "POST",
     "response_body_len": "100"},
]

FTP_ROWS = []


class TestFeatures(unittest.TestCase):
    def test_exact_43_columns(self):
        records, stats = build_records(ARGUS_ROWS, CONN_ROWS, HTTP_ROWS, FTP_ROWS)
        self.assertEqual(stats["record_count"], 3)
        for record in records:
            self.assertEqual(set(record["features"]), set(FEATURE_COLUMNS))

    def test_http_features_joined(self):
        records, _ = build_records(ARGUS_ROWS, CONN_ROWS, HTTP_ROWS, FTP_ROWS)
        http = next(r for r in records if r["join_key"]["dsport"] == 80)
        f = http["features"]
        self.assertEqual(f["service"], "http")
        self.assertEqual(f["trans_depth"], 2)           # max
        self.assertEqual(f["res_bdy_len"], 800)          # sum 700+100
        self.assertEqual(f["ct_flw_http_mthd"], 2)       # GET + POST

    def test_missing_numeric_defaults(self):
        records, _ = build_records(ARGUS_ROWS, CONN_ROWS, HTTP_ROWS, FTP_ROWS)
        scan = next(r for r in records if r["join_key"]["dsport"] == 22)
        f = scan["features"]
        # dur/sbytes/sload trống -> 0 (feature bắt buộc), service '-' giữ nguyên.
        self.assertEqual(f["dur"], 0.0)
        self.assertEqual(f["sbytes"], 0)
        self.assertEqual(f["service"], "-")
        self.assertEqual(f["state"], "INT")
        # Không có http/ftp -> 3 feature nullable là None.
        self.assertIsNone(f["ct_flw_http_mthd"])
        self.assertIsNone(f["is_ftp_login"])
        self.assertIsNone(f["ct_ftp_cmd"])

    def test_ftp_login(self):
        ftp_argus = [{"stime": "200", "ltime": "201", "saddr": "10.77.1.3",
                      "sport": "40001", "daddr": "10.77.1.1", "dport": "21",
                      "proto": "tcp", "state": "FIN", "dur": "1", "sbytes": "10",
                      "dbytes": "10", "sttl": "64", "dttl": "63", "sloss": "0",
                      "dloss": "0", "sload": "0", "dload": "0", "spkts": "2",
                      "dpkts": "2", "swin": "255", "dwin": "255", "stcpb": "1",
                      "dtcpb": "2", "smeansz": "5", "dmeansz": "5", "sjit": "0",
                      "djit": "0", "sintpkt": "0", "dintpkt": "0", "tcprtt": "0",
                      "synack": "0", "ackdat": "0"}]
        conn = [{"id.orig_h": "10.77.1.3", "id.orig_p": "40001",
                 "id.resp_h": "10.77.1.1", "id.resp_p": "21", "proto": "tcp",
                 "service": "ftp"}]
        ftp = [{"id.orig_h": "10.77.1.3", "id.orig_p": "40001",
                "id.resp_h": "10.77.1.1", "id.resp_p": "21", "user": "alice",
                "password": "secret", "command": "USER"},
               {"id.orig_h": "10.77.1.3", "id.orig_p": "40001",
                "id.resp_h": "10.77.1.1", "id.resp_p": "21", "user": "alice",
                "password": "secret", "command": "RETR"}]
        records, _ = build_records(ftp_argus, conn, [], ftp)
        f = records[0]["features"]
        self.assertEqual(f["is_ftp_login"], 1)
        self.assertEqual(f["ct_ftp_cmd"], 2)
        self.assertEqual(f["service"], "ftp")

    def test_ct_state_ttl_lookup(self):
        lookup = {"INT|255|0": 7}
        records, stats = build_records(ARGUS_ROWS, CONN_ROWS, HTTP_ROWS, FTP_ROWS,
                                       ct_state_ttl_lookup=lookup)
        scan = next(r for r in records if r["join_key"]["dsport"] == 22)
        self.assertEqual(scan["features"]["ct_state_ttl"], 7)
        http = next(r for r in records if r["join_key"]["dsport"] == 80)
        # Khóa vắng -> 0 và được đếm là miss.
        self.assertEqual(http["features"]["ct_state_ttl"], 0)
        self.assertGreaterEqual(stats["ct_state_ttl_key_misses"], 1)

    def test_port_sentinels(self):
        self.assertEqual(normalize_port("-"), -1)
        self.assertEqual(normalize_port("0x1f90"), 0x1f90)
        self.assertEqual(normalize_port("99999"), -1)
        self.assertEqual(normalize_port("80"), 80)
        self.assertEqual(normalize_port(""), 0)


class TestConnectionCounters(unittest.TestCase):
    def test_window_counts(self):
        counter = ConnectionCounters(window=100)
        c1 = counter.counts_for("10.77.1.3", "10.77.1.2", "40000", "80", "http")
        self.assertEqual(c1["ct_srv_src"], 1)
        self.assertEqual(c1["ct_dst_ltm"], 1)
        c2 = counter.counts_for("10.77.1.3", "10.77.1.2", "40001", "80", "http")
        # Cùng src + service với bản ghi trước.
        self.assertEqual(c2["ct_srv_src"], 2)
        self.assertEqual(c2["ct_dst_ltm"], 2)
        self.assertEqual(c2["ct_dst_src_ltm"], 2)

    def test_window_limit(self):
        counter = ConnectionCounters(window=2)
        counter.counts_for("a", "x", "1", "2", "s")
        counter.counts_for("a", "x", "1", "2", "s")
        c3 = counter.counts_for("a", "x", "1", "2", "s")
        # Chỉ 2 bản ghi gần nhất trong cửa sổ + hiện tại.
        self.assertEqual(c3["ct_srv_src"], 3)
        self.assertEqual(len(counter.recent), 2)


if __name__ == "__main__":
    unittest.main()


from simulator.attack_testbed import features  # noqa: E402


class TestProtoNormalization(unittest.TestCase):
    """Hồi quy: `ra -nn` in số giao thức; bundle cần tên như UNSW-NB15."""

    def test_numeric_proto_mapped_to_name(self):
        self.assertEqual(features.normalize_proto("6"), "tcp")
        self.assertEqual(features.normalize_proto("17"), "udp")
        self.assertEqual(features.normalize_proto("2054"), "arp")
        self.assertEqual(features.normalize_proto(" TCP "), "tcp")
        self.assertEqual(features.normalize_proto("999"), "999")
