"""Biểu đồ feature lệch so với phân vị train (đề xuất v1.0.0-C): hàm tính lệch, bảng phân vị, API."""
from __future__ import annotations

import json
import math
import re

import pytest

from app.backend.services.feature_deviation import (
    EXCLUDED_FEATURES,
    QUANTILES_PATH,
    build_quantile_table,
    compute_deviation,
    load_quantiles,
    parse_value,
    reference_scale,
)

TABLE = {
    "schema": "soc-train-feature-quantiles-v1",
    "split": "train",
    "features": {
        "sload": {"p10": 1.0e4, "p50": 5.0e5, "p90": 2.0e6},
        "dur": {"p10": 0.001, "p50": 0.03, "p90": 1.1},
        "sbytes": {"p10": 100.0, "p50": 1500.0, "p90": 9000.0},
        "sttl": {"p10": 31.0, "p50": None, "p90": 31.0},
    },
}


def _row(result, name):
    return next(r for r in result["top"] if r["feature"] == name)


# ------------------------------------------------------------------ parse_value
@pytest.mark.parametrize("raw,expected", [
    (0, (0.0, None)), (3.5, (3.5, None)), ("12", (12.0, None)),
    (None, (None, "missing")), ("", (None, "missing")), ("  ", (None, "missing")),
    ("abc", (None, "invalid")), (True, (None, "invalid")), (float("nan"), (None, "invalid")),
    (float("inf"), (None, "invalid")), ([1], (None, "invalid")),
])
def test_parse_value(raw, expected):
    assert parse_value(raw) == expected


# ------------------------------------------------------------------ cách tính lệch
def test_above_p90_and_below_p10_are_flagged_with_direction():
    result = compute_deviation({"sload": 9.0e8, "dur": 0.0, "sbytes": 1500}, TABLE, top=4)
    assert _row(result, "sload")["side"] == "above_p90"
    assert _row(result, "dur")["side"] == "below_p10"
    assert _row(result, "sbytes")["side"] == "within"
    assert _row(result, "sbytes")["deviation"] == 0.0
    assert [r["feature"] for r in result["top"]][:2] == ["sload", "dur"]
    assert result["summary"]["outside_band"] == 2


def test_reference_scale():
    assert reference_scale({"inner_edges": [0.0, 0.0, 4.0, 9.0]}) == pytest.approx(0.4)
    assert reference_scale({"p10": 0.0, "p50": None, "p90": 0.0}) == 1.0
    assert reference_scale(TABLE["features"]["dur"]) == pytest.approx(0.0001)


def test_deviation_is_in_band_widths_on_asinh_scale():
    # Một độ rộng dải (thang asinh(x/s)) phía trên p90 -> deviation = 1.
    q = TABLE["features"]["sbytes"]
    s = reference_scale(q)
    width = math.asinh(q["p90"] / s) - math.asinh(q["p10"] / s)
    value = s * math.sinh(math.asinh(q["p90"] / s) + width)
    row = _row(compute_deviation({"sbytes": value}, TABLE), "sbytes")
    assert row["deviation"] == pytest.approx(1.0, abs=1e-6)
    assert row["u_p90"] == pytest.approx(1.0)


def test_below_p10_is_not_capped_in_code_but_bounded_for_nonnegative_values():
    # Docstring: code không cắt độ lệch; với x >= 0 độ lệch dưới p10 có trần T(p10) / w, đạt khi x = 0.
    q = TABLE["features"]["sbytes"]
    s = reference_scale(q)
    width = max(math.asinh(q["p90"] / s) - math.asinh(q["p10"] / s), math.log(2.0))
    bound = math.asinh(q["p10"] / s) / width
    at_zero = _row(compute_deviation({"sbytes": 0}, TABLE), "sbytes")
    assert at_zero["side"] == "below_p10"
    assert at_zero["deviation"] == pytest.approx(bound, abs=1e-6)
    near = _row(compute_deviation({"sbytes": 1}, TABLE), "sbytes")
    assert 0 < near["deviation"] < bound
    # Giá trị âm (nếu có) vượt trần đó: không có cắt ở phía dưới.
    negative = _row(compute_deviation({"sbytes": -1000}, TABLE), "sbytes")
    assert negative["deviation"] > bound
    # p10 = 0: không giá trị không âm nào nằm dưới p10.
    zero_p10 = {**TABLE, "features": {"x": {"p10": 0.0, "p50": 1.0, "p90": 5.0}}}
    assert _row(compute_deviation({"x": 0}, zero_p10), "x")["side"] == "within"


def test_small_valued_feature_near_zero_is_below_p10():
    # dur gần 0 phải hiện rõ là dưới p10 dù giá trị tuyệt đối rất nhỏ (thang không phụ thuộc đơn vị).
    row = _row(compute_deviation({"dur": 0.000011}, TABLE), "dur")
    assert row["side"] == "below_p10" and row["deviation"] > 0.3


@pytest.mark.parametrize("value", [0.0, 3.0, 50.0, 1.0e5])
def test_deviation_does_not_depend_on_feature_units(value):
    # Đổi đơn vị (nhân 10^4 cả giá trị lẫn phân vị) không đổi độ lệch hay vị trí trên trục.
    table = {"features": {"a": {"p10": 10.0, "p50": 40.0, "p90": 1000.0},
                          "b": {"p10": 1.0e5, "p50": 4.0e5, "p90": 1.0e7}}}
    result = compute_deviation({"a": value, "b": value * 1.0e4}, table)
    a, b = _row(result, "a"), _row(result, "b")
    for key in ("deviation", "u_value", "u_p50", "u_p90"):
        assert a[key] == pytest.approx(b[key], abs=1e-6)
    assert a["side"] == b["side"]


def test_degenerate_band_uses_floor_width():
    above = _row(compute_deviation({"sttl": 254}, TABLE), "sttl")
    assert above["degenerate_band"] is True and above["width_floored"] is True and above["side"] == "above_p90"
    assert above["deviation"] == pytest.approx((math.asinh(2540 / 31) - math.asinh(10)) / math.log(2), abs=1e-6)
    same = _row(compute_deviation({"sttl": 31}, TABLE), "sttl")
    assert same["side"] == "within" and same["deviation"] == 0.0
    assert same["p50"] is None and same["u_p50"] is None


def test_narrow_band_is_floored_but_not_degenerate():
    table = {"features": {"c": {"inner_edges": [1.0, 2.0], "p10": 1.0, "p50": None, "p90": 2.0}}}
    row = _row(compute_deviation({"c": 8}, table), "c")
    assert row["degenerate_band"] is False and row["width_floored"] is True
    assert 0 < row["u_p90"] < 1 and row["side"] == "above_p90"


def test_missing_and_invalid_are_listed_not_drawn_as_zero():
    result = compute_deviation({"sload": None, "dur": "abc", "sbytes": float("nan")}, TABLE)
    drawn = {r["feature"] for r in result["top"]}
    assert drawn == set()
    assert result["summary"]["missing"] == ["sload", "sttl"]
    assert result["summary"]["invalid"] == ["dur", "sbytes"]
    assert result["summary"]["evaluated"] == 0


def test_no_features_at_all():
    result = compute_deviation(None, TABLE)
    assert result["top"] == [] and result["summary"]["missing"] == list(TABLE["features"])


def test_labels_are_ignored():
    base = {"sload": 9.0e8, "dur": 0.0}
    leaked = {**base, "label": 1, "attack_cat": "Exploits"}
    assert compute_deviation(base, TABLE) == compute_deviation(leaked, TABLE)


def test_top_limit_ordering_and_clipping():
    result = compute_deviation({"sload": 1.0e30, "dur": 0.0005, "sbytes": 1500, "sttl": 31}, TABLE, top=2)
    assert [r["feature"] for r in result["top"]] == ["sload", "dur"]
    sload = _row(result, "sload")
    assert sload["clipped"] == "high" and result["axis"]["u_max"] == 5.0
    assert _row(result, "dur")["clipped"] is None
    assert result["axis"]["u_min"] <= -0.75


# ------------------------------------------------------------------ bảng phân vị đã commit
def test_committed_quantile_table_is_consistent():
    table = load_quantiles()
    assert table["split"] == "train"
    assert re.fullmatch(r"[0-9a-f]{64}", table["source_sha256"])
    assert table["features"], "bảng phân vị rỗng"
    for name, q in table["features"].items():
        assert name not in EXCLUDED_FEATURES
        assert name not in {"label", "attack_cat", "srcip", "dstip", "stime", "ltime"}
        edges = q["inner_edges"]
        assert edges == sorted(set(edges))
        assert q["p10"] == edges[0] and q["p90"] == edges[-1]
        if len(edges) == 9:
            assert q["p50"] == edges[4]
        else:
            assert q["p50"] is None


def test_build_quantile_table_from_reference():
    reference = {
        "columns": ["sport", "proto", "dur", "dbytes", "label_free"],
        "bins": {
            "sport": {"kind": "num", "edges": [1.0, 2.0]},
            "proto": {"kind": "cat", "top": ["tcp"]},
            "dur": {"kind": "num", "edges": [float(i) for i in range(1, 10)]},
            "dbytes": {"kind": "num", "edges": [0.0, 5.0, 9.0]},
            "label_free": {"kind": "num", "edges": []},
        },
        "train_missing_rate": {"dbytes": 0.25},
        "train_rows": 10,
    }
    table = build_quantile_table(reference, source="unit", source_sha256="0" * 64)
    assert set(table["features"]) == {"dur", "dbytes"}
    assert table["features"]["dur"]["p50"] == 5.0
    assert table["features"]["dbytes"] == {"p10": 0.0, "p50": None, "p90": 9.0,
                                           "inner_edges": [0.0, 5.0, 9.0], "train_missing_rate": 0.25}


def test_committed_table_matches_file_bytes():
    raw = QUANTILES_PATH.read_text(encoding="utf-8")
    assert json.loads(raw) == load_quantiles()
    assert not re.search(r"/(Users|Volumes|private|root)/", raw)


# ------------------------------------------------------------------ API
def test_api_returns_deviation_for_alert(client, sample_event):
    alert = client.post("/api/v1/events", json=sample_event).json()
    res = client.get(f"/api/v1/alerts/{alert['alert_id']}/feature-deviation?top=5")
    assert res.status_code == 200
    body = res.json()
    assert body["alert_id"] == alert["alert_id"] and body["event_id"] == sample_event["event_id"]
    assert len(body["top"]) == 5
    assert all(r["side"] != "within" for r in body["top"])
    sides = {r["feature"]: r["side"] for r in body["top"]}
    assert sides.get("dur") == "below_p10"
    assert sides.get("sttl") == "above_p90"
    # Event mẫu chỉ có 10 feature: phần còn lại phải là "không có dữ liệu", không phải 0.
    assert "sload" in body["summary"]["missing"]
    assert body["reference"]["split"] == "train"
    assert "score" not in body and "attack_cat" not in json.dumps(body)


def test_api_unknown_alert_and_bounds(client):
    assert client.get("/api/v1/alerts/alt-missing/feature-deviation").status_code == 404
    assert client.get("/api/v1/alerts/alt-missing/feature-deviation?top=0").status_code == 422
    assert client.get("/api/v1/alerts/alt-missing/feature-deviation?top=99").status_code == 422


def test_api_requires_reader(client, override_settings, sample_event):
    alert = client.post("/api/v1/events", json=sample_event).json()
    override_settings(auth_mode="keys", auth_tokens="reader:r-user:reader-token-0123456789", api_key="",
                      ingest_api_key="", worker_api_key="")
    url = f"/api/v1/alerts/{alert['alert_id']}/feature-deviation"
    assert client.get(url).status_code == 401
    ok = client.get(url, headers={"Authorization": "Bearer reader-token-0123456789"})
    assert ok.status_code == 200
