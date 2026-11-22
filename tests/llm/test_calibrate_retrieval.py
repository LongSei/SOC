import json

import pytest

from llm.calibrate_retrieval import calibrate
from llm.retrieval import Retriever


def setup_protocol(tmp_path, corpus_bundle):
    corpus, body = corpus_bundle
    source_id = next(c["source_id"] for c in body["chunks"] if c["guidance"])
    suite = dict(suite_id="synthetic-dev", partition="dev", corpus_version=Retriever(corpus).corpus_version,
                 k=3, targets={"hit_at_k": 1}, briefs=[],
                 retrieval=[dict(case_id="one", query="network traffic", relevant_source_ids=[source_id])])
    suite_path, protocol_path = tmp_path / "suite.json", tmp_path / "protocol.json"
    suite_path.write_text(json.dumps(suite))
    protocol_path.write_text(json.dumps(dict(protocol_id="synthetic-test", partition="dev",
                                            candidate_min_query_coverage=[0.0, .5, .75])))
    return suite_path, protocol_path


def test_sweep_keeps_every_candidate_and_selects_smallest(corpus_bundle, tmp_path):
    suite, protocol = setup_protocol(tmp_path, corpus_bundle)
    out = tmp_path / "sweep"
    result = calibrate(suite, corpus_bundle[0], protocol, out)
    assert len(result["candidates"]) == 3
    assert result["recommended_min_query_coverage"] == 0
    assert result["eval_used_for_selection"] is False
    assert (out / "run-2/summary.json").exists()
    with pytest.raises(FileExistsError):
        calibrate(suite, corpus_bundle[0], protocol, out)


def test_eval_partition_rejected_before_output(corpus_bundle, tmp_path):
    suite, protocol = setup_protocol(tmp_path, corpus_bundle)
    data = json.loads(suite.read_text())
    data["partition"] = "eval"
    suite.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="only dev"):
        calibrate(suite, corpus_bundle[0], protocol, tmp_path / "forbidden")
    assert not (tmp_path / "forbidden").exists()
