"""Test hồi quy cho các sửa theo protocol attack-testbed-fidelity.v1.

Mỗi test phải trượt khi bỏ sửa tương ứng (đã kiểm bằng cách hoàn tác tạm, ghi
trong handoff v1.0.0-A-ns3-fidelity-20261212).
"""
import re
import struct
import tempfile
import unittest
from pathlib import Path

from simulator.attack_testbed.features import build_records

ROOT = Path(__file__).resolve().parents[3]


def _argus_row(**over):
    row = {"stime": "1.0", "ltime": "2.0", "saddr": "10.77.1.3", "sport": "49153",
           "daddr": "10.77.1.1", "dport": "80", "proto": "6", "state": "FIN",
           "dur": "1.0", "sbytes": "500", "dbytes": "800", "sttl": "64", "dttl": "64",
           "sloss": "0", "dloss": "0", "sload": "4000", "dload": "6400", "spkts": "6",
           "dpkts": "8", "swin": "262140", "dwin": "131072", "stcpb": "123",
           "dtcpb": "456", "smeansz": "83", "dmeansz": "100", "sjit": "1.2",
           "djit": "0.9", "sintpkt": "20.0", "dintpkt": "15.0", "tcprtt": "0.002",
           "synack": "0.001", "ackdat": "0.001"}
    row.update(over)
    return row


class TestWindowScale(unittest.TestCase):
    """S1: Argus in cửa sổ đã nhân window scale; UNSW giữ trong [0, 255]."""

    def test_scaled_window_clipped_to_unsw_range(self):
        records, _ = build_records([_argus_row()])
        feats = records[0]["features"]
        self.assertEqual(feats["swin"], 255)
        self.assertEqual(feats["dwin"], 255)

    def test_small_and_missing_window_kept(self):
        records, _ = build_records([_argus_row(swin="70", dwin="")])
        feats = records[0]["features"]
        self.assertEqual(feats["swin"], 70)
        self.assertEqual(feats["dwin"], 0)


class TestServiceJoin(unittest.TestCase):
    """S5: mảnh Zeek muộn (FIN/RST sau khi Zeek đóng kết nối) không có service
    không được ghi đè service của 5-tuple."""

    def test_late_fragment_does_not_erase_service(self):
        conn = [
            {"id.orig_h": "10.77.1.3", "id.orig_p": 49153, "id.resp_h": "10.77.1.1",
             "id.resp_p": 80, "proto": "tcp", "service": "http", "history": "ShADadfF"},
            {"id.orig_h": "10.77.1.3", "id.orig_p": 49153, "id.resp_h": "10.77.1.1",
             "id.resp_p": 80, "proto": "tcp", "history": "F"},
        ]
        records, _ = build_records([_argus_row()], conn)
        self.assertEqual(records[0]["features"]["service"], "http")


class TestSynReuseStat(unittest.TestCase):
    """S3: đếm 5-tuple có hơn một kết nối Zeek bắt đầu bằng SYN."""

    def test_counts_real_reuse_not_late_fragments(self):
        base = {"id.orig_h": "10.77.1.6", "id.orig_p": 50000, "id.resp_h": "10.77.1.2",
                "id.resp_p": 80, "proto": "tcp"}
        conn = [dict(base, history="SRh"), dict(base, history="R"),
                dict(base, **{"id.orig_p": 50001}, history="Sr"),
                dict(base, **{"id.orig_p": 50001}, history="ShR")]
        _, stats = build_records([_argus_row()], conn)
        self.assertEqual(stats["zeek_syn_reuse_tuples"], 1)


def _pcap(packets):
    out = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    for ts, frame in packets:
        out += struct.pack("<IIII", int(ts), int((ts % 1) * 1e6), len(frame), len(frame))
        out += frame
    return out


def _tcp_frame(src, dst, sport, dport, seq, ack, flags, options=b""):
    src_b = bytes(int(x) for x in src.split("."))
    dst_b = bytes(int(x) for x in dst.split("."))
    offset = (20 + len(options)) // 4
    tcp = struct.pack("!HHIIBBHHH", sport, dport, seq, ack, offset << 4, flags,
                      65535, 0, 0) + options
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0, 0, 64, 6, 0,
                     src_b, dst_b)
    eth = b"\x00" * 12 + b"\x08\x00"
    return eth + ip + tcp


def _seq_ack(frame):
    return struct.unpack("!II", frame[14 + 20 + 4:14 + 20 + 12])


class TestIsnRewrite(unittest.TestCase):
    """S2: ns-3 luôn dùng ISN 0; hậu xử lý pcap cộng offset theo hướng, giữ
    nhất quán seq/ack giữa hai chiều."""

    def test_handshake_isn_randomized_and_consistent(self):
        from simulator.attack_testbed.pcap_isn import rewrite_pcap
        a, b = "10.77.1.3", "10.77.1.1"
        sack = bytes([1, 1, 5, 10]) + struct.pack("!II", 1, 101)
        packets = [
            (1.0, _tcp_frame(a, b, 49153, 80, 0, 0, 0x02)),
            (1.1, _tcp_frame(b, a, 80, 49153, 0, 1, 0x12)),
            (1.2, _tcp_frame(a, b, 49153, 80, 1, 1, 0x10, options=sack)),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.pcap"
            dst = Path(tmp) / "out.pcap"
            src.write_bytes(_pcap(packets))
            stats = rewrite_pcap(src, dst, seed=1213)
            data = dst.read_bytes()
        self.assertEqual(stats["tcp_rewritten"], 3)
        frames, pos = [], 24
        while pos < len(data):
            n = struct.unpack("<I", data[pos + 8:pos + 12])[0]
            frames.append(data[pos + 16:pos + 16 + n])
            pos += 16 + n
        syn_seq, _ = _seq_ack(frames[0])
        synack_seq, synack_ack = _seq_ack(frames[1])
        ack_seq, ack_ack = _seq_ack(frames[2])
        self.assertNotIn(syn_seq, (0, 1))
        self.assertNotIn(synack_seq, (0, 1))
        self.assertNotEqual(syn_seq, synack_seq)
        self.assertEqual(synack_ack, (syn_seq + 1) % (1 << 32))
        self.assertEqual(ack_seq, (syn_seq + 1) % (1 << 32))
        self.assertEqual(ack_ack, (synack_seq + 1) % (1 << 32))
        left, right = struct.unpack("!II", frames[2][14 + 20 + 24:14 + 20 + 32])
        self.assertEqual(left, (synack_seq + 1) % (1 << 32))
        self.assertEqual(right, (synack_seq + 101) % (1 << 32))

    def test_deterministic_per_seed(self):
        from simulator.attack_testbed.pcap_isn import direction_offset
        one = direction_offset(1213, "10.77.1.3", 49153, "10.77.1.1", 80)
        self.assertEqual(one, direction_offset(1213, "10.77.1.3", 49153, "10.77.1.1", 80))
        self.assertNotEqual(one, direction_offset(42, "10.77.1.3", 49153, "10.77.1.1", 80))


class TestCsmaDelay(unittest.TestCase):
    """S4: Delay CSMA 2 ms làm kênh bão hòa; mặc định phải là cỡ micro giây."""

    def test_default_delay_not_milliseconds(self):
        source = (ROOT / "simulator/attack_testbed/scenarios/attack_testbed_modeB.cc").read_text()
        self.assertNotIn('TimeValue(MilliSeconds(2))', source)
        match = re.search(r"uint32_t csmaDelayUs = (\d+);", source)
        self.assertIsNotNone(match)
        self.assertLessEqual(int(match.group(1)), 200)
        runner = (ROOT / "simulator/attack_testbed/run_remote.sh").read_text()
        self.assertIn("--csmaDelayUs=$CSMA_DELAY_US", runner)
        self.assertIn("simulator.attack_testbed.pcap_isn", runner)



class TestCtRuleSearch(unittest.TestCase):
    """Bộ đếm trượt của ct_rule_search phải trùng ConnectionCounters ở luật hiện tại."""

    def test_sliding_matches_connection_counters(self):
        from simulator.attack_testbed.features import ConnectionCounters
        from simulator.attack_testbed.fidelity.ct_rule_search import sliding_counts
        recs = [(f"10.0.0.{i % 3}", f"10.0.1.{i % 4}", str(1000 + i % 5), str(80 + i % 2),
                 "http" if i % 2 else "-") for i in range(250)]
        counters = ConnectionCounters(window=100)
        expected = [counters.counts_for(s, d, sp, dp, sv) for s, d, sp, dp, sv in recs]
        self.assertEqual(sliding_counts(recs, 100, True), expected)


if __name__ == "__main__":
    unittest.main()
