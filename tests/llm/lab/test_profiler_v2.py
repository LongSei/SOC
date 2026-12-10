"""Luật profiler v2 (protocol v5): bốn luật sửa, mọi phần khác giống v1, mặc định vẫn là v1."""
import pytest

from llm.lab import profiler, profiler_v2
from llm.lab.profiler import FORBIDDEN, ForbiddenFeatureError
from tests.llm.lab.test_profiler import BASE, QUANTILES


def names(changes, fn=profiler_v2.profile):
    return [o["name"] for o in fn({**BASE, **changes}, QUANTILES)["observations"]]


def test_default_is_v1():
    assert profiler_v2.profile_for(None) is profiler.profile
    assert profiler_v2.profile_for("v1") is profiler.profile
    assert profiler_v2.profile_for("v2") is profiler_v2.profile
    with pytest.raises(ValueError):
        profiler_v2.profile_for("v3")


@pytest.mark.parametrize("changes,v1_fires,v2_fires", [
    # sload phình khi dur gần 0 và 1-2 gói: v1 bật, v2 không.
    ({"sload": 3e8, "dur": 0.000001, "spkts": 2, "dbytes": 0}, True, False),
    ({"sload": 3e6, "dur": 0.5, "spkts": 2}, True, False),
    ({"sload": 3e6, "dur": 0.001033, "spkts": 10}, True, False),  # dur = p10 -> band <=p10
    ({"sload": 3e6, "dur": None, "spkts": 10}, True, False),
    ({"sload": 3e6, "dur": 0.5, "spkts": 3}, True, True),
    ({"sload": 2365542.75, "dur": 0.5, "spkts": 10}, False, False),
])
def test_high_rate_source(changes, v1_fires, v2_fires):
    assert ("high_rate_source" in names(changes, profiler.profile)) is v1_fires
    assert ("high_rate_source" in names(changes)) is v2_fires
    if v2_fires:
        obs = [o for o in profiler_v2.profile({**BASE, **changes}, QUANTILES)["observations"]
               if o["name"] == "high_rate_source"][0]
        assert set(obs["evidence"]) == {"sload", "dur", "spkts"}
        assert obs["percentile_band"]["dur"] == "p50-p90"


def test_high_rate_never_with_single_packet_probe():
    for spkts in (0, 1, 2):
        got = names({"sload": 1e9, "dur": 0.5, "spkts": spkts, "dbytes": 0})
        assert "single_packet_probe" in got and "high_rate_source" not in got


def test_http_large_body_uses_dbytes_p90():
    threshold = profiler_v2.large_body_threshold(QUANTILES)
    assert threshold == QUANTILES["bins"]["dbytes"]["edges"][-1] == 50996.0
    assert "http_large_body" in names({"res_bdy_len": 1}, profiler.profile)
    assert "http_large_body" not in names({"service": "http", "res_bdy_len": 1})
    assert "http_large_body" not in names({"service": "http", "res_bdy_len": 50996})
    assert "http_large_body" in names({"service": "http", "res_bdy_len": 50997})
    assert "http_large_body" not in names({"res_bdy_len": None})


def test_missing_fields_become_data_quality_flag():
    missing = {"ct_flw_http_mthd": None, "is_ftp_login": None, "ct_ftp_cmd": None}
    assert "missing_ftp_http_fields" in names(missing, profiler.profile)
    out = profiler_v2.profile({**BASE, **missing}, QUANTILES)
    assert "missing_ftp_http_fields" not in [o["name"] for o in out["observations"]]
    assert [f["name"] for f in out["data_quality_flags"]] == ["missing_ftp_http_fields"]
    assert out["rules_version"] == "v2"
    assert profiler_v2.profile(BASE, QUANTILES)["data_quality_flags"] == []


@pytest.mark.parametrize("state,dpkts", [("INT", 10), ("REQ", 10), ("RST", 10), ("CON", 0)])
def test_incomplete_handshake_tcp_only(state, dpkts):
    changes = {"state": state, "dpkts": dpkts}
    assert "incomplete_handshake" in names(changes)
    assert "incomplete_handshake" in names({**changes, "proto": "udp"}, profiler.profile)
    assert "incomplete_handshake" not in names({**changes, "proto": "udp"})
    assert "incomplete_handshake" not in names({**changes, "proto": None})
    obs = [o for o in profiler_v2.profile({**BASE, **changes}, QUANTILES)["observations"]
           if o["name"] == "incomplete_handshake"][0]
    assert obs["evidence"]["proto"] == "tcp"


def test_other_rules_and_order_unchanged():
    changes = {"dbytes": 0, "dpkts": 0, "spkts": 2, "dur": 0.0005, "service": "dns", "ct_srv_src": 12,
               "sttl": 254, "ct_src_ltm": 9, "is_sm_ips_ports": 1, "sbytes": 100000}
    v1 = profiler.profile({**BASE, **changes}, QUANTILES)
    v2 = profiler_v2.profile({**BASE, **changes}, QUANTILES)
    assert [o["name"] for o in v2["observations"]] == [o["name"] for o in v1["observations"]]
    assert v2["observations"] == v1["observations"]
    assert v2["deviating_features"] == v1["deviating_features"]
    order = [profiler.OBSERVATION_NAMES.index(o["name"]) for o in v2["observations"]]
    assert order == sorted(order)


def test_v1_output_has_no_new_keys():
    assert set(profiler.profile(BASE, QUANTILES)) == {"observations", "deviating_features"}


@pytest.mark.parametrize("key", sorted(FORBIDDEN))
def test_forbidden_keys(key):
    with pytest.raises(ForbiddenFeatureError):
        profiler_v2.profile({**BASE, key: 1}, QUANTILES)
