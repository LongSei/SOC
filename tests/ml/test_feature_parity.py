"""C13: khóa đồng nhất danh sách feature giữa bundle, adapter và contract.

Với mỗi bundle đăng ký (ml/bundle, ml/reports/*/bundles/*/seed-*, registry nếu
có): manifest.model_feature_columns == model.feature_names_in_ == cột adapter
dùng, cùng thứ tự. Chỉ đọc artifact, không train. Protocol:
ml/reports/v1.0.0-B-feature-parity/protocol.v1.json.
"""
import functools
import json
import re

import pytest

from ml import feature_parity as fp
from ml.preprocess import Preprocessor

ROOT = fp.ROOT
BUNDLES = fp.discover_bundles(ROOT)
REPORT = ROOT / "ml/reports/v1.0.0-B-feature-parity/feature-parity.json"
SIX = ["sport", "dsport", "sjit", "djit", "sintpkt", "dintpkt"]


@functools.lru_cache(maxsize=None)
def collected(bundle):
    return fp.collect_bundle(ROOT, bundle)


def test_registered_bundles_include_production_and_dec04():
    assert fp.PRODUCTION_BUNDLE in BUNDLES
    assert fp.DEC04_BUNDLE in BUNDLES


@pytest.mark.parametrize("bundle", BUNDLES)
def test_manifest_model_adapter_columns_identical(bundle):
    info = collected(bundle)
    checks = fp.bundle_checks(info, fp.canonical_columns(ROOT), fp.event_schema_columns(ROOT))
    failed = [name for name, ok in checks.items() if not ok]
    assert not failed, f"{bundle}: {failed}"
    assert info["model_feature_names_in"] == info["adapter_model_feature_columns"]


@pytest.mark.parametrize("bundle", BUNDLES)
def test_bundle_bytes_match_manifest(bundle):
    integrity = fp.artifact_integrity(ROOT / bundle)
    bad = {k: v for k, v in integrity.items() if v in ("mismatch", "missing")}
    assert not bad, f"{bundle}: {bad}"
    for name in fp.JOBLIB_ARTIFACTS:
        assert integrity.get(name) == "exact", f"{bundle}: {name} {integrity.get(name)}"
    crlf = sorted(k for k, v in integrity.items() if v == "crlf_only")
    if crlf:
        pytest.skip(
            f"{bundle}: {crlf} chỉ khác LF/CRLF so với sha256 trong manifest "
            "(lỗi line ending đã biết; #116 khôi phục đúng byte cho baseline seed-42, "
            "các seed khác chưa có PR). Test cột vẫn chạy trên bản khôi phục đã kiểm hash."
        )


def test_production_vs_dec04_difference_is_exactly_the_documented_six():
    canonical = fp.canonical_columns(ROOT)
    prod = fp.read_json(ROOT / fp.PRODUCTION_BUNDLE / "manifest.json")
    dec04 = fp.read_json(ROOT / fp.DEC04_BUNDLE / "manifest.json")
    prod_cols = prod["model_feature_columns"]
    dec_cols = dec04["model_feature_columns"]

    assert len(canonical) == 43 and dec_cols == canonical
    assert len(prod_cols) == 37
    assert [c for c in dec_cols if c not in prod_cols] == SIX
    assert [c for c in prod_cols if c not in dec_cols] == []
    assert prod["unused_A_features"] == SIX

    # Lý do loại trừ phải còn trong code đã tạo bundle production.
    legacy_extra = [
        c for c in Preprocessor.LEGACY_FORBIDDEN_COLUMNS
        if c not in Preprocessor.EVENT_43_FORBIDDEN_COLUMNS
    ]
    assert legacy_extra == ["sport", "dsport"]
    assert fp.train_py_drop_cols(ROOT) == ["sjit", "djit", "sintpkt", "dintpkt"]
    assert sorted(legacy_extra + fp.train_py_drop_cols(ROOT)) == sorted(SIX)
    assert sorted(fp.PRODUCTION_EXCLUSION_REASONS) == sorted(SIX)


def test_dec04_text_names_the_43_feature_bundle():
    text = fp.dec04_model_bundle(ROOT)
    assert text is not None and re.search(r"\b43\b", text)
    dec04 = fp.read_json(ROOT / fp.DEC04_BUNDLE / "manifest.json")
    assert dec04["model_feature_count"] == dec04["event_feature_count"] == 43
    # Bundle production (37) không phải bundle DEC04; ngưỡng DEC04 không áp cho nó.
    prod = fp.read_json(ROOT / fp.PRODUCTION_BUNDLE / "manifest.json")
    assert len(prod["model_feature_columns"]) != 43


def test_serving_scores_do_not_depend_on_column_order():
    events = fp.load_replay_events(ROOT)
    assert len(events) == 50
    for bundle in (fp.PRODUCTION_BUNDLE, fp.DEC04_BUNDLE):
        result = fp.order_invariance(ROOT, bundle, events)
        assert result["max_abs_diff_reversed"] == 0.0, result
        assert result["max_abs_diff_alphabetical"] == 0.0, result
        assert result["max_abs_diff_single_event_alphabetical_payload"] == 0.0, result


def test_committed_report_matches_current_artifacts():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    assert report["all_checks_pass"] is True
    assert report["production_vs_dec04"]["only_in_dec04"] == SIX
    assert report["production_vs_dec04"]["unexplained"] == []
    by_bundle = {b["bundle"]: b for b in report["bundles"]}
    assert sorted(by_bundle) == sorted(BUNDLES)
    keys = (
        "manifest_model_feature_columns", "model_feature_names_in",
        "preprocessor_input_columns", "adapter_model_feature_columns",
        "adapter_event_feature_columns", "adapter_strict_event_schema",
    )
    for bundle in BUNDLES:
        fresh = collected(bundle)
        for key in keys:
            assert by_bundle[bundle][key] == fresh[key], (bundle, key)


def test_committed_rescore_matches_dec04_selection():
    rescore = json.loads(
        (ROOT / "ml/reports/v1.0.0-B-feature-parity/vast-20261210/rescore-validation.json")
        .read_text(encoding="utf-8")
    )
    selection = json.loads(
        (ROOT / "ml/experiments/v0.4.0-B-threshold-sweep-v1/selection.json").read_text(encoding="utf-8")
    )
    assert rescore["bundle"] == fp.DEC04_BUNDLE
    assert rescore["threshold"] == selection["t_R"]["selected_common_threshold"] == fp.DEC04_T_R
    seed42 = {
        "V_A": next(m for m in selection["t_R"]["V_A_per_seed_metrics"] if m["seed"] == 42),
        "V_B": next(m for m in selection["t_R"]["V_B_per_seed_confirmation"] if m["seed"] == 42),
    }
    for half, expected in seed42.items():
        for key in ("TP", "FN", "FP", "TN"):
            assert rescore[half][key] == expected[key], (half, key)
    assert (rescore["all"]["FN"], rescore["all"]["FP"], rescore["all"]["rows"]) == (12, 2709, 205941)
    assert rescore["A4_pass"] is True
    assert rescore["max_abs_diff_reversed_column_order"] == 0.0
