"""Profiler RAG lab: luật quan sát, band theo bins train (kể cả mốc gộp/thiếu) và chặn key cấm."""
import json
import math
from pathlib import Path

import pytest

from llm.lab.profiler import FORBIDDEN, ForbiddenFeatureError, band, profile

ROOT = Path(__file__).resolve().parents[3]
QUANTILES = json.loads((ROOT / "llm" / "lab" / "kb" / "train-quantiles.json").read_text(encoding="utf-8"))

BASE = {
    "proto": "tcp", "state": "FIN", "service": "-", "dur": 0.5, "sbytes": 1000, "dbytes": 2000, "sttl": 31,
    "dttl": 29, "sloss": 1, "dloss": 1, "sload": 100000.0, "dload": 100000.0, "spkts": 10, "dpkts": 10,
    "swin": 255, "dwin": 255, "stcpb": 1, "dtcpb": 1, "smeansz": 100, "dmeansz": 200, "trans_depth": 0,
    "res_bdy_len": 0, "sjit": 10.0, "djit": 10.0, "sintpkt": 1.0, "dintpkt": 1.0, "tcprtt": 0.0007,
    "synack": 0.0005, "ackdat": 0.00013, "is_sm_ips_ports": 0, "ct_state_ttl": 0, "ct_flw_http_mthd": 0,
    "is_ftp_login": 0, "ct_ftp_cmd": 0, "ct_srv_src": 2, "ct_srv_dst": 2, "ct_dst_ltm": 2, "ct_src_ltm": 2,
    "ct_src_dport_ltm": 1, "ct_dst_sport_ltm": 1, "ct_dst_src_ltm": 2, "sport": 1234, "dsport": 80,
}


def names(changes):
    return [o["name"] for o in profile({**BASE, **changes}, QUANTILES)["observations"]]


def test_base_event_has_no_observation():
    assert names({}) == []


# (quan sát, thay đổi dương tính, thay đổi âm tính sát ngưỡng)
CASES = [
    ("no_response", {"dbytes": 0, "dpkts": 0}, {"dbytes": 0, "dpkts": 1}),
    ("short_flow", {"dur": 0.001033}, {"dur": 0.0011}),
    ("single_packet_probe", {"spkts": 2, "dbytes": 0}, {"spkts": 3, "dbytes": 0}),
    ("large_upload", {"sbytes": 100000, "dbytes": 5000}, {"sbytes": 100000, "dbytes": 20000}),
    ("large_upload", {"sbytes": 8929, "dbytes": 0}, {"sbytes": 8928, "dbytes": 0}),
    ("large_download", {"dbytes": 600000, "sbytes": 1000}, {"dbytes": 50996, "sbytes": 10}),
    ("high_rate_source", {"sload": 3e6}, {"sload": 2365542.75}),
    ("repeated_service_connections", {"ct_srv_src": 12}, {"ct_srv_src": 11}),
    ("fanout_same_source", {"ct_src_ltm": 9}, {"ct_src_ltm": 8, "ct_src_dport_ltm": 2}),
    ("fanout_same_source", {"ct_src_dport_ltm": 3}, {"ct_src_dport_ltm": 2}),
    ("repeated_dst_connections", {"ct_dst_ltm": 8}, {"ct_dst_ltm": 7, "ct_dst_src_ltm": 5}),
    ("repeated_dst_connections", {"ct_dst_src_ltm": 6}, {"ct_dst_src_ltm": 5}),
    ("ttl_anomaly", {"sttl": 254}, {"sttl": 31, "dttl": 29}),
    ("ttl_anomaly", {"dttl": 0}, {"dttl": 29}),
    ("incomplete_handshake", {"state": "INT"}, {"state": "FIN"}),
    ("incomplete_handshake", {"state": "REQ"}, {"state": "CON", "dpkts": 3}),
    ("incomplete_handshake", {"state": "RST"}, {"state": "ACC"}),
    ("incomplete_handshake", {"state": "CON", "dpkts": 0}, {"state": "CON", "dpkts": None}),
    ("http_activity", {"service": "http"}, {"service": "ssl"}),
    ("http_activity", {"trans_depth": 1}, {"trans_depth": 0}),
    ("http_activity", {"ct_flw_http_mthd": 1}, {"ct_flw_http_mthd": None}),
    ("http_large_body", {"res_bdy_len": 1}, {"res_bdy_len": 0}),
    ("ftp_activity", {"service": "ftp"}, {"service": "smtp"}),
    ("ftp_activity", {"service": "ftp-data"}, {"service": "ssh"}),
    ("ftp_activity", {"ct_ftp_cmd": 2}, {"ct_ftp_cmd": 0}),
    ("ftp_activity", {"is_ftp_login": 1}, {"is_ftp_login": 0}),
    ("dns_activity", {"service": "dns"}, {"service": "-"}),
    ("same_ip_port", {"is_sm_ips_ports": 1}, {"is_sm_ips_ports": 0}),
    ("packet_loss", {"sloss": 15}, {"sloss": 14}),
    ("packet_loss", {"dloss": 31}, {"dloss": 30}),
    ("missing_ftp_http_fields", {"ct_flw_http_mthd": None, "is_ftp_login": float("nan"), "ct_ftp_cmd": None},
     {"ct_flw_http_mthd": None, "is_ftp_login": None, "ct_ftp_cmd": 0}),
]


@pytest.mark.parametrize("name,positive,negative", CASES, ids=[f"{c[0]}-{i}" for i, c in enumerate(CASES)])
def test_observation_rule(name, positive, negative):
    assert name in names(positive)
    assert name not in names(negative)


def test_every_readme_rule_is_covered():
    from llm.lab.profiler import OBSERVATION_NAMES
    assert {c[0] for c in CASES} == set(OBSERVATION_NAMES)
    readme = (ROOT / "llm" / "lab" / "README.md").read_text(encoding="utf-8")
    for name in OBSERVATION_NAMES:
        assert f"| `{name}` |" in readme


def test_missing_ftp_http_counts_absent_keys_as_missing():
    features = {k: v for k, v in BASE.items() if k not in {"ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd"}}
    assert "missing_ftp_http_fields" in [o["name"] for o in profile(features, QUANTILES)["observations"]]


def test_observation_evidence_and_band():
    obs = profile({**BASE, "sload": 3e6}, QUANTILES)["observations"]
    assert obs == [{"name": "high_rate_source", "evidence": {"sload": 3e6}, "percentile_band": {"sload": ">p90"}}]
    obs = profile({**BASE, "sttl": 254}, QUANTILES)["observations"]
    assert obs[0]["percentile_band"] == {"sttl": ">max_edge"}


def test_band_full_edges():
    edges = [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert band(0, edges) == "<=p10"
    assert band(1, edges) == "<=p10"
    assert band(1.5, edges) == "p10-p50"
    assert band(5, edges) == "p10-p50"
    assert band(5.1, edges) == "p50-p90"
    assert band(9, edges) == "p50-p90"
    assert band(9.1, edges) == ">p90"


def test_band_collapsed_single_edge_is_mass_point():
    assert band(31, [31.0]) == "p10-p50"
    assert band(30, [31.0]) == "<=p10"
    assert band(254, [31.0]) == ">max_edge"


def test_band_collapsed_several_edges_uses_approximate_p50():
    edges = [0.0, 1.0, 2.0, 3.0]  # p50 xấp xỉ = edges[1]
    assert band(-1, edges) == "<=p10"
    assert band(0, edges) == "p10-p50"
    assert band(1, edges) == "p10-p50"
    assert band(2, edges) == "p50-p90"
    assert band(3, edges) == "p50-p90"
    assert band(3.5, edges) == ">max_edge"


@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), "", "abc", True])
def test_band_missing(value):
    assert band(value, [1.0, 2.0]) == "missing"


def test_band_empty_edges_rejected():
    with pytest.raises(ValueError):
        band(1, [])


def test_missing_feature_is_not_deviating_and_does_not_fire():
    features = {**BASE, "sload": None, "dbytes": None, "dpkts": None}
    out = profile(features, QUANTILES)
    assert "high_rate_source" not in [o["name"] for o in out["observations"]]
    assert "no_response" not in [o["name"] for o in out["observations"]]
    assert "sload" not in [d["feature"] for d in out["deviating_features"]]


def test_deviating_features_order_and_exclusions():
    out = profile({**BASE, "sbytes": 10_000_000, "sload": 3e6, "sport": 99999, "stcpb": 4e9, "dur": 0.0001},
                  QUANTILES)
    features = [d["feature"] for d in out["deviating_features"]]
    assert "sport" not in features and "stcpb" not in features
    assert features[0] == "sbytes"  # vượt p90 xa nhất theo log
    assert {"sbytes", "sload", "dur"} <= set(features)
    assert all(d["band"] in {"<=p10", ">p90", ">max_edge"} for d in out["deviating_features"])


@pytest.mark.parametrize("key", sorted(FORBIDDEN))
def test_forbidden_keys_rejected(key):
    with pytest.raises(ForbiddenFeatureError):
        profile({**BASE, key: "x"}, QUANTILES)


def test_profile_is_deterministic_and_json_serializable():
    features = {**BASE, "dbytes": 0, "dpkts": 0, "sttl": 254, "service": "http"}
    a, b = profile(features, QUANTILES), profile(dict(features), QUANTILES)
    assert a == b
    assert json.loads(json.dumps(a)) == a
    assert not any(isinstance(v, float) and math.isnan(v) for d in a["deviating_features"] for v in d.values()
                   if isinstance(v, float))
