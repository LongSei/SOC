"""Profiler quan sát tất định cho RAG lab (giao diện ở ``llm/lab/README.md``).

Chỉ nhận features của event và bins train (``llm/lab/kb/train-quantiles.json``). Không nhận nhãn, ID tra
đáp án hay score; key cấm làm ``profile`` dừng bằng ``ForbiddenFeatureError``.

Band theo bins train
--------------------
Bins train là ``np.unique`` của 9 quantile nội p10..p90 (``evaluation/online_monitor.py``). Vì quantile tăng
dần, ``edges[0]`` luôn đúng bằng p10 và ``edges[-1]`` luôn đúng bằng p90 kể cả khi các mốc bị gộp; chỉ vị trí
p50 bị mất khi còn ít hơn 9 mốc.

- Đủ 9 mốc: ``<=p10`` nếu v <= e0; ``p10-p50`` nếu v <= e4; ``p50-p90`` nếu v <= e8; ``>p90`` nếu lớn hơn.
- Ít hơn 9 mốc (mốc gộp, phân phối có điểm khối lớn): xấp xỉ khai báo trước như sau.
  ``<=p10`` chỉ khi v < e0 (giá trị bằng e0 là điểm khối phủ p10 và ít nhất một quantile khác nên coi là
  phổ biến); p50 xấp xỉ bằng ``edges[(n - 1) // 2]``; ``p10-p50`` nếu e0 <= v <= p50 xấp xỉ; ``p50-p90`` nếu
  v <= e[-1]; ``>max_edge`` nếu v > e[-1] (vượt mọi mốc train còn lại, cũng là vượt p90).
- Giá trị thiếu (None, NaN, chuỗi rỗng, không phải số) là ``missing``.

Do đó luật "X > p90" tương đương band thuộc {``>p90``, ``>max_edge``} và luôn chính xác (so với e[-1]).

``percentile_band`` của mỗi quan sát là dict {feature: band} cho các feature số trong evidence (feature phân
loại như ``state``/``service`` không có band).
"""
from __future__ import annotations

import math
from numbers import Real
from typing import Any, Mapping

FORBIDDEN = frozenset({"label", "attack_cat", "record_id", "srcip", "dstip", "stime", "ltime"})
BANDS = ("missing", "<=p10", "p10-p50", "p50-p90", ">p90", ">max_edge")
UPPER_BANDS = frozenset({">p90", ">max_edge"})
DEVIATING_BANDS = frozenset({"<=p10", ">p90", ">max_edge"})
FULL_EDGE_COUNT = 9
MISSINGNESS = ("ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd")
# Không coi là lệch: cổng và số thứ tự TCP gốc gần như ngẫu nhiên/định danh, không mô tả hành vi.
NON_DEVIATING = frozenset({"sport", "dsport", "stcpb", "dtcpb"})
OBSERVATION_NAMES = (
    "no_response", "short_flow", "single_packet_probe", "large_upload", "large_download", "high_rate_source",
    "repeated_service_connections", "fanout_same_source", "repeated_dst_connections", "ttl_anomaly",
    "incomplete_handshake", "http_activity", "http_large_body", "ftp_activity", "dns_activity", "same_ip_port",
    "packet_loss", "missing_ftp_http_fields",
)


class ForbiddenFeatureError(ValueError):
    """Features chứa nhãn, ID tra đáp án hoặc trường định danh bị cấm."""


def check_features(features: Any) -> Mapping[str, Any]:
    if not isinstance(features, Mapping):
        raise TypeError("features phải là mapping")
    bad = sorted(FORBIDDEN.intersection(features.keys()))
    if bad:
        raise ForbiddenFeatureError("Features chứa key bị cấm: " + ", ".join(bad))
    return features


def number(value: Any) -> float | None:
    """Số hữu hạn hoặc None (thiếu). Bool không được coi là số."""
    if isinstance(value, bool) or not isinstance(value, Real):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, Real) and not isinstance(value, bool):
        return not math.isfinite(float(value))
    return False


def band(value: Any, edges: list[float] | tuple[float, ...]) -> str:
    v = number(value)
    if v is None:
        return "missing"
    if not edges:
        raise ValueError("Bins train rỗng, không xác định được band")
    e = [float(x) for x in edges]
    if len(e) >= FULL_EDGE_COUNT:
        if v <= e[0]:
            return "<=p10"
        if v <= e[4]:
            return "p10-p50"
        if v <= e[-1]:
            return "p50-p90"
        return ">p90"
    p50 = e[(len(e) - 1) // 2]
    if v < e[0]:
        return "<=p10"
    if v <= p50:
        return "p10-p50"
    if v <= e[-1]:
        return "p50-p90"
    return ">max_edge"


def _bins(quantiles: Mapping[str, Any]) -> Mapping[str, Any]:
    bins = quantiles.get("bins", quantiles)
    if not isinstance(bins, Mapping):
        raise TypeError("quantiles phải có 'bins'")
    return bins


def _deviation_strength(value: float, edges: list[float], name: str) -> float:
    def log1p(x):
        return math.log1p(max(x, 0.0))
    if name in UPPER_BANDS:
        return log1p(value) - log1p(edges[-1])
    return log1p(edges[0]) - log1p(value)


def tail_rarity(value: float, edges: list[float], name: str) -> float:
    """Độ hiếm không phụ thuộc thang (protocol v4, R11): -ln xác suất đuôi ước lượng.

    Coi đuôi là hàm mũ khớp với hai mốc train: xác suất đuôi 0,5 tại p50 và 0,1 tại p10/p90 (tỷ số 5).
    ``name`` là band: '>p90'/'>max_edge' dùng mốc trên cùng, '<=p10' dùng mốc đầu. p50 lấy như ``band``.
    Độ trải s = |t - p50| nếu khác 0, ngược lại max(|t|, 1) (bins gộp về một mốc).
    """
    e = [float(x) for x in edges]
    p50 = e[4] if len(e) >= FULL_EDGE_COUNT else e[(len(e) - 1) // 2]
    if name in UPPER_BANDS:
        t, d = e[-1], value - e[-1]
    else:
        t, d = e[0], e[0] - value
    spread = abs(t - p50) or max(abs(t), 1.0)
    return math.log(10.0) + math.log(5.0) * max(d, 0.0) / spread


def profile(features: Mapping[str, Any], quantiles: Mapping[str, Any], *, with_tail_rarity: bool = False) -> dict:
    """``with_tail_rarity`` (protocol v4) chỉ thêm khóa ``tail_rarity`` vào mỗi feature lệch; thứ tự và các trường
    khác giữ nguyên nên R0-R9 và chỉ số v3 không đổi."""
    features = check_features(features)
    bins = _bins(quantiles)
    numeric = {name: spec for name, spec in bins.items()
               if isinstance(spec, Mapping) and spec.get("kind") == "num" and spec.get("edges")}
    bands = {name: band(features.get(name), spec["edges"]) for name, spec in numeric.items()}

    def val(name):
        return number(features.get(name))

    def cat(name):
        value = features.get(name)
        return value if isinstance(value, str) else None

    def above_p90(name):
        return bands.get(name) in UPPER_BANDS

    observations: list[dict] = []

    def add(name, evidence_names):
        evidence = {f: features.get(f) for f in evidence_names}
        observations.append({"name": name, "evidence": evidence,
                             "percentile_band": {f: bands[f] for f in evidence_names if f in bands}})

    dbytes, dpkts, sbytes, spkts = val("dbytes"), val("dpkts"), val("sbytes"), val("spkts")
    if dbytes == 0 and dpkts == 0:
        add("no_response", ["dbytes", "dpkts"])
    if bands.get("dur") == "<=p10":
        add("short_flow", ["dur"])
    if spkts is not None and spkts <= 2 and dbytes == 0:
        add("single_packet_probe", ["spkts", "dbytes"])
    if above_p90("sbytes") and dbytes is not None and sbytes >= 10 * max(dbytes, 1):
        add("large_upload", ["sbytes", "dbytes"])
    if above_p90("dbytes") and sbytes is not None and dbytes >= 10 * max(sbytes, 1):
        add("large_download", ["dbytes", "sbytes"])
    if above_p90("sload"):
        add("high_rate_source", ["sload"])
    if above_p90("ct_srv_src"):
        add("repeated_service_connections", ["ct_srv_src"])
    fired = [f for f in ("ct_src_ltm", "ct_src_dport_ltm") if above_p90(f)]
    if fired:
        add("fanout_same_source", fired)
    fired = [f for f in ("ct_dst_ltm", "ct_dst_src_ltm") if above_p90(f)]
    if fired:
        add("repeated_dst_connections", fired)
    fired = [f for f in ("sttl", "dttl") if bands.get(f) in (">max_edge", ">p90", "<=p10")]
    if fired:
        add("ttl_anomaly", fired)
    state = cat("state")
    if state in {"INT", "REQ", "RST"} or (state == "CON" and dpkts == 0):
        add("incomplete_handshake", ["state", "dpkts"] if state == "CON" else ["state"])
    service = cat("service")
    trans_depth, http_mthd = val("trans_depth"), val("ct_flw_http_mthd")
    if service == "http" or (trans_depth or 0) > 0 or (http_mthd or 0) > 0:
        add("http_activity", ["service", "trans_depth", "ct_flw_http_mthd"])
    if above_p90("res_bdy_len"):
        add("http_large_body", ["res_bdy_len"])
    ftp_cmd, ftp_login = val("ct_ftp_cmd"), val("is_ftp_login")
    if service in {"ftp", "ftp-data"} or (ftp_cmd or 0) > 0 or ftp_login == 1:
        add("ftp_activity", ["service", "ct_ftp_cmd", "is_ftp_login"])
    if service == "dns":
        add("dns_activity", ["service"])
    if val("is_sm_ips_ports") == 1:
        add("same_ip_port", ["is_sm_ips_ports"])
    fired = [f for f in ("sloss", "dloss") if above_p90(f)]
    if fired:
        add("packet_loss", fired)
    if all(is_missing(features.get(f)) for f in MISSINGNESS):
        add("missing_ftp_http_fields", list(MISSINGNESS))

    deviating = []
    for name, spec in numeric.items():
        b = bands[name]
        if name in NON_DEVIATING or b not in DEVIATING_BANDS:
            continue
        value = val(name)
        edges = [float(x) for x in spec["edges"]]
        strength = _deviation_strength(value, edges, b)
        item = {"feature": name, "value": features.get(name), "band": b}
        if with_tail_rarity:
            item["tail_rarity"] = round(tail_rarity(value, edges, b), 6)
        deviating.append((-strength, name, item))
    deviating.sort(key=lambda item: (item[0], item[1]))
    return {"observations": observations, "deviating_features": [item[2] for item in deviating]}
