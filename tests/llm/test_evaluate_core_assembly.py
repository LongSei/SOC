"""Evaluator offline kiểm câu core theo assembly đã tạo output (review #146, P2).

Fixture là recorded_result Medium gốc của #174 (id ẩn danh), tạo bởi câu core cũ
"..., mức ưu tiên trung bình.". Không gọi provider; corpus legacy-development pin hash.
"""
import copy
import json
from pathlib import Path

import pytest

from llm.evaluate import check_brief, evaluate
from llm.input_validation import validate_job
from llm.retrieval import Retriever
from llm.worker import (CORE_ASSEMBLY_CURRENT, CORE_ASSEMBLY_LEGACY, REVIEW_REQUIRED_CORE,
                        summary_context, summary_context_for)
from app.backend.models.contracts import BriefResultInput

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "llm/corpus/development.md"
FIXTURE = json.loads((ROOT / "tests/llm/fixtures/recorded_brief_medium_legacy_core.json").read_text(encoding="utf-8"))
LEGACY_MEDIUM = "Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên trung bình. "
SCORE_SENTENCE = " Điểm 0.9491 tương ứng xác suất tấn công 95%."


def recorded(prefix=None, **updates):
    result = copy.deepcopy(FIXTURE["recorded_result"])
    if prefix is not None:
        assert result["summary"].startswith(LEGACY_MEDIUM)
        result["summary"] = prefix + result["summary"][len(LEGACY_MEDIUM):]
    result.update(updates)
    return result


def job(**updates):
    value = copy.deepcopy(FIXTURE["job"])
    value.update(updates)
    return value


def run_offline(tmp_path, cases, name="run"):
    retriever = Retriever(CORPUS)
    suite = dict(corpus_version=retriever.corpus_version, k=3, retrieval=[], briefs=[
        dict(case_id=f"c{i}", expected_status="success", **case) for i, case in enumerate(cases)])
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(suite, ensure_ascii=False), encoding="utf-8")
    summary = evaluate(path, CORPUS, tmp_path / name)
    return summary, json.loads((tmp_path / name / "cases.json").read_text(encoding="utf-8"))


def test_fixture_pins_corpus_and_legacy_core():
    retriever = Retriever(CORPUS)
    result = FIXTURE["recorded_result"]
    assert result["corpus_version"] == retriever.corpus_version
    assert result["index_version"] == retriever.index_version
    assert result["summary"].startswith(LEGACY_MEDIUM)
    assert summary_context_for(validate_job(FIXTURE["job"]), CORE_ASSEMBLY_LEGACY) + " " == LEGACY_MEDIUM


def test_old_recorded_result_passes_with_inferred_legacy_assembly(tmp_path):
    summary, cases = run_offline(tmp_path, [dict(job=job(), recorded_result=recorded())])
    assert summary["status"] == "pass" and summary["provider_attempts"] == 0
    assert cases[0]["checks"]["core_summary_context"] is True
    assert cases[0]["core_assembly"] == dict(core_assembly=CORE_ASSEMBLY_LEGACY, selected_by="inferred",
                                             core_prefix_inferred_from="exact_prefix",
                                             matching_assemblies=[CORE_ASSEMBLY_LEGACY])
    assert summary["core_assembly_selection"] == {"inferred": 1}
    # Raw recorded_result không bị sửa trong output.
    assert cases[0]["result"]["summary"] == FIXTURE["recorded_result"]["summary"]


def test_old_recorded_result_passes_with_declared_provenance(tmp_path):
    summary, cases = run_offline(tmp_path, [dict(job=job(), recorded_result=recorded(),
                                                 recorded_core_assembly=CORE_ASSEMBLY_LEGACY)])
    assert summary["status"] == "pass"
    assert cases[0]["core_assembly"]["selected_by"] == "declared_provenance"
    assert cases[0]["core_assembly"]["core_prefix_inferred_from"] is None


def test_current_prefix_recorded_result_passes(tmp_path):
    current = REVIEW_REQUIRED_CORE + " "
    summary, cases = run_offline(tmp_path, [
        dict(job=job(), recorded_result=recorded(current)),
        dict(job=job(), recorded_result=recorded(current), recorded_core_assembly=CORE_ASSEMBLY_CURRENT)])
    assert summary["status"] == "pass"
    assert cases[0]["core_assembly"]["core_assembly"] == CORE_ASSEMBLY_CURRENT
    assert cases[0]["core_assembly"]["core_prefix_inferred_from"] == "exact_prefix"
    assert cases[1]["core_assembly"]["selected_by"] == "declared_provenance"


@pytest.mark.parametrize("prefix", [
    "Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên vừa. ",
    "Mô hình gắn cờ luồng này cần xem xét. ",
    "",
    LEGACY_MEDIUM + LEGACY_MEDIUM,
])
def test_unknown_or_duplicated_prefix_fails(tmp_path, prefix):
    summary, cases = run_offline(tmp_path, [dict(job=job(), recorded_result=recorded(prefix))])
    assert summary["status"] == "fail"
    assert cases[0]["checks"]["core_summary_context"] is False
    assert cases[0]["core_assembly"]["core_assembly"] is None
    assert cases[0]["core_assembly"]["selected_by"] == "no_known_exact_prefix"


@pytest.mark.parametrize("declared,prefix", [
    (CORE_ASSEMBLY_LEGACY, REVIEW_REQUIRED_CORE + " "),
    (CORE_ASSEMBLY_CURRENT, None),
])
def test_declared_assembly_mismatching_output_fails(tmp_path, declared, prefix):
    summary, cases = run_offline(tmp_path, [dict(job=job(), recorded_result=recorded(prefix),
                                                 recorded_core_assembly=declared)])
    assert summary["status"] == "fail"
    assert cases[0]["checks"]["core_summary_context"] is False
    assert cases[0]["core_assembly"]["core_assembly"] == declared


@pytest.mark.parametrize("field,value", [
    ("prompt_version", "source-brief-v7"),
    ("corpus_version", "dev-sha256:" + "0" * 64),
    ("index_version", "keyword-overlap-v1:other"),
])
def test_legacy_prefix_does_not_relax_version_checks(tmp_path, field, value):
    summary, cases = run_offline(tmp_path, [dict(job=job(), recorded_result=recorded(**{field: value}))])
    assert summary["status"] == "fail"
    assert cases[0]["checks"][field] is False
    assert cases[0]["checks"]["core_summary_context"] is True


@pytest.mark.parametrize("case", [
    dict(recorded_core_assembly="core-summary-v0-unknown"),
    dict(recorded_core_assembly=CORE_ASSEMBLY_LEGACY, drop_result=True),
])
def test_invalid_core_assembly_declaration_rejected_before_run(tmp_path, case):
    entry = dict(job=job(), recorded_result=recorded(), recorded_core_assembly=case["recorded_core_assembly"])
    if case.get("drop_result"):
        entry.pop("recorded_result")
    with pytest.raises(ValueError, match="recorded_core_assembly"):
        run_offline(tmp_path, [entry])
    assert not (tmp_path / "run").exists()


def test_live_and_default_check_use_current_assembly_only():
    retriever = Retriever(CORPUS)
    value = validate_job(FIXTURE["job"])
    legacy = BriefResultInput.model_validate(recorded())
    checks = check_brief(value, legacy, retriever.for_job(value), retriever)
    assert checks["core_summary_context"] is False
    current = BriefResultInput.model_validate(recorded(REVIEW_REQUIRED_CORE + " "))
    assert all(check_brief(value, current, retriever.for_job(value), retriever).values())


class MediumGenerator:
    model_version = "test-generator-not-provider"

    def generate(self, payload):
        data = json.loads(payload)
        step = data["allowed_checklist_items"][0]
        return json.dumps(dict(summary="Cần xác minh thêm.", checklist=[step], uncertainty="Chưa có kết luận.",
                               source_references=[step.rsplit("[", 1)[1][:-1]]))


def test_live_output_uses_current_prefix(tmp_path):
    retriever = Retriever(CORPUS)
    suite = dict(corpus_version=retriever.corpus_version, k=3, retrieval=[], briefs=[
        dict(case_id="live", job=job(), expected_status="success",
             recorded_result=recorded(), recorded_core_assembly=CORE_ASSEMBLY_LEGACY)])
    path = tmp_path / "live.json"
    path.write_text(json.dumps(suite, ensure_ascii=False), encoding="utf-8")
    summary = evaluate(path, CORPUS, tmp_path / "live", generator=MediumGenerator(), max_requests=1, mode="live")
    case = json.loads((tmp_path / "live/cases.json").read_text(encoding="utf-8"))[0]
    assert summary["status"] == "pass" and summary["provider_attempts"] == 1
    assert case["result"]["summary"].startswith(REVIEW_REQUIRED_CORE + " ")
    assert case["core_assembly"]["selected_by"] == "live_current_worker"
    assert case["core_assembly"]["core_assembly"] == CORE_ASSEMBLY_CURRENT


def test_non_medium_prefix_identical_across_assemblies_is_recorded(tmp_path):
    high = "Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên cao. "
    summary, cases = run_offline(tmp_path, [dict(job=job(priority="High"), recorded_result=recorded(high))])
    assert summary["status"] == "pass"
    assert cases[0]["core_assembly"]["core_prefix_inferred_from"] == "exact_prefix_identical_across_assemblies"
    assert cases[0]["core_assembly"]["matching_assemblies"] == [CORE_ASSEMBLY_CURRENT, CORE_ASSEMBLY_LEGACY]


@pytest.mark.parametrize("assembly,prefix", [
    (CORE_ASSEMBLY_LEGACY, None),
    (CORE_ASSEMBLY_CURRENT, REVIEW_REQUIRED_CORE + " "),
])
@pytest.mark.parametrize("with_score_field", [True, False])
def test_score_never_enters_core_and_score_sentence_fails_per_assembly(tmp_path, assembly, prefix, with_score_field):
    """Câu core của mỗi assembly không phụ thuộc trường score; câu diễn giải score do model viết bị chặn."""
    value = job()
    if not with_score_field:
        value["prediction"] = {k: v for k, v in value["prediction"].items() if k != "score"}
    checked = validate_job(value)
    assert "0.9491" not in summary_context_for(checked, assembly)
    assert summary_context_for(checked, assembly) == summary_context(checked, legacy=assembly == CORE_ASSEMBLY_LEGACY)
    plain = recorded(prefix)
    scored = recorded(prefix)
    scored["summary"] += SCORE_SENTENCE
    summary, cases = run_offline(tmp_path, [
        dict(job=value, recorded_result=plain, recorded_core_assembly=assembly),
        dict(job=value, recorded_result=scored, recorded_core_assembly=assembly)])
    assert cases[0]["passed"] is True
    assert cases[1]["passed"] is False
    assert cases[1]["checks"]["core_summary_context"] is True
    assert cases[1]["checks"]["source_step_and_safety_rules"] is False
    assert summary["status"] == "fail" and summary["case_failed"] == 1
