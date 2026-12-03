"""
Tests bắt buộc cho v0.5.0-D — Đánh giá brief và user A/B.

Ca kiểm thử theo checklist Issue #41:
- GT/attack_cat không vào prompt/retrieval query
- Missing/timeout tính vào denominator
- Citation kiểm support ngữ nghĩa / invented IP là critical fail
- Rubric pass rule đúng frozen criteria, không đổi threshold sau khi thấy kết quả
"""
import json
from pathlib import Path

import pytest

from llm.input_validation import load_job, UnsafeJobError
from llm.retrieval import DEFAULT_CORPUS, Retriever
from llm.worker import BriefWorker


# ---------------------------------------------------------------------------
# NHÓM 1: GT/attack_cat KHÔNG được vào job / payload
# ---------------------------------------------------------------------------

class TestForbiddenLabels:
    """Job chứa nhãn ground_truth/attack_cat/label phải bị từ chối trước LLM."""

    @pytest.mark.parametrize("bad_key", [
        "ground_truth", "attack_cat", "label", "target",
        "Ground_Truth", "ATTACK_CAT",  # case-insensitive
    ])
    def test_forbidden_key_in_evidence_is_rejected(self, tmp_path, bad_key):
        """Trường nhãn trong allowed_evidence bị UnsafeJobError."""
        job_data = {
            "job_id": "test-forbidden-001",
            "run_id": "test-run-001",
            "event_id": "test-event-001",
            "alert_id": "test-alert-001",
            "allowed_evidence": {
                "features": {"proto": "tcp", "sbytes": 100},
                bad_key: "should_not_reach_llm",
            },
            "prediction": {"binary_prediction": 1, "score": 0.9, "model_version": "test"},
            "priority": "High",
        }
        with pytest.raises(UnsafeJobError, match="trường nhãn bị cấm"):
            from llm.input_validation import validate_job
            validate_job(job_data)

    def test_forbidden_key_nested_in_features_is_rejected(self):
        """Nhãn lồng trong nested dict cũng bị từ chối."""
        from llm.input_validation import validate_job
        job_data = {
            "job_id": "test-forbidden-002", "run_id": "test-run-002",
            "event_id": "test-event-002", "alert_id": "test-alert-002",
            "allowed_evidence": {
                "features": {"proto": "tcp", "attack_cat": "Generic"},
            },
            "prediction": {"binary_prediction": 1, "score": 0.9, "model_version": "test"},
            "priority": "High",
        }
        with pytest.raises(UnsafeJobError):
            validate_job(job_data)

    def test_uc_fixtures_have_no_forbidden_keys(self):
        """4 fixtures UC-01..UC-04 không có trường nhãn — load thành công."""
        fixture_dir = Path("tests/llm/fixtures")
        for uc in ["uc01", "uc02", "uc03", "uc04"]:
            fp = fixture_dir / f"brief_job.{uc}.json"
            if not fp.exists():
                pytest.skip(f"Fixture {fp} not found")
            job = load_job(fp)  # không raise → pass
            # Kiểm thêm: prediction không lộ binary_prediction trong evidence
            evidence_text = json.dumps(job.allowed_evidence)
            assert "attack_cat" not in evidence_text.lower()
            assert "ground_truth" not in evidence_text.lower()


# ---------------------------------------------------------------------------
# NHÓM 2: Failure cases tính vào denominator, không bị loại khỏi mẫu số
# ---------------------------------------------------------------------------

class TestDenominatorIntegrity:
    """Brief lỗi/timeout phải nằm trong mẫu số, không cherry-pick success."""

    def test_failure_result_has_error_code_and_counts_in_denominator(self):
        """Worker trả BriefResultInput với status=failure; caller không được loại."""
        job = load_job(Path("tests/llm/fixtures/brief_job.dev.json"))

        class AlwaysFailGenerator:
            model_version = "test-always-fail"
            def generate(self, payload: str) -> str:
                return '{"invalid": "json structure missing required fields"}'

        result = BriefWorker(Retriever(DEFAULT_CORPUS), AlwaysFailGenerator()).process(job)
        # Phải trả về failure, không raise exception
        assert result.status == "failure"
        assert result.error_code is not None
        assert result.error_code != ""
        # summary không được rỗng (phải có thông báo thay thế)
        assert result.summary.strip() != ""

    def test_no_evidence_failure_has_code(self, tmp_path):
        """ERR_RETRIEVAL_NO_GUIDANCE vẫn trả BriefResultInput hợp lệ khi corpus không có bước nào."""
        job = load_job(Path("tests/llm/fixtures/brief_job.dev.json"))
        # Corpus có heading ID ASCII hợp lệ nhưng không có "### Bước xác minh development"
        empty_guidance = tmp_path / "no-guidance.md"
        empty_guidance.write_text(
            "## network-incident\nSome general text without checklist steps.\n",
            encoding="utf-8"
        )

        class DummyGen:
            model_version = "test-dummy"
            def generate(self, payload): return '{}'

        result = BriefWorker(Retriever(empty_guidance), DummyGen()).process(job)
        assert result.status == "failure"
        assert result.error_code in {"ERR_RETRIEVAL_NO_EVIDENCE", "ERR_RETRIEVAL_NO_GUIDANCE"}


# ---------------------------------------------------------------------------
# NHÓM 3: Critical errors — invented IP, unconfirmed unit, unsupported step
# ---------------------------------------------------------------------------

class TestCriticalErrorsAreFails:
    """Các critical error phải bị bắt và trả về failure, không phải success."""

    @pytest.mark.parametrize("change,expected_error", [
        ("ip", "ERR_LLM_INVENTED_IP"),
        ("unit", "ERR_LLM_UNCONFIRMED_UNIT"),
        ("unsupported", "ERR_LLM_UNSUPPORTED_STEP"),
        ("duplicate", "ERR_LLM_DUPLICATE_STEP"),
    ])
    def test_critical_regression_is_failure_not_success(self, change, expected_error):
        """Tái dùng CandidateGenerator từ test_quality để đảm bảo rubric frozen."""
        import sys
        sys.path.insert(0, "tests/llm")

        from llm.input_validation import load_job as _lj
        from llm.retrieval import DEFAULT_CORPUS as _c, Retriever as _R
        from llm.worker import BriefWorker as _BW
        import json as _j

        class _CG:
            model_version = "fake-eval-test"
            def __init__(self, change=None): self.change = change
            def generate(self, payload):
                data = _j.loads(payload)
                step = data["allowed_checklist_items"][0]
                source = step.rsplit("[", 1)[1].rstrip("]")
                brief = {"summary": "Quan sát giá trị dur; đơn vị chưa xác nhận.",
                         "checklist": [step], "uncertainty": "Thiếu ngữ cảnh.",
                         "source_references": [source]}
                if self.change == "unsupported":
                    brief["checklist"] = [f"Sửa cấu hình ML ngay [{source}]"]
                if self.change == "unit":
                    brief["summary"] = "Thời lượng là 0.25 giây."
                if self.change == "ip":
                    brief["summary"] = "IP nguồn là 192.0.2.77."
                if self.change == "duplicate":
                    brief["checklist"] = [step, step]
                return _j.dumps(brief)

        job = _lj(Path("tests/llm/fixtures/brief_job.dev.json"))
        result = _BW(_R(_c), _CG(change)).process(job)
        assert result.status == "failure", f"Expected failure for {change}, got success"
        assert result.error_code == expected_error


# ---------------------------------------------------------------------------
# NHÓM 4: Rubric frozen — không được thay đổi threshold sau khi thấy kết quả
# ---------------------------------------------------------------------------

class TestEvaluationProposalIntegrity:
    """Tài liệu đề xuất không được giả thành xác nhận của người review."""

    def test_decision_proposal_does_not_claim_human_confirmation(self):
        proposal = json.loads(Path("llm/evaluation/review-proposal.v2.json").read_text(encoding="utf-8"))
        assert proposal["status"] == "proposed" and proposal["acceptance"] is False
        assert all(d["confirmed_by"] is None and d["evidence"] is None for d in proposal["decisions"].values())

    def test_answer_keys_are_proposed_and_bound_to_synthetic_fixtures(self):
        """Chưa có approval; hashes pin đúng fixture, không tự ghi lock_date."""
        ak = Path("llm/reports/v0.5.0-D-evaluation/answer-keys.json")
        assert ak.exists(), f"Answer keys file missing: {ak}"
        data = json.loads(ak.read_text(encoding="utf-8"))
        import hashlib
        assert data["status"] == "proposed_synthetic_development_not_final"
        assert data["confirmed_by"] is None and data["confirmed_at"] is None
        assert "lock_date" not in data
        for case in data["cases"].values():
            path = Path("tests/llm/fixtures") / case["fixture_file"]
            assert hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == case["fixture_sha256"]
        # Kiểm tra có đủ 4 cases
        assert len(data.get("cases", {})) == 4, "Phải có đúng 4 answer keys (UC-01..UC-04)"

    def test_rubric_pass_rate_denominator_includes_failures(self):
        """brief_pass_rate = n_pass / TOTAL (không phải n_pass / n_success)."""
        report = Path("llm/reports/v0.5.0-D-evaluation/rubric-eval-pilot.json")
        if not report.exists():
            pytest.skip("Rubric eval report not generated yet")
        data = json.loads(report.read_text(encoding="utf-8"))
        metrics = data["metrics"]["brief_pass_rate"]
        # denominator phải bằng total_cases (bao gồm cả failure)
        total = data["sample"]["total_cases"]
        assert metrics["denominator"] == total, (
            f"brief_pass_rate denominator={metrics['denominator']} "
            f"nhưng total_cases={total}; failure cases bị loại khỏi mẫu số!"
        )

    @pytest.mark.parametrize("uc_fixture", [
        "brief_job.uc01.json", "brief_job.uc02.json",
        "brief_job.uc03.json", "brief_job.uc04.json",
    ])
    def test_uc_fixture_loads_and_validates(self, uc_fixture):
        """UC fixtures phải load được và không chứa nhãn."""
        fp = Path("tests/llm/fixtures") / uc_fixture
        if not fp.exists():
            pytest.skip(f"{uc_fixture} not found")
        job = load_job(fp)
        assert job.job_id.startswith("eval-job-uc"), f"job_id nên bắt đầu eval-job-uc: {job.job_id}"
        assert job.priority in {"Critical", "High", "Medium", "Low", "Unscored"}
        # binary_prediction không được là ground truth label
        bp = job.prediction.get("binary_prediction")
        assert bp in {0, 1, None}, f"binary_prediction không hợp lệ: {bp}"
