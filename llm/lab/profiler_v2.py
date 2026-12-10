"""Luật profiler v2 (tùy chọn, ``llm/lab/protocol.v5.json`` mục ``profiler_rules_v2``).

Chạy ``llm.lab.profiler.profile`` (v1) rồi sửa đúng bốn luật; ``deviating_features`` và mọi luật khác giữ nguyên.
Mặc định của lab vẫn là v1; chỉ variant có ``profiler_rules: "v2"`` (R12, R14) dùng hàm này.

- ``high_rate_source``: sload > p90 train VÀ band dur khác ``<=p10``/``missing`` VÀ spkts >= 3.
- ``http_large_body``: res_bdy_len > p90 train của dbytes (mốc cuối của bins dbytes). Quantile có điều kiện
  res_bdy_len > 0 chưa có trong train-quantiles nên dùng mốc tất định này (xem protocol).
- ``missing_ftp_http_fields``: chuyển từ ``observations`` sang ``data_quality_flags``.
- ``incomplete_handshake``: chỉ khi proto == "tcp".
"""
from __future__ import annotations

from typing import Any, Mapping

from llm.lab import profiler as v1

RULES_VERSION = "v2"
DATA_QUALITY = ("missing_ftp_http_fields",)
MIN_RATE_PACKETS = 3
LARGE_BODY_REFERENCE = "dbytes"
_ORDER = {name: i for i, name in enumerate(v1.OBSERVATION_NAMES)}


def _edges(quantiles: Mapping[str, Any], name: str) -> list[float]:
    spec = v1._bins(quantiles).get(name)
    if not isinstance(spec, Mapping) or spec.get("kind") != "num" or not spec.get("edges"):
        raise ValueError(f"Thiếu bins số của {name} trong quantiles")
    return [float(x) for x in spec["edges"]]


def large_body_threshold(quantiles: Mapping[str, Any]) -> float:
    """p90 train của dbytes (edges[-1] luôn là p90, xem docstring profiler v1)."""
    return _edges(quantiles, LARGE_BODY_REFERENCE)[-1]


def _observation(name: str, features: Mapping[str, Any], evidence_names, quantiles) -> dict:
    bands = {}
    for f in evidence_names:
        spec = v1._bins(quantiles).get(f)
        if isinstance(spec, Mapping) and spec.get("kind") == "num" and spec.get("edges"):
            bands[f] = v1.band(features.get(f), spec["edges"])
    return {"name": name, "evidence": {f: features.get(f) for f in evidence_names}, "percentile_band": bands}


def profile(features: Mapping[str, Any], quantiles: Mapping[str, Any]) -> dict:
    base = v1.profile(features, quantiles)  # kiểm key cấm ở đây
    by_name = {o["name"]: o for o in base["observations"]}

    if "high_rate_source" in by_name:
        dur_band = v1.band(features.get("dur"), _edges(quantiles, "dur"))
        spkts = v1.number(features.get("spkts"))
        if dur_band in ("<=p10", "missing") or spkts is None or spkts < MIN_RATE_PACKETS:
            del by_name["high_rate_source"]
        else:
            by_name["high_rate_source"] = _observation("high_rate_source", features, ["sload", "dur", "spkts"],
                                                       quantiles)

    by_name.pop("http_large_body", None)
    body = v1.number(features.get("res_bdy_len"))
    if body is not None and body > large_body_threshold(quantiles):
        by_name["http_large_body"] = _observation("http_large_body", features, ["res_bdy_len"], quantiles)

    if "incomplete_handshake" in by_name:
        proto = features.get("proto")
        if proto != "tcp":
            del by_name["incomplete_handshake"]
        else:
            old = by_name["incomplete_handshake"]
            by_name["incomplete_handshake"] = _observation(
                "incomplete_handshake", features, ["proto"] + list(old["evidence"]), quantiles)

    flags = [by_name.pop(name) for name in DATA_QUALITY if name in by_name]
    observations = sorted(by_name.values(), key=lambda o: _ORDER[o["name"]])
    return {"observations": observations, "deviating_features": base["deviating_features"],
            "data_quality_flags": flags, "rules_version": RULES_VERSION}


def profile_for(rules: str | None):
    """Hàm profile theo phiên bản luật: None/"v1" -> profiler v1 (mặc định), "v2" -> hàm này."""
    if rules in (None, "v1"):
        return v1.profile
    if rules == RULES_VERSION:
        return profile
    raise ValueError("profiler_rules không hỗ trợ: " + str(rules))
