"""Cổng phát hành v1.0.0, phần tải (deployment/release-gate/protocol.v1.json, parts.load).

Hai lượt replay 1.000 event validation qua uvicorn trên cùng runner: baseline (shadow, 20 event/s)
và stress (production #132, 22 event/s). Chỉ chạy trong workflow release-gate (SOC_RELEASE_GATE=1):
phép đo cần vài phút và không chạy trên máy cá nhân hay job ci thường.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deployment"))
import release_gate  # noqa: E402

GATE = os.environ.get("SOC_RELEASE_GATE", "").strip() == "1"
REQUIRE_FIXTURE = os.environ.get("SOC_RELEASE_GATE_REQUIRE_FIXTURE", "").strip() == "1"


def test_protocol_load_runs_are_declared():
    """Kiểm tĩnh (luôn chạy): cấu hình lượt đo đúng như protocol đã khai báo."""
    runs = release_gate.protocol()["parts"]["load"]["runs"]
    assert [r["name"] for r in runs] == ["baseline", "stress"]
    assert runs[0]["configuration"] == "shadow" and runs[1]["configuration"] == "production"
    assert runs[1]["rate_events_per_s"] == pytest.approx(1.1 * runs[0]["rate_events_per_s"])
    assert runs[0]["events"] == runs[1]["events"] == 1000


def test_percentile_is_nearest_rank():
    assert release_gate.pct([], 0.95) is None
    assert release_gate.pct([5.0], 0.95) == 5.0
    values = [float(i) for i in range(1, 101)]
    assert release_gate.pct(values, 0.95) == 95.0 and release_gate.pct(values, 0.5) == 50.0
    assert release_gate.pct([1.0, 2.0, 3.0], 0.5) == 2.0


@pytest.fixture(scope="module")
def load_report(tmp_path_factory):
    if not GATE:
        pytest.skip("Chỉ chạy trong workflow release-gate (SOC_RELEASE_GATE=1)")
    tmp = tmp_path_factory.mktemp("rg-load")
    fixture, source = release_gate.resolve_fixture(tmp / "fixture")
    if fixture is None:
        if REQUIRE_FIXTURE:
            pytest.fail(source)
        pytest.skip(source)
    out = Path(os.environ.get("SOC_RELEASE_GATE_OUT", "").strip() or tmp / "out")
    return release_gate.run_load(out, fixture, source)


@pytest.mark.parametrize("criterion", ["min_samples", "L1_integrity", "L2_stress_valid",
                                       "L3_relative_regression", "L4_product_target"])
def test_load_criterion(load_report, criterion):
    verdict = load_report["verdict"]
    assert verdict["criteria"][criterion], {k: verdict[k] for k in verdict if k != "criteria"}


def test_load_stress_used_production_configuration(load_report):
    """Stress phải chạy bundle seed 42 (#132); fallback sang shadow thì gate không được ghi pass."""
    assert not load_report["notes"], load_report["notes"]
    stress = load_report["runs"][1]
    assert [m for m, _ in stress["model_version"]] == ["v0.2.0-baseline-seed-42"]
    assert [m for m, _ in load_report["runs"][0]["model_version"]] == ["v0.2.0_f2_optimized"]
