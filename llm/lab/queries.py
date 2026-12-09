"""Truy vấn cho RAG lab: baseline runtime, "tài liệu giả định" từ quan sát và truy vấn theo slot.

Tất cả hàm tất định, không gọi LLM, chỉ nhận features hoặc profile (không nhãn, không score). Cụm từ mô tả mỗi
quan sát là từ vựng SOC khai báo trước (không suy ra loại tấn công từ nhãn).

- ``baseline_query``: đúng ``llm.retrieval.query_for_features`` của runtime.
- ``observation_query``: HyDE không cần LLM (Gao et al., ACL 2023, "Precise Zero-Shot Dense Retrieval without
  Relevance Labels"): thay vì hỏi trực tiếp, dựng một đoạn văn giả định mô tả luồng mạng như một ghi chú phân
  tích, rồi dùng chính đoạn đó làm truy vấn. Ở đây đoạn văn sinh từ template cố định theo tên quan sát và
  feature lệch.
- ``slot_queries``: tách truy vấn theo vai trò slot (explain/technique/response), lấy ý từ query decomposition
  (Press et al., Findings EMNLP 2023, Self-Ask) nhưng bằng template.
"""
from __future__ import annotations

from typing import Any, Mapping

from llm.lab.profiler import check_features

# Câu "tài liệu giả định" cho từng quan sát (tiếng Anh vì corpus KB tiếng Anh).
OBSERVATION_PHRASES = {
    "no_response": "The destination sent no bytes and no packets back, so the connection attempt got no response, "
                   "which is typical of probing closed ports or filtered hosts.",
    "short_flow": "The flow duration is very short compared with normal training traffic.",
    "single_packet_probe": "Only one or two packets were sent without any destination payload, a single packet probe.",
    "large_upload": "The source sent far more bytes than it received, a large outbound data transfer.",
    "large_download": "The destination returned far more bytes than the source sent, a large inbound transfer.",
    "high_rate_source": "The source transmission rate in bits per second is unusually high, a high volume flood "
                        "of traffic.",
    "repeated_service_connections": "Many recent connections from the same source used the same service, "
                                    "repeated service connections.",
    "fanout_same_source": "The same source contacted many destinations or destination ports recently, a fan-out "
                          "pattern similar to scanning and service discovery.",
    "repeated_dst_connections": "Many recent connections targeted the same destination host, repeated "
                                "connections to one destination.",
    "ttl_anomaly": "The IP time to live value is outside the common values seen in training traffic.",
    "incomplete_handshake": "The TCP connection state shows an incomplete handshake without an established "
                            "session.",
    "http_activity": "The flow carries HTTP web traffic with requests to a web server.",
    "http_large_body": "The HTTP response body is unusually large.",
    "ftp_activity": "The flow uses the FTP file transfer protocol with commands or login.",
    "dns_activity": "The flow is DNS name resolution traffic.",
    "same_ip_port": "Source and destination IP addresses and ports are equal, which is abnormal.",
    "packet_loss": "Many packets were retransmitted or dropped, high packet loss.",
    "missing_ftp_http_fields": "The FTP and HTTP application fields were not recorded for this flow.",
}

# Từ vựng kỹ thuật đối thủ (ATT&CK) khai báo trước cho slot technique.
OBSERVATION_TECHNIQUE_TERMS = {
    "no_response": "network service discovery active scanning port scan closed port",
    "short_flow": "short connection probe scanning",
    "single_packet_probe": "probe active scanning host discovery",
    "large_upload": "exfiltration over network data transfer",
    "large_download": "ingress tool transfer download",
    "high_rate_source": "network denial of service flood endpoint denial of service",
    "repeated_service_connections": "brute force repeated service connections",
    "fanout_same_source": "network service discovery remote system discovery scanning",
    "repeated_dst_connections": "denial of service repeated connections destination",
    "ttl_anomaly": "traffic signaling protocol manipulation",
    "incomplete_handshake": "port scan half open active scanning",
    "http_activity": "exploit public facing application web protocols",
    "http_large_body": "web protocols data transfer",
    "ftp_activity": "file transfer protocols exfiltration over alternative protocol",
    "dns_activity": "dns application layer protocol",
    "same_ip_port": "spoofed packet malformed traffic",
    "packet_loss": "flood network denial of service",
    "missing_ftp_http_fields": "",
}

FEATURE_PHRASES = {
    "dur": "flow duration", "sbytes": "source to destination bytes", "dbytes": "destination to source bytes",
    "sttl": "source time to live", "dttl": "destination time to live", "sloss": "source packets retransmitted or "
    "dropped", "dloss": "destination packets retransmitted or dropped", "sload": "source bits per second",
    "dload": "destination bits per second", "spkts": "source to destination packet count",
    "dpkts": "destination to source packet count", "swin": "source TCP window", "dwin": "destination TCP window",
    "smeansz": "mean packet size sent by source", "dmeansz": "mean packet size sent by destination",
    "trans_depth": "HTTP request response transaction depth", "res_bdy_len": "HTTP response body length",
    "sjit": "source jitter", "djit": "destination jitter", "sintpkt": "source inter packet arrival time",
    "dintpkt": "destination inter packet arrival time", "tcprtt": "TCP connection setup round trip time",
    "synack": "time between SYN and SYN ACK", "ackdat": "time between SYN ACK and ACK",
    "is_sm_ips_ports": "same source and destination address and port", "ct_state_ttl": "state and TTL count",
    "ct_flw_http_mthd": "HTTP methods count", "is_ftp_login": "FTP login", "ct_ftp_cmd": "FTP commands count",
    "ct_srv_src": "connections with same service and source", "ct_srv_dst": "connections with same service and "
    "destination", "ct_dst_ltm": "connections to same destination", "ct_src_ltm": "connections from same source",
    "ct_src_dport_ltm": "connections from same source to same destination port",
    "ct_dst_sport_ltm": "connections to same destination from same source port",
    "ct_dst_src_ltm": "connections between same source and destination",
}

BAND_PHRASES = {
    "<=p10": "below the 10th percentile of training traffic",
    ">p90": "above the 90th percentile of training traffic",
    ">max_edge": "above every training percentile edge",
    "p10-p50": "between the 10th and 50th percentile",
    "p50-p90": "between the 50th and 90th percentile",
    "missing": "missing",
}

GENERIC_QUERY = "network traffic incident detection analysis evidence"
MAX_DEVIATING_IN_QUERY = 5


def baseline_query(features: Mapping[str, Any]) -> str:
    from llm.retrieval import query_for_features
    return query_for_features(check_features(features))


def _names(profile: Mapping[str, Any]) -> list[str]:
    return [o["name"] for o in profile.get("observations", [])]


def _deviating(profile: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return list(profile.get("deviating_features", []))[:MAX_DEVIATING_IN_QUERY]


def _feature_sentence(item: Mapping[str, Any]) -> str:
    feature = item["feature"]
    desc = FEATURE_PHRASES.get(feature, feature)
    return f"{feature} ({desc}) is {BAND_PHRASES.get(item['band'], item['band'])}."


def observation_query(profile: Mapping[str, Any]) -> str:
    """Đoạn ghi chú phân tích giả định (HyDE dạng template), không có số liệu thô của event."""
    sentences = ["Network flow analysis note."]
    for name in _names(profile):
        phrase = OBSERVATION_PHRASES.get(name)
        if phrase:
            sentences.append(phrase)
    deviating = _deviating(profile)
    if deviating:
        sentences.append("Unusual features compared with training traffic:")
        sentences.extend(_feature_sentence(item) for item in deviating)
    if len(sentences) == 1:
        sentences.append("No unusual observation; " + GENERIC_QUERY + ".")
    return " ".join(sentences)


def slot_queries(profile: Mapping[str, Any], technique_query: str = "terms") -> dict[str, str]:
    """``technique_query="hyde"`` (protocol v2, R2/R7): ô technique dùng câu mô tả quan sát kiểu tài liệu giả định
    (``OBSERVATION_PHRASES``) trước từ vựng kỹ thuật; hai ô còn lại giữ nguyên."""
    if technique_query not in ("terms", "hyde"):
        raise ValueError("technique_query không hỗ trợ: " + str(technique_query))
    names = _names(profile)
    deviating = _deviating(profile)
    explain = ["Explain network flow features and log fields:"]
    explain.extend(f"{item['feature']} {FEATURE_PHRASES.get(item['feature'], '')}".strip() for item in deviating)
    for o in profile.get("observations", []):
        explain.extend(f"{f} {FEATURE_PHRASES.get(f, '')}".strip() for f in o.get("evidence", {}))
    technique = ["Adversary technique for network traffic:"]
    if technique_query == "hyde":
        technique.extend(OBSERVATION_PHRASES[n] for n in names if OBSERVATION_PHRASES.get(n))
    technique.extend(OBSERVATION_TECHNIQUE_TERMS[n] for n in names if OBSERVATION_TECHNIQUE_TERMS.get(n))
    response = ["Incident response detection analysis containment eradication recovery for"]
    response.extend(OBSERVATION_TECHNIQUE_TERMS[n] for n in names if OBSERVATION_TECHNIQUE_TERMS.get(n))
    out = {"explain": explain, "technique": technique, "response": response}
    result = {}
    for slot, parts in out.items():
        # Bỏ trùng giữ thứ tự để truy vấn tất định và không lặp từ quá mức.
        seen, unique = set(), []
        for part in parts:
            if part and part not in seen:
                seen.add(part)
                unique.append(part)
        if len(unique) == 1:
            unique.append(GENERIC_QUERY)
        result[slot] = " ".join(unique)
    return result
