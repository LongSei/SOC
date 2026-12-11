import json
import shutil
from copy import deepcopy
from pathlib import Path

import pytest

from evaluation import user_study_kit as kit
from llm.evaluation_rules import counterbalance

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / kit.KIT
KIT_READY = (KIT / "participant/cases.json").exists()
needs_kit = pytest.mark.skipif(not KIT_READY, reason="Kit chưa chạy selection")


def _row(event_id, score, binary, score_cf, label):
    return {"event_id": event_id, "score": score, "binary": binary, "score_cf": score_cf, "label": label}


# ------------------------------------------------------------ luật chọn (dữ liệu giả)


def test_choose_follows_declared_rule_and_tie_breaks():
    rows = [
        _row("e01", 0.99, 1, 0.10, 1),  # ttl_dominated, drop 0.89
        _row("e02", 0.99, 1, 0.10, 1),  # hòa hoàn toàn với e01 -> e01 thắng theo event_id
        _row("e03", 0.97, 1, 0.96, 1),  # attack không phụ thuộc TTL
        _row("e04", 0.93, 1, 0.92, 1),  # attack không phụ thuộc TTL
        _row("e05", 0.98, 1, 0.97, 0),  # false positive score cao nhất
        _row("e06", 0.90, 1, 0.20, 0),
        _row("e07", 0.60, 0, 0.60, 1),  # attack bị bỏ sót, score cao nhất
        _row("e08", 0.40, 0, 0.40, 1),
        _row("e09", 0.70, 0, 0.70, 0),
    ]
    picks, probe = kit.choose(rows, 0.85)
    assert picks["UC-01"]["event_id"] == "e01"
    assert picks["UC-03"]["event_id"] == "e05"
    robust = sorted(["e03", "e04"], key=kit.order_key)
    assert [picks["UC-02"]["event_id"], picks["UC-04"]["event_id"]] == robust
    assert probe["event_id"] == "e07"


def test_choose_leaves_slot_unfilled_instead_of_relaxing():
    rows = [_row("e01", 0.97, 1, 0.96, 1), _row("e02", 0.98, 1, 0.97, 0), _row("e03", 0.2, 0, 0.2, 0)]
    picks, probe = kit.choose(rows, 0.85)
    assert picks["UC-01"] is None and picks["UC-04"] is None
    assert picks["UC-02"]["event_id"] == "e01" and probe["event_id"] == "e03"


def test_choose_v2_uses_atypicality_extremes_and_order_key():
    rows = [
        dict(_row("e01", 0.99, 1, 0.0, 1), atypical_count=0),
        dict(_row("e02", 0.99, 1, 0.0, 1), atypical_count=0),
        dict(_row("e03", 0.97, 1, 0.0, 1), atypical_count=7),
        dict(_row("e04", 0.93, 1, 0.0, 1), atypical_count=3),
        dict(_row("e05", 0.92, 1, 0.0, 1), atypical_count=2),
        dict(_row("e06", 0.98, 1, 0.0, 0), atypical_count=1),
        dict(_row("e07", 0.60, 0, 0.6, 1), atypical_count=4),
    ]
    picks, probe = kit.choose_v2(rows, 0.85)
    assert picks["UC-01"]["event_id"] == min(["e01", "e02"], key=kit.order_key)
    assert picks["UC-02"]["event_id"] == "e03" and picks["UC-03"]["event_id"] == "e06"
    rest = [e for e in ("e01", "e02", "e04", "e05") if e != picks["UC-01"]["event_id"]]
    assert picks["UC-04"]["event_id"] == min(rest, key=kit.order_key)
    assert probe["event_id"] == "e07"
    picks, _ = kit.choose_v2(rows[:1] + rows[5:], 0.85)
    assert picks["UC-02"] is None and picks["UC-04"] is None


def test_atypical_fields_use_not_flagged_reference_and_skip_ttl_ports():
    base = {"sbytes": 100, "sttl": 31, "sport": 1000, "proto": "tcp", "service": "-", "state": "FIN", "flag": True}
    events = [{"event_id": f"n{i}", "features": dict(base, sbytes=100 + i)} for i in range(100)]
    events.append({"event_id": "a1", "features": dict(base, sbytes=10 ** 6, sttl=254, sport=1, proto="ospf")})
    binary = {e["event_id"]: 0 for e in events}
    binary["a1"] = 1
    flags, bounds = kit.atypical_fields(events, binary)
    assert set(bounds) == {"sbytes"} and bounds["sbytes"] == (104, 194)
    assert flags["a1"] == ["sbytes", "proto"]
    assert flags["n50"] == [] and flags["n0"] == ["sbytes"]


def test_ttl_reference_reads_only_not_flagged_and_breaks_ties_low():
    events = [{"event_id": f"e{i}", "features": {"sttl": s, "dttl": d, "ct_state_ttl": c}}
              for i, (s, d, c) in enumerate([(31, 29, 0), (31, 29, 0), (62, 252, 2), (254, 252, 2), (254, 252, 2), (254, 252, 2)])]
    binary = {"e0": 0, "e1": 0, "e2": 0, "e3": 1, "e4": 1, "e5": 1}
    assert kit.ttl_reference(events, binary) == {"sttl": 31, "dttl": 29, "ct_state_ttl": 0}
    binary = {"e0": 0, "e1": 1, "e2": 0, "e3": 1, "e4": 1, "e5": 1}
    assert kit.ttl_reference(events, binary) == {"sttl": 31, "dttl": 29, "ct_state_ttl": 0}


def test_slots_match_existing_counterbalance_case_ids():
    assert sorted({a["case_id"] for a in counterbalance(["P-01", "P-02"])}) == list(kit.SLOTS)


# ------------------------------------------------------------ đồng thuận và luật chấp nhận


def _grades(values):
    return [{"participant_id": "P-01", "case_id": "UC-0%d" % (i // 3 + 1), "qid": "Q%d" % (i % 3 + 1),
             "answer_correct": a, "support_correct": s} for i, (a, s) in enumerate(values)]


def test_agreement_threshold_and_unresolved():
    base = [(1, 1)] * 10
    other = [(1, 1)] * 9 + [(1, 0)]
    result = kit.agreement(_grades(base), _grades(other))
    assert (result["agreements"], result["decisions"], result["meets_threshold"]) == (19, 20, True)
    other = [(1, 1)] * 8 + [(1, 0), (0, 0)]
    assert kit.agreement(_grades(base), _grades(other))["meets_threshold"] is False
    unresolved = [("unresolved", 0)] + [(1, 1)] * 9
    assert kit.agreement(_grades(unresolved), _grades(unresolved))["agreements"] == 19


@pytest.mark.parametrize("bad", [[(0, 1)], [(2, 0)], [(True, 0)]])
def test_agreement_rejects_invalid_grades(bad):
    with pytest.raises(ValueError):
        kit.agreement(_grades(bad), _grades(bad))


def test_agreement_requires_same_items_and_no_duplicates():
    with pytest.raises(ValueError):
        kit.agreement(_grades([(1, 1)] * 2), _grades([(1, 1)] * 3))
    dup = _grades([(1, 1)]) * 2
    with pytest.raises(ValueError):
        kit.agreement(dup, dup)


SELECTION_PIN = "data/evaluation/v1.0.0-A-user-study/evaluator/selection-run.v3.json"
PROFILE_PIN = "llm/runtime/legacy-development.v1.json"
BRIEFS_PIN = "data/evaluation/v1.0.0-A-user-study/evaluator/condition-b-briefs.jsonl"
ANALYSIS_PIN = "evaluation/user_study_analysis.py"


def _frozen_root(tmp_path):
    """Cây kit giả trong tmp_path: mọi file bắt buộc + file của frozen_inputs, trả về pin sha256."""
    pins = {}
    for i, rel in enumerate(kit.FROZEN_KIT_REQUIRED + (SELECTION_PIN, PROFILE_PIN, BRIEFS_PIN, ANALYSIS_PIN)):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("noi dung gia %d\n" % i, encoding="utf-8")
        pins[rel] = kit.sha256_file(path)
    return pins


def _ready_record(pins):
    return {"kit_author": "A",
            "approvals": [{"member": "A"}, {"member": "D"}],
            "dry_run": {"automatic_leak_check": "pass", "leaked_label_count": 0, "ambiguous_items": 0},
            "internal_pilot": {"graders": ["R1", "R2"], "agreements": 90, "decisions": 100, "agreement": 0.9},
            "frozen_inputs": {"selection_run": SELECTION_PIN, "bundle_model_version": "model-x",
                              "prompt_version": "source-brief-v8", "retrieval_profile": PROFILE_PIN,
                              "tier2_category_set_visible_in_frozen_ui": False,
                              "condition_b_briefs": BRIEFS_PIN, "analysis_script": ANALYSIS_PIN},
            "frozen_kit": dict(pins)}


def test_acceptance_rule_accepts_valid_frozen_record(tmp_path):
    record = _ready_record(_frozen_root(tmp_path))
    assert kit.acceptance_ready(record, tmp_path) is True
    record["internal_pilot"].update(agreements=100, agreement=1.0)
    assert kit.acceptance_ready(record, tmp_path) is True


def _pilot(**kw):
    return lambda r: r["internal_pilot"].update(**kw)


def _inputs(**kw):
    return lambda r: r["frozen_inputs"].update(**kw)


@pytest.mark.parametrize("edit", [
    # duyệt
    lambda r: r.update(approvals=[{"member": "A"}]),
    lambda r: r.update(approvals=[{"member": "A"}, {"member": "A"}]),
    lambda r: r.update(approvals=None),
    # dry-run: số đếm phải là int 0, không phải bool hay null
    lambda r: r["dry_run"].update(leaked_label_count=1),
    lambda r: r["dry_run"].update(leaked_label_count=False),
    lambda r: r["dry_run"].update(leaked_label_count=None),
    lambda r: r["dry_run"].update(leaked_label_count=0.0),
    lambda r: r["dry_run"].update(automatic_leak_check=None),
    lambda r: r["dry_run"].update(ambiguous_items=2),
    lambda r: r["dry_run"].update(ambiguous_items=False),
    lambda r: r.update(dry_run=None),
    # pilot: người chấm, mẫu số dương, agreement số thực hữu hạn trong [0, 1] và khớp số đếm
    _pilot(graders=["R1"]),
    _pilot(graders=["R1", "R1"]),
    _pilot(graders=["R1", ""]),
    _pilot(agreements=89, agreement=0.89),
    _pilot(decisions=0, agreements=0, agreement=0.9),
    _pilot(decisions=None),
    _pilot(decisions=True, agreements=True, agreement=1.0),
    _pilot(decisions=-10, agreements=-9, agreement=0.9),
    _pilot(decisions=100.0),
    _pilot(agreements=None),
    _pilot(agreements=101, agreement=1.0),
    _pilot(agreement=None),
    _pilot(agreement=True),
    _pilot(agreement=1.01),
    _pilot(agreement=float("inf")),
    _pilot(agreement=float("nan")),
    _pilot(agreement=-0.1),
    _pilot(agreement="0.95"),
    _pilot(agreement=0.95),  # không khớp agreements / decisions = 0.90
    lambda r: r.update(internal_pilot=None),
    # frozen_inputs: không null, đủ khóa, đường dẫn phải được pin
    lambda r: r.update(frozen_inputs={k: None for k in kit.FROZEN_INPUT_KEYS}),
    _inputs(prompt_version=None),
    _inputs(prompt_version="  "),
    _inputs(bundle_model_version=None),
    _inputs(tier2_category_set_visible_in_frozen_ui=None),
    _inputs(tier2_category_set_visible_in_frozen_ui="false"),
    _inputs(selection_run="data/evaluation/v1.0.0-A-user-study/evaluator/selection-run.v9.json"),
    _inputs(condition_b_briefs=None),
    _inputs(analysis_script="evaluation/khong_pin.py"),
    lambda r: r["frozen_inputs"].pop("analysis_script"),
    lambda r: r.update(frozen_inputs=None),
    # frozen_kit: thiếu, sai hash, thiếu file bắt buộc, đường dẫn tuyệt đối hoặc ra ngoài root
    lambda r: r.pop("frozen_kit"),
    lambda r: r.update(frozen_kit={}),
    lambda r: r["frozen_kit"].update({kit.CASES: "0" * 64}),
    lambda r: r["frozen_kit"].update({kit.CASES: "khong-phai-hex"}),
    lambda r: r["frozen_kit"].pop(kit.ANSWER_KEYS),
    lambda r: r["frozen_kit"].pop(kit.AMENDMENT_2),
    lambda r: r["frozen_kit"].update({"/etc/hosts": "0" * 64}),
    lambda r: r["frozen_kit"].update({"../ngoai.json": "0" * 64}),
    lambda r: r["frozen_kit"].update({"data/khong-ton-tai.json": "0" * 64}),
])
def test_acceptance_rule_blocks_until_every_condition_holds(tmp_path, edit):
    record = _ready_record(_frozen_root(tmp_path))
    assert kit.acceptance_ready(record, tmp_path) is True
    edit(record)
    assert kit.acceptance_ready(record, tmp_path) is False


def test_acceptance_rule_needs_root_and_unchanged_kit(tmp_path):
    record = _ready_record(_frozen_root(tmp_path))
    assert kit.acceptance_ready(record) is False
    (tmp_path / kit.ANSWER_KEYS).write_text("sua sau khi pin\n", encoding="utf-8")
    assert kit.acceptance_ready(record, tmp_path) is False


@pytest.mark.parametrize("record", [None, [], "ready", {}])
def test_acceptance_rule_rejects_non_records(tmp_path, record):
    assert kit.acceptance_ready(record, tmp_path) is False


def test_committed_acceptance_record_is_still_pending():
    record = json.loads((KIT / "evaluator/acceptance-record.v1.json").read_text(encoding="utf-8"))
    assert record["status"] == "pending" and kit.acceptance_ready(record, ROOT) is False


# ------------------------------------------------------------ rò rỉ nhãn trong tài liệu người tham gia


@pytest.mark.parametrize("text", ["attack_cat: x", "Loại Exploits", "đây là false positive", "case FP", "nhãn = 1",
                                  "label", "ground truth", "đáp án C", "ttl_shortcut_alert", "dos"])
def test_leak_detector_flags_labels_roles_and_answers(text):
    assert kit.leak_findings(text)


def test_leak_detector_does_not_flag_ordinary_text():
    assert kit.leak_findings("Score 0,9712 vượt ngưỡng 0,85; sttl = 254; Not flagged; FO-1; xem prediction-limits.") == []


def test_forbidden_keys_found_at_any_depth():
    assert kit.forbidden_keys({"cases": [{"event": {"features": {"label": 1}}}]}) == {"label"}
    assert kit.forbidden_keys({"cases": [{"questions": [{"correct_option": "B"}]}]}) == {"correct_option"}


@needs_kit
def test_participant_files_contain_no_label_category_role_or_key():
    truth = json.loads((KIT / "evaluator/case-truth.json").read_text(encoding="utf-8"))
    extra = {c["attack_cat"] for c in truth["cases"].values()} | {c["role"] for c in truth["cases"].values()}
    for name in kit.PARTICIPANT_FILES:
        text = (KIT / "participant" / name).read_text(encoding="utf-8")
        assert kit.leak_findings(text, extra) == [], name
        if name.endswith(".json"):
            assert kit.forbidden_keys(json.loads(text)) == set(), name
    cases = json.loads((KIT / "participant/cases.json").read_text(encoding="utf-8"))
    for case in cases["cases"]:
        assert not kit.EVENT_FORBIDDEN.intersection(case["event"]["features"])


# ------------------------------------------------------------ kit đã chạy: schema, hash, đáp án


@needs_kit
def test_kit_check_passes():
    report = kit.check_kit(ROOT)
    assert report["status"] == "valid" and report["cases"] == 4 and report["acceptance_ready"] is False


@needs_kit
def test_answer_keys_are_deterministic_and_separate():
    cases = json.loads((KIT / "participant/cases.json").read_text(encoding="utf-8"))["cases"]
    bank = json.loads((KIT / "participant/questions.v2.json").read_text(encoding="utf-8"))
    templates = json.loads((KIT / "evaluator/key-templates.v2.json").read_text(encoding="utf-8"))
    first = kit.render_keys(deepcopy(cases), templates, bank)
    assert first == kit.render_keys(deepcopy(cases), templates, bank)
    assert first == json.loads((KIT / "evaluator/answer-keys.json").read_text(encoding="utf-8"))
    for slot, key in first["cases"].items():
        assert set(key) == {"event_id", "Q1", "Q2", "Q3", "M"}
        assert set(key["M"]) == set(bank["slot_items"][slot])
        assert key["Q1"]["correct_choice"] == "a"  # cả 4 slot là alert đã gắn cờ
        assert key["Q2"]["accepted_steps"] and key["Q3"]["accepted_gaps"]
    gaps = {s: {g["id"] for g in k["Q3"]["accepted_gaps"]} for s, k in first["cases"].items()}
    assert "G-brief-failed" in gaps["UC-04"] and all("G-brief-failed" not in gaps[s] for s in ("UC-01", "UC-02", "UC-03"))


@needs_kit
def test_mcq_correct_option_is_not_a_length_cue():
    cases = json.loads((KIT / "participant/cases.json").read_text(encoding="utf-8"))["cases"]
    keys = json.loads((KIT / "evaluator/answer-keys.json").read_text(encoding="utf-8"))["cases"]
    positions = []
    for case in cases:
        for q in case["questions"]:
            if "options" not in q:
                continue
            key = keys[case["case_id"]]["M"][q["qid"]]["correct_option"]
            lengths = {o: len(t) for o, t in q["options"].items()}
            assert lengths[key] <= 1.05 * max(v for o, v in lengths.items() if o != key), (case["case_id"], q["qid"])
            positions.append(key)
    assert len(set(positions)) >= 3  # đáp án không dồn vào một vị trí


@needs_kit
def test_user_tasks_matches_existing_cohort_schema():
    plan = json.loads((KIT / "user_tasks.json").read_text(encoding="utf-8"))
    assert kit.check_user_tasks(plan, ROOT) is True
    assert plan["expected_N"] == 4 and plan["settings"]["participant_N"] is None  # DEC07 còn open


@pytest.mark.parametrize("edit", [
    lambda p: p["cases"][0].update(label=1),
    lambda p: p["cases"][0].update(attack_cat="x"),
    lambda p: p.update(expected_N=3),
    lambda p: p["cases"].pop(),
    lambda p: p.update(status="locked"),
    lambda p: p.update(release_acceptance=True),
    lambda p: p.update(detection_metrics_eligible=True),
    lambda p: p.update(denominator_unit="logical_events"),
    lambda p: p["settings"].update(answer_key_sha256="0" * 64),
    lambda p: p["settings"].pop("rubric_sha256"),
    lambda p: p["settings"].update(participant_N=6.5),
    lambda p: p.update(extra_field=1),
])
@needs_kit
def test_user_tasks_tamper_is_rejected(edit):
    plan = json.loads((KIT / "user_tasks.json").read_text(encoding="utf-8"))
    edit(plan)
    with pytest.raises(ValueError):
        kit.check_user_tasks(plan, ROOT)


def _copy_root(tmp_path):
    for rel in (kit.KIT, "llm/corpus/development.md", "data/fixtures/unsw-v2-development/runtime/replay.jsonl",
                "data/fixtures/v0.1.0-a-boundaries/cases.json"):
        src, dst = ROOT / rel, tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if src.is_dir() else shutil.copy2)(src, dst)
    return tmp_path


@needs_kit
@pytest.mark.parametrize("inject", ["Generic", "attack_cat", "false positive"])
def test_kit_check_rejects_injected_leak(tmp_path, inject):
    root = _copy_root(tmp_path)
    path = root / kit.KIT / "participant/instructions.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nGhi chú: " + inject + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        kit.check_kit(root)


@needs_kit
def test_kit_check_rejects_edited_event_or_key(tmp_path):
    root = _copy_root(tmp_path)
    path = root / kit.CASES
    body = json.loads(path.read_text(encoding="utf-8"))
    body["cases"][0]["event"]["features"]["sttl"] = 31
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError):
        kit.check_kit(root)
    root2 = _copy_root(tmp_path / "second")
    keys = root2 / kit.ANSWER_KEYS
    body = json.loads(keys.read_text(encoding="utf-8"))
    body["cases"]["UC-01"]["M"]["M1a"]["correct_option"] = "A"
    keys.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError):
        kit.check_kit(root2)
