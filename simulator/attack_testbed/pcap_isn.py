"""Hậu xử lý pcap testbed: ngẫu nhiên hóa số thứ tự đầu (ISN) của TCP.

ns-3.42 luôn bắt đầu số thứ tự TCP từ 0 và không có thuộc tính để đổi, nên
stcpb/dtcpb của testbed luôn 0 hoặc 1, trong khi UNSW-NB15 (stack thật) có ISN
ngẫu nhiên phủ 0..2^32. Bước này cộng một offset 32-bit cố định cho mỗi hướng
(srcip, sport, dstip, dport) vào trường seq, và offset của hướng ngược lại vào
trường ack (khi cờ ACK bật) và vào các khối SACK. Offset suy từ seed bằng
SHA-256 nên chạy lại cho cùng kết quả. Không đổi thời gian, kích thước, cờ hay
payload. Checksum TCP được tính lại nếu gói gốc có checksum khác 0 (ns-3 mặc
định không tính checksum, để 0).

Protocol: data/protocols/attack-testbed-fidelity.v1.json, mục S2_stcpb_dtcpb.

    python -m simulator.attack_testbed.pcap_isn --seed 1213 in.pcap out.pcap
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

LINKTYPE_ETHERNET = 1
ETHERTYPE_IPV4 = 0x0800
TCP_FLAG_ACK = 0x10
TCP_OPT_SACK = 5
MOD = 1 << 32


def direction_offset(seed, src, sport, dst, dport):
    """Offset 32-bit cố định cho một hướng của kết nối, suy từ seed."""
    text = f"{seed}|{src}|{sport}|{dst}|{dport}".encode()
    return int.from_bytes(hashlib.sha256(text).digest()[:4], "big")


def _ip_text(raw):
    return ".".join(str(b) for b in raw)


def _checksum(data):
    if len(data) % 2:
        data += b"\x00"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return (~total) & 0xFFFF


def rewrite_tcp(frame, seed, stats):
    """Trả về frame Ethernet đã sửa seq/ack/SACK (bytes). Gói không phải
    IPv4/TCP hoặc bị cắt giữ nguyên."""
    if len(frame) < 14:
        return frame
    ethertype = struct.unpack("!H", frame[12:14])[0]
    if ethertype != ETHERTYPE_IPV4:
        return frame
    ip_start = 14
    if len(frame) < ip_start + 20:
        return frame
    ihl = (frame[ip_start] & 0x0F) * 4
    proto = frame[ip_start + 9]
    total_len = struct.unpack("!H", frame[ip_start + 2:ip_start + 4])[0]
    if proto != 6:
        return frame
    tcp_start = ip_start + ihl
    tcp_end = min(len(frame), ip_start + total_len)
    if tcp_end < tcp_start + 20:
        stats["truncated"] += 1
        return frame
    src = _ip_text(frame[ip_start + 12:ip_start + 16])
    dst = _ip_text(frame[ip_start + 16:ip_start + 20])
    buf = bytearray(frame)
    sport, dport, seq, ack = struct.unpack("!HHII", buf[tcp_start:tcp_start + 12])
    flags = buf[tcp_start + 13]
    data_offset = (buf[tcp_start + 12] >> 4) * 4
    fwd = direction_offset(seed, src, sport, dst, dport)
    rev = direction_offset(seed, dst, dport, src, sport)
    struct.pack_into("!I", buf, tcp_start + 4, (seq + fwd) % MOD)
    if flags & TCP_FLAG_ACK:
        struct.pack_into("!I", buf, tcp_start + 8, (ack + rev) % MOD)
    # Khối SACK báo phạm vi dữ liệu của chiều ngược lại.
    pos = tcp_start + 20
    opt_end = min(tcp_start + data_offset, tcp_end)
    while pos < opt_end:
        kind = buf[pos]
        if kind == 0:
            break
        if kind == 1:
            pos += 1
            continue
        if pos + 1 >= opt_end:
            break
        length = buf[pos + 1]
        if length < 2 or pos + length > opt_end:
            break
        if kind == TCP_OPT_SACK:
            for edge in range(pos + 2, pos + length - 3, 4):
                value = struct.unpack("!I", buf[edge:edge + 4])[0]
                struct.pack_into("!I", buf, edge, (value + rev) % MOD)
            stats["sack_blocks"] += 1
        pos += length
    old_sum = struct.unpack("!H", buf[tcp_start + 16:tcp_start + 18])[0]
    if old_sum != 0 and tcp_end == ip_start + total_len:
        struct.pack_into("!H", buf, tcp_start + 16, 0)
        pseudo = (bytes(buf[ip_start + 12:ip_start + 20]) + b"\x00\x06"
                  + struct.pack("!H", tcp_end - tcp_start))
        struct.pack_into("!H", buf, tcp_start + 16,
                         _checksum(pseudo + bytes(buf[tcp_start:tcp_end])))
        stats["checksum_recomputed"] += 1
    stats["tcp_rewritten"] += 1
    return bytes(buf)


def rewrite_pcap(in_path, out_path, seed):
    data = Path(in_path).read_bytes()
    if len(data) < 24:
        raise ValueError("pcap quá ngắn")
    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        endian = "<"
    elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
        endian = ">"
    else:
        raise ValueError("Không phải pcap cổ điển (pcapng chưa hỗ trợ)")
    linktype = struct.unpack(endian + "I", data[20:24])[0]
    if linktype != LINKTYPE_ETHERNET:
        raise ValueError(f"linktype {linktype} chưa hỗ trợ (cần Ethernet)")
    stats = {"packets": 0, "tcp_rewritten": 0, "sack_blocks": 0,
             "checksum_recomputed": 0, "truncated": 0}
    out = bytearray(data[:24])
    pos = 24
    while pos + 16 <= len(data):
        header = data[pos:pos + 16]
        incl_len = struct.unpack(endian + "I", header[8:12])[0]
        frame = data[pos + 16:pos + 16 + incl_len]
        if len(frame) < incl_len:
            raise ValueError("pcap bị cắt giữa gói")
        new_frame = rewrite_tcp(frame, seed, stats)
        out += header + new_frame
        stats["packets"] += 1
        pos += 16 + incl_len
    Path(out_path).write_bytes(bytes(out))
    return stats


def main(argv=None):
    parser = argparse.ArgumentParser(description="Ngẫu nhiên hóa ISN TCP trong pcap testbed")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("input")
    parser.add_argument("output")
    args = parser.parse_args(argv)
    stats = rewrite_pcap(args.input, args.output, args.seed)
    print(json.dumps(dict(stats, seed=args.seed)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
