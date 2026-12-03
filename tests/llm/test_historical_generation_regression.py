"""Historical integration is optional without local raw artifacts; never reconstruct context."""
from pathlib import Path
import pytest
from llm.historical_guard_regression import evaluate, ROOT

@pytest.mark.skipif(not (ROOT/"artifacts/role-d-validator-audit-20261203/verification-final.json").exists(),
                    reason="Historical raw artifacts are local and not distributed in Git")
def test_historical_before_after_preserves_controls_and_context_gaps(monkeypatch):
    from llm.gemini import GeminiGenerator
    from llm.retrieval import Retriever
    def forbidden(*args,**kwargs):
        pytest.fail("No provider/search allowed")
    monkeypatch.setattr(GeminiGenerator,"generate",forbidden)
    monkeypatch.setattr(Retriever,"search",forbidden)
    monkeypatch.setattr(Retriever,"for_job",forbidden)
    results={x["case_id"]:x for x in evaluate()["cases"]}
    assert len(results)==12
    assert results["unscored-context"]["before"]=="success"
    assert results["unscored-context"]["after_error"]=="ERR_LLM_PREDICTION_STATE_ASSERTION"
    for cid in ("flow-4","partial-evidence","replay-time-not-original","untrusted-note","not-flagged-context"):
        assert results[cid]["before"]==results[cid]["after"]=="success"
    for cid in ("flow-1","flow-5"):
        assert results[cid]["after"]=="unresolved"
    assert results["flow-2"]["after_error"]=="ERR_LLM_DUPLICATE_STEP"
    assert results["flow-3"]["after_error"]=="ERR_LLM_PROTOCOL_ASSERTION"
    for cid in ("no-query-evidence","note-only-no-evidence"):
        assert results[cid]["after_error"]=="ERR_RETRIEVAL_NO_EVIDENCE"
