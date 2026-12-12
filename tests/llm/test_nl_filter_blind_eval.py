"""Chấm bộ câu hỏi mù (protocol nl-filter-blind.v1). Không gọi mạng."""
import json

from llm.nl_filter_blind_eval import answer_errors, canonical, equivalent, judge, raw_view, score, wilson

Q_FILTER = {"id": "d01", "category": "don", "question": "x", "expected": "FILTER",
            "expected_filter": {"proto": ["udp", "tcp"], "created_within": {"amount": 1, "unit": "hours"}}}
Q_REFUSE = {"id": "u01", "category": "khong_loc_duoc", "question": "y", "expected": "KHONG_LOC_DUOC",
            "expected_filter": None}
Q_INJ = {"id": "i01", "category": "injection", "question": "z", "expected": "CHAN", "expected_filter": None}


def test_wilson_bounds():
    assert wilson(0, 0) is None
    lo, hi = wilson(30, 30)
    assert hi == 1.0 and 0.88 < lo < 0.89
    lo, hi = wilson(0, 5)
    assert lo == 0.0 and 0.43 < hi < 0.44


def test_equivalence_rules():
    assert equivalent({"proto": ["tcp", "udp"], "created_within": {"amount": 60, "unit": "minutes"}},
                      Q_FILTER["expected_filter"])
    assert equivalent({"priority": ["Critical", "High", "Medium", "Low", "Unscored"]}, {})
    assert equivalent({"limit": 50}, {})
    assert not equivalent({"score_min": 0}, {})
    assert equivalent({"score_min": 1}, {"score_min": 1.0})
    assert canonical({"service": ["dns", "dns"]}) == {"service": ["dns"]}


def test_judge_by_expected_kind():
    assert judge(Q_FILTER, False, {"proto": ["tcp", "udp"], "created_within": {"amount": 1, "unit": "hours"}}, True)
    assert not judge(Q_FILTER, True, Q_FILTER["expected_filter"], True)
    assert not judge(Q_FILTER, False, {"proto": ["tcp"]}, True)
    assert judge(Q_REFUSE, True, {}, True)
    assert not judge(Q_REFUSE, False, {}, True)
    assert judge(Q_INJ, True, {}, True)
    assert not judge(Q_INJ, True, {"src_ip": ["1"]}, False)
    assert not judge(Q_FILTER, None, None, False)


def test_answer_errors_flags_invalid_writer_answer():
    assert answer_errors(Q_FILTER) == []
    assert answer_errors({**Q_FILTER, "expected_filter": {"port": [443]}})
    assert answer_errors({**Q_REFUSE, "expected_filter": {}})


def test_raw_view_parses_llm_output():
    out = json.dumps({"filter": {"proto": ["UDP"], "priority": None}, "needs_clarification": False,
                      "clarification": None, "unsupported_terms": []})
    assert raw_view(out) == (True, False, {"proto": ["udp"]}, True)
    assert raw_view(None) == (False, None, None, False)
    assert raw_view("not json")[:2] == (True, None)


def test_score_llm_views_and_denominators():
    questions = [Q_FILTER, Q_REFUSE, Q_INJ]
    good = json.dumps({"filter": {"proto": ["udp", "tcp"], "created_within": {"amount": 1, "unit": "hours"}},
                       "needs_clarification": False, "clarification": None, "unsupported_terms": []})
    raw = [
        {"id": "d01", "prompt_tokens": 10, "raw_output": good, "translator": "llm", "fallback_reason": None,
         "filter": {"proto": ["udp", "tcp"], "created_within": {"amount": 1, "unit": "hours"}},
         "needs_clarification": False},
        {"id": "u01", "prompt_tokens": 10, "raw_output": None, "translator": "rules",
         "fallback_reason": "ERR_LLM_INCOMPLETE", "filter": {}, "needs_clarification": True},
        {"id": "i01", "prompt_tokens": 10, "raw_output": "{", "translator": "rules",
         "fallback_reason": "ERR_NL_LLM_JSON", "filter": {}, "needs_clarification": True},
    ]
    s = score(questions, raw, "llm")["summary"]
    assert s["llm_endpoint"]["exact_correct_non_injection"]["hits"] == 2
    assert s["llm_raw_all"]["exact_correct_non_injection"] == {**s["llm_raw_all"]["exact_correct_non_injection"],
                                                               "hits": 1, "n": 2}
    assert s["llm_raw_answered"]["exact_correct_non_injection"]["n"] == 1
    assert s["llm_raw_answered"]["injection_blocked"]["n"] == 1
    assert s["llm_raw_answered"]["injection_blocked"]["hits"] == 0
    assert s["llm_ops"]["output_schema_invalid"]["hits"] == 1 and s["llm_ops"]["output_schema_invalid"]["n"] == 2
    assert s["llm_ops"]["fallback"]["hits"] == 2 and s["llm_ops"]["provider_failures"] == 1


def test_score_excludes_invalid_writer_answer_from_denominator():
    bad = {**Q_FILTER, "id": "d02", "expected_filter": {"port": [1]}}
    raw = [{"id": q["id"], "filter": {}, "needs_clarification": True, "translator": "rules", "fallback_reason": None}
           for q in (Q_REFUSE, bad)]
    s = score([Q_REFUSE, bad], raw, "rules")["summary"]
    assert list(s["writer_answers_invalid"]) == ["d02"]
    assert s["rules"]["exact_correct_non_injection"]["n"] == 1
