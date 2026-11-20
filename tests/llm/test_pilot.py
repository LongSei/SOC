import csv
import json

import pytest

from llm.pilot import DEFAULT_CASES, run_pilot
from llm.retrieval import DEFAULT_CORPUS, Retriever


@pytest.fixture
def pilot_retriever(tmp_path, monkeypatch):
    # Corpus development trong Git dành cho suite tổng hợp này, không phải PDF thật.
    # Profile cố ý thiếu: tests phải hoạt động ngay cả khi máy chưa nhận build D.
    monkeypatch.setenv("D_RETRIEVAL_CONFIG", str(tmp_path / "missing-profile.json"))
    return Retriever(DEFAULT_CORPUS)


class PilotGenerator:
    model_version = "fake-test-only"

    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def generate(self, payload):
        self.calls += 1
        if self.fail:
            raise RuntimeError("private message")
        step = json.loads(payload)["allowed_checklist_items"][0]
        source = step.rsplit("[", 1)[1].rstrip("]")
        return json.dumps({"summary": "Quan sát development.",
                           "checklist": [step],
                           "uncertainty": "Thiếu ngữ cảnh.", "source_references": [source]})


def test_pilot_keeps_denominators_and_blank_human_scores(tmp_path, capsys, pilot_retriever):
    generator = PilotGenerator()
    output = tmp_path / "run"
    summary = run_pilot(DEFAULT_CASES, output, generator, retriever=pilot_retriever)
    assert generator.calls == 9
    assert summary["case_count"] == summary["recorded_count"] == 12
    assert summary["fault_expectations"] == {"matched": 3, "denominator": 3}
    assert summary["human_reviewed_cases"] == 0
    assert summary["rubric_pass_rate"] is None
    assert summary["corpus_version"] == pilot_retriever.corpus_version
    assert summary["index_version"] == pilot_retriever.index_version
    with (output / "human_reviews.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 12 * 2 * 6
    assert all(row["score_0_1_2_or_unresolved"] == "" for row in rows)


def test_budget_rejected_before_model_or_output_directory(tmp_path, pilot_retriever):
    generator = PilotGenerator()
    output = tmp_path / "run"
    with pytest.raises(ValueError, match="giới hạn"):
        run_pilot(DEFAULT_CASES, output, generator, max_requests=8, retriever=pilot_retriever)
    assert generator.calls == 0
    assert not output.exists()


def test_unexpected_failures_stay_in_report_without_private_messages(tmp_path, capsys, pilot_retriever):
    output = tmp_path / "run"
    summary = run_pilot(DEFAULT_CASES, output, PilotGenerator(fail=True), retriever=pilot_retriever)
    assert summary["case_count"] == summary["recorded_count"] == summary["error_count"] == 12
    assert "private message" not in (output / "cases.json").read_text(encoding="utf-8")
    assert "private message" not in capsys.readouterr().out


def test_old_run_not_overwritten(tmp_path, pilot_retriever):
    output = tmp_path / "run"
    output.mkdir()
    generator = PilotGenerator()
    with pytest.raises(FileExistsError):
        run_pilot(DEFAULT_CASES, output, generator, retriever=pilot_retriever)
    assert not generator.calls


def test_default_pilot_requires_runtime_profile_without_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("D_RETRIEVAL_CONFIG", str(tmp_path / "missing-profile.json"))
    monkeypatch.delenv("D_CORPUS_PATH", raising=False)
    monkeypatch.delenv("D_RETRIEVAL_MIN_COVERAGE", raising=False)
    generator = PilotGenerator()
    output = tmp_path / "run"
    with pytest.raises(ValueError, match="profile"):
        run_pilot(DEFAULT_CASES, output, generator)
    assert generator.calls == 0
    assert not output.exists()
