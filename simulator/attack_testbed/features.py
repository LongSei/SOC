"""Dựng 43 đặc trưng UNSW-NB15 từ output Argus + Zeek của một pcap testbed.

Vào: records flow của Argus (CSV có header, phân tách bằng dấu phẩy) và các log
Zeek (conn.log, http.log, ftp.log ở dạng JSON-lines hoặc TSV của Zeek). Ra: danh
sách bản ghi flow, mỗi bản ghi là dict gồm đúng 43 cột feature với tên và kiểu
mà bundle DEC04 mong đợi, cùng khóa nối (srcip/sport/dstip/dsport/stime) tách
riêng để nối ground truth và để kiểm độ trung thực. Khóa nối KHÔNG bao giờ đi
vào Event.

Nhãn, attack_cat, IP, thời gian nguồn không thuộc feature. Thiếu số là None
(sẽ thành JSON null); service rỗng giữ '-'.

Nguồn ánh xạ feature: simulator/attack_testbed/README.md (bảng Argus/Zeek) và
định nghĩa gốc trong NUSW-NB15_features.csv của dataset.
"""
from __future__ import annotations

import csv
import io
import json
from collections import deque
from pathlib import Path

# Thứ tự 43 feature đúng như event_feature_columns trong bundle DEC04.
FEATURE_COLUMNS = [
    "sport", "dsport", "proto", "state", "dur", "sbytes", "dbytes", "sttl",
    "dttl", "sloss", "dloss", "service", "sload", "dload", "spkts", "dpkts",
    "swin", "dwin", "stcpb", "dtcpb", "smeansz", "dmeansz", "trans_depth",
    "res_bdy_len", "sjit", "djit", "sintpkt", "dintpkt", "tcprtt", "synack",
    "ackdat", "is_sm_ips_ports", "ct_state_ttl", "ct_flw_http_mthd",
    "is_ftp_login", "ct_ftp_cmd", "ct_srv_src", "ct_srv_dst", "ct_dst_ltm",
    "ct_src_ltm", "ct_src_dport_ltm", "ct_dst_sport_ltm", "ct_dst_src_ltm",
]

# Feature số, bắt buộc có giá trị (không null) theo schema Event.
NUMERIC_REQUIRED = [
    "dur", "sbytes", "dbytes", "sttl", "dttl", "sloss", "dloss", "sload",
    "dload", "spkts", "dpkts", "swin", "dwin", "stcpb", "dtcpb", "smeansz",
    "dmeansz", "trans_depth", "res_bdy_len", "sjit", "djit", "sintpkt",
    "dintpkt", "tcprtt", "synack", "ackdat", "is_sm_ips_ports", "ct_state_ttl",
    "ct_srv_src", "ct_srv_dst", "ct_dst_ltm", "ct_src_ltm", "ct_src_dport_ltm",
    "ct_dst_sport_ltm", "ct_dst_src_ltm",
]

# Feature số cho phép null (không có http/ftp trong flow).
NUMERIC_NULLABLE = ["ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd"]

CATEGORICAL = ["proto", "state", "service"]

# Trường flow mà Argus phải xuất (ra -c ',' -s <danh sách này>). Tên trùng nhãn
# ra của Argus; xem README mục "Chạy Argus".
ARGUS_FIELDS = [
    "stime", "ltime", "saddr", "sport", "daddr", "dport", "proto", "state",
    "dur", "sbytes", "dbytes", "sttl", "dttl", "sloss", "dloss", "sload",
    "dload", "spkts", "dpkts", "swin", "dwin", "stcpb", "dtcpb", "smeansz",
    "dmeansz", "sjit", "djit", "sintpkt", "dintpkt", "tcprtt", "synack",
    "ackdat",
]


class FeatureError(ValueError):
    """Lỗi dựng feature; không nuốt để tránh ra Event sai âm thầm."""


def _to_float(value):
    if value is None:
        return None
    text = str(value).strip()
    if text == "" or text == "-":
        return None
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _to_int_nonneg(value):
    number = _to_float(value)
    if number is None:
        return None
    return int(round(number))


def normalize_port(value):
    """Cổng theo rule parse của repo: -1 là sentinel, hex 0x, ngoài dải -> -1."""
    if value is None:
        return 0
    text = str(value).strip()
    if text == "":
        return 0
    if text == "-":
        return -1
    try:
        number = int(text, 16) if text.lower().startswith("0x") else int(text, 10)
    except ValueError:
        return -1
    return number if 0 <= number <= 65535 else -1


def _read_table(path_or_text, *, delimiter=","):
    if isinstance(path_or_text, (str, Path)) and Path(path_or_text).exists():
        text = Path(path_or_text).read_text()
    else:
        text = str(path_or_text)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    return [dict(row) for row in reader]


def _read_zeek_log(path_or_text):
    """Đọc log Zeek dạng JSON-lines (một object mỗi dòng) hoặc TSV có #fields.

    Trả về danh sách dict. Thiếu file hoặc rỗng trả danh sách rỗng.
    """
    if isinstance(path_or_text, (str, Path)):
        p = Path(path_or_text)
        if not p.exists():
            return []
        text = p.read_text()
    else:
        text = str(path_or_text)
    text = text.strip()
    if not text:
        return []
    rows = []
    fields = None
    for line in text.splitlines():
        line = line.rstrip("\n")
        if not line:
            continue
        if line.startswith("{"):
            rows.append(json.loads(line))
            continue
        if line.startswith("#fields"):
            fields = line.split("\t")[1:]
            continue
        if line.startswith("#"):
            continue
        if fields is not None:
            values = line.split("\t")
            rows.append(dict(zip(fields, values)))
    return rows


# `ra -nn` in số giao thức (6, 17, ...) thay vì tên; UNSW-NB15 và bundle dùng tên
# (tcp, udp, arp, ...). Đổi số sang tên theo IANA (và EtherType 2054 = arp).
PROTO_NUMBER_TO_NAME = {
    "1": "icmp", "2": "igmp", "6": "tcp", "17": "udp", "41": "ipv6", "47": "gre",
    "50": "esp", "51": "ah", "58": "ipv6-icmp", "89": "ospf", "132": "sctp",
    "2054": "arp",
}


def normalize_proto(value):
    """Tên giao thức chữ thường; số IANA/EtherType đổi sang tên, số lạ giữ nguyên."""
    proto = str(value or "").strip().lower()
    return PROTO_NUMBER_TO_NAME.get(proto, proto)


def _flow_key(src, sport, dst, dport, proto):
    return (str(src), str(sport), str(dst), str(dport), str(proto).lower())


def _zeek_endpoints(row):
    return (
        row.get("id.orig_h") or row.get("id_orig_h"),
        row.get("id.orig_p") or row.get("id_orig_p"),
        row.get("id.resp_h") or row.get("id_resp_h"),
        row.get("id.resp_p") or row.get("id_resp_p"),
    )


def build_http_index(http_rows):
    """Gộp http.log theo 5-tuple: trans_depth lớn nhất, res_bdy_len cộng dồn,
    ct_flw_http_mthd là số request có method GET/POST... trong flow."""
    http_methods = {"GET", "POST", "HEAD", "PUT", "DELETE", "OPTIONS", "TRACE",
                    "CONNECT", "PATCH"}
    index = {}
    for row in http_rows:
        orig_h, orig_p, resp_h, resp_p = _zeek_endpoints(row)
        key = _flow_key(orig_h, orig_p, resp_h, resp_p, "tcp")
        entry = index.setdefault(key, {"trans_depth": 0, "res_bdy_len": 0,
                                       "mthd": 0})
        depth = _to_int_nonneg(row.get("trans_depth")) or 0
        entry["trans_depth"] = max(entry["trans_depth"], depth)
        body = _to_int_nonneg(row.get("response_body_len")) or 0
        entry["res_bdy_len"] += body
        method = str(row.get("method") or "").strip().upper()
        if method in http_methods:
            entry["mthd"] += 1
    return index


def build_ftp_index(ftp_rows):
    """Gộp ftp.log theo 5-tuple: is_ftp_login=1 nếu có user và password;
    ct_ftp_cmd là số command trong phiên."""
    index = {}
    for row in ftp_rows:
        orig_h, orig_p, resp_h, resp_p = _zeek_endpoints(row)
        key = _flow_key(orig_h, orig_p, resp_h, resp_p, "tcp")
        entry = index.setdefault(key, {"user": False, "password": False,
                                       "cmd": 0})
        user = str(row.get("user") or "").strip()
        password = str(row.get("password") or "").strip()
        command = str(row.get("command") or "").strip()
        if user and user != "-":
            entry["user"] = True
        if password and password not in ("", "-"):
            entry["password"] = True
        if command and command != "-":
            entry["cmd"] += 1
    return index


def build_service_index(conn_rows):
    """service theo 5-tuple từ conn.log của Zeek; '-' nếu rỗng.

    Zeek có thể tách một kết nối thành nhiều mảnh cùng 5-tuple (ví dụ FIN/RST
    đến muộn sau khi Zeek đã đóng kết nối); mảnh muộn không có service. Giữ
    service khác '-' đầu tiên của 5-tuple, không để mảnh muộn ghi đè thành '-'
    (protocol attack-testbed-fidelity.v1, S5).
    """
    index = {}
    for row in conn_rows:
        orig_h, orig_p, resp_h, resp_p = _zeek_endpoints(row)
        proto = str(row.get("proto") or "").lower()
        key = _flow_key(orig_h, orig_p, resp_h, resp_p, proto)
        service = str(row.get("service") or "").strip().lower()
        service = service if service and service != "-" else "-"
        if index.get(key, "-") == "-":
            index[key] = service
    return index


def count_syn_reuse_tuples(conn_rows):
    """Số 5-tuple có hơn một kết nối Zeek bắt đầu bằng SYN của bên khởi tạo.

    Đó là dấu hiệu dùng lại 5-tuple thật (nhiều kết nối), khác với mảnh muộn
    của cùng một kết nối. Argus gộp theo 5-tuple nên số này > 0 nghĩa là có
    flow Argus gộp nhiều kết nối (protocol attack-testbed-fidelity.v1, S3).
    """
    starts = {}
    for row in conn_rows:
        history = str(row.get("history") or "")
        if not history.startswith("S"):
            continue
        orig_h, orig_p, resp_h, resp_p = _zeek_endpoints(row)
        proto = str(row.get("proto") or "").lower()
        key = _flow_key(orig_h, orig_p, resp_h, resp_p, proto)
        starts[key] = starts.get(key, 0) + 1
    return sum(1 for count in starts.values() if count > 1)


# UNSW-NB15 giữ swin/dwin trong [0, 255] (UNSW-NB15_1.csv: 99,99% flow TCP là 255, không giá trị nào
# vượt 255). Argus của ta in cửa sổ đã nhân window scale (ví dụ 65535 << 2 =
# 262140). UNSW không công bố luật; kẹp về [0, 255] là luật suy từ phân phối
# (protocol attack-testbed-fidelity.v1, S1).
TCP_WINDOW_MAX = 255


def unsw_window(value):
    number = _to_int_nonneg(value)
    if number is None or number < 0:
        return 0
    return min(number, TCP_WINDOW_MAX)


class ConnectionCounters:
    """Đếm ct_* trên cửa sổ 100 kết nối gần nhất (gồm kết nối hiện tại).

    Giữ hàng đợi tối đa window bản ghi theo thứ tự stime tăng dần. Với mỗi bản
    ghi mới, đếm trên cửa sổ hiện tại trước khi thêm bản ghi đó, rồi thêm vào.
    """

    def __init__(self, window=100):
        self.window = window
        self.recent = deque(maxlen=window)

    def counts_for(self, src, dst, sport, dport, service):
        src, dst = str(src), str(dst)
        sport, dport = str(sport), str(dport)
        service = str(service)
        srv_src = srv_dst = dst_ltm = src_ltm = 0
        src_dport = dst_sport = dst_src = 0
        for rec in self.recent:
            if rec["service"] == service and rec["src"] == src:
                srv_src += 1
            if rec["service"] == service and rec["dst"] == dst:
                srv_dst += 1
            if rec["dst"] == dst:
                dst_ltm += 1
            if rec["src"] == src:
                src_ltm += 1
            if rec["src"] == src and rec["dport"] == dport:
                src_dport += 1
            if rec["dst"] == dst and rec["sport"] == sport:
                dst_sport += 1
            if rec["src"] == src and rec["dst"] == dst:
                dst_src += 1
        # Kết nối hiện tại được tính luôn (count >= 1), khớp mô tả UNSW.
        counts = {
            "ct_srv_src": srv_src + 1,
            "ct_srv_dst": srv_dst + 1,
            "ct_dst_ltm": dst_ltm + 1,
            "ct_src_ltm": src_ltm + 1,
            "ct_src_dport_ltm": src_dport + 1,
            "ct_dst_sport_ltm": dst_sport + 1,
            "ct_dst_src_ltm": dst_src + 1,
        }
        self.recent.append({"src": src, "dst": dst, "sport": sport,
                            "dport": dport, "service": service})
        return counts


def load_ct_state_ttl_lookup(path):
    """Bảng tra ct_state_ttl: khóa 'state|sttl|dttl' -> giá trị.

    UNSW không công bố luật tính ct_state_ttl xác định, nên nếu có bảng tra
    (dựng từ TRAIN) thì dùng; khóa vắng mặt trả 0 và được đếm trong fidelity.
    """
    if path is None:
        return {}
    data = json.loads(Path(path).read_text())
    return {str(k): int(v) for k, v in data.items()}


def _ct_state_ttl(lookup, state, sttl, dttl, misses):
    if not lookup:
        return 0
    key = f"{state}|{'' if sttl is None else int(sttl)}|{'' if dttl is None else int(dttl)}"
    if key in lookup:
        return lookup[key]
    misses.append(key)
    return 0


def build_records(argus_rows, conn_rows=None, http_rows=None, ftp_rows=None,
                  *, ct_state_ttl_lookup=None, window=100):
    """Dựng danh sách bản ghi flow với 43 feature + khóa nối.

    Trả về (records, stats). Mỗi record: {"features": {...43...},
    "join_key": {"srcip","sport","dstip","dsport","stime"}}.
    """
    conn_rows = conn_rows or []
    http_rows = http_rows or []
    ftp_rows = ftp_rows or []
    http_index = build_http_index(http_rows)
    ftp_index = build_ftp_index(ftp_rows)
    service_index = build_service_index(conn_rows)
    lookup = ct_state_ttl_lookup or {}

    # Sắp theo stime tăng dần để cửa sổ "100 kết nối gần nhất" đúng thứ tự.
    def stime_of(row):
        value = _to_float(row.get("stime"))
        return value if value is not None else 0.0

    ordered = sorted(argus_rows, key=stime_of)
    counters = ConnectionCounters(window=window)
    ct_misses = []
    records = []
    for row in ordered:
        src = str(row.get("saddr") or "").strip()
        dst = str(row.get("daddr") or "").strip()
        sport = normalize_port(row.get("sport"))
        dsport = normalize_port(row.get("dport"))
        proto = normalize_proto(row.get("proto"))
        if proto == "man":
            # Bản ghi quản lý của Argus, không phải flow mạng.
            continue
        state = str(row.get("state") or "").strip().upper()
        flow_key = _flow_key(src, row.get("sport"), dst, row.get("dport"), proto)

        service = service_index.get(flow_key, "-")
        http = http_index.get(flow_key)
        ftp = ftp_index.get(flow_key)

        sttl = _to_int_nonneg(row.get("sttl"))
        dttl = _to_int_nonneg(row.get("dttl"))
        is_sm = 1 if (src and src == dst and sport == dsport) else 0

        counts = counters.counts_for(src, dst, row.get("sport"),
                                     row.get("dport"), service)

        features = {
            "sport": sport,
            "dsport": dsport,
            "proto": proto,
            "state": state if state else "-",
            "dur": _to_float(row.get("dur")) or 0.0,
            "sbytes": _to_int_nonneg(row.get("sbytes")) or 0,
            "dbytes": _to_int_nonneg(row.get("dbytes")) or 0,
            "sttl": sttl if sttl is not None else 0,
            "dttl": dttl if dttl is not None else 0,
            "sloss": _to_int_nonneg(row.get("sloss")) or 0,
            "dloss": _to_int_nonneg(row.get("dloss")) or 0,
            "service": service,
            "sload": _to_float(row.get("sload")) or 0.0,
            "dload": _to_float(row.get("dload")) or 0.0,
            "spkts": _to_int_nonneg(row.get("spkts")) or 0,
            "dpkts": _to_int_nonneg(row.get("dpkts")) or 0,
            "swin": unsw_window(row.get("swin")),
            "dwin": unsw_window(row.get("dwin")),
            "stcpb": _to_int_nonneg(row.get("stcpb")) or 0,
            "dtcpb": _to_int_nonneg(row.get("dtcpb")) or 0,
            "smeansz": _to_int_nonneg(row.get("smeansz")) or 0,
            "dmeansz": _to_int_nonneg(row.get("dmeansz")) or 0,
            "trans_depth": http["trans_depth"] if http else 0,
            "res_bdy_len": http["res_bdy_len"] if http else 0,
            "sjit": _to_float(row.get("sjit")) or 0.0,
            "djit": _to_float(row.get("djit")) or 0.0,
            "sintpkt": _to_float(row.get("sintpkt")) or 0.0,
            "dintpkt": _to_float(row.get("dintpkt")) or 0.0,
            "tcprtt": _to_float(row.get("tcprtt")) or 0.0,
            "synack": _to_float(row.get("synack")) or 0.0,
            "ackdat": _to_float(row.get("ackdat")) or 0.0,
            "is_sm_ips_ports": is_sm,
            "ct_state_ttl": _ct_state_ttl(lookup, state, sttl, dttl, ct_misses),
            "ct_flw_http_mthd": http["mthd"] if http else None,
            "is_ftp_login": (1 if (ftp and ftp["user"] and ftp["password"]) else 0)
                            if ftp else None,
            "ct_ftp_cmd": ftp["cmd"] if ftp else None,
        }
        features.update(counts)

        if set(features) != set(FEATURE_COLUMNS):
            raise FeatureError("Tập feature không đúng 43 cột")

        records.append({
            "features": {name: features[name] for name in FEATURE_COLUMNS},
            "join_key": {
                "srcip": src, "sport": sport, "dstip": dst, "dsport": dsport,
                "stime": _to_float(row.get("stime")),
            },
        })

    stats = {
        "record_count": len(records),
        "ct_state_ttl_lookup_used": bool(lookup),
        "ct_state_ttl_key_misses": len(ct_misses),
        "http_flows": len(http_index),
        "ftp_flows": len(ftp_index),
        "zeek_syn_reuse_tuples": count_syn_reuse_tuples(conn_rows),
    }
    return records, stats


def load_from_paths(argus_path, conn_path=None, http_path=None, ftp_path=None,
                    *, ct_state_ttl_lookup_path=None, window=100):
    argus_rows = _read_table(argus_path)
    conn_rows = _read_zeek_log(conn_path) if conn_path else []
    http_rows = _read_zeek_log(http_path) if http_path else []
    ftp_rows = _read_zeek_log(ftp_path) if ftp_path else []
    lookup = load_ct_state_ttl_lookup(ct_state_ttl_lookup_path)
    return build_records(argus_rows, conn_rows, http_rows, ftp_rows,
                         ct_state_ttl_lookup=lookup, window=window)
