"""Bộ user study DEC07 (pilot formative): chọn case theo luật khai báo trước và kiểm kit.

- `select`: áp `selection-rule.v1.json` lên fixture validation, chỉ suy luận bằng bundle ML đã có
  (không train, không gọi LLM/provider), ghi tài liệu người tham gia và file evaluator tách riêng.
- `check`: kiểm tài liệu người tham gia không chứa nhãn/attack_cat/tên vai trò/đáp án, answer keys đủ và
  tất định, user_tasks.json khớp schema cohort plan hiện có, hash khớp.
- `agreement`: tỷ lệ đồng thuận giữa hai người chấm theo rubric v1.
"""
import argparse
import csv
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from evaluation.cohort_plans import DECISIONS, SETTINGS, build as build_plans, no_labels

KIT = "data/evaluation/v1.0.0-A-user-study"
RULE_V1 = KIT + "/selection-rule.v1.json"
RULE_V2 = KIT + "/selection-rule.v2.json"
RULE = RULE_V2  # luật đang hiệu lực; v1 giữ nguyên để tái lập kết quả unfilled
V1, V2 = "soc-user-study-selection-v1", "soc-user-study-selection-v2"
QUESTIONS = KIT + "/participant/questions.v2.json"
CASES = KIT + "/participant/cases.json"
KEY_TEMPLATES = KIT + "/evaluator/key-templates.v2.json"
ANSWER_KEYS = KIT + "/evaluator/answer-keys.json"
CASE_TRUTH = KIT + "/evaluator/case-truth.json"
SELECTION_RUN = KIT + "/evaluator/selection-run.v2.json"
RUBRIC = KIT + "/evaluator/rubric.v1.md"
ACCEPTANCE = KIT + "/evaluator/acceptance-record.v1.json"
USER_TASKS = KIT + "/user_tasks.json"
PROTOCOL = "llm/evaluation/v1.0.0-A-user-study-protocol.md"
AMENDMENT_1 = "llm/evaluation/v1.0.0-A-user-study-protocol-amendment-1.md"
AMENDMENT_2 = "llm/evaluation/v1.0.0-A-user-study-protocol-amendment-2.md"
# File phải được pin sha256 trong acceptance record trước khi tuyển (sửa đổi số 2, mục S4).
FROZEN_KIT_REQUIRED = (CASES, QUESTIONS, ANSWER_KEYS, KEY_TEMPLATES, CASE_TRUTH, RUBRIC, USER_TASKS,
                       PROTOCOL, AMENDMENT_1, AMENDMENT_2)
FROZEN_INPUT_KEYS = ("selection_run", "bundle_model_version", "prompt_version", "retrieval_profile",
                     "tier2_category_set_visible_in_frozen_ui", "condition_b_briefs", "analysis_script")
FROZEN_INPUT_BOOL = {"tier2_category_set_visible_in_frozen_ui"}
FROZEN_INPUT_PATHS = {"selection_run", "retrieval_profile", "condition_b_briefs", "analysis_script"}
PLAYBOOK = "llm/corpus/development.md"
PARTICIPANT_FILES = ("instructions.md", "reference-steps.md", "questions.v1.json", "questions.v2.json", "cases.json")

SLOTS = ("UC-01", "UC-02", "UC-03", "UC-04")
TTL_FIELDS = ("sttl", "dttl", "ct_state_ttl")
ATYPICAL_EXCLUDE = set(TTL_FIELDS) | {"sport", "dsport", "stcpb", "dtcpb"}
CATEGORICAL = ("proto", "service", "state")
ORDER_SALT = "soc-user-study-v1:42:"
FAILURE_SLOT = "UC-04"
FAILURE_CODE = "ERR_LLM_HTTP_503"
FAILURE_BANNER = "Tạo brief thất bại. Alert vẫn được giữ để xem xét."
EVENT_FORBIDDEN = {"srcip", "dstip", "stime", "ltime", "record_id", "label", "attack_cat"}

# Từ/cụm không được xuất hiện trong tài liệu người tham gia (so khớp theo ranh giới từ).
CATEGORY_TOKENS = ("Normal", "Generic", "Exploits", "Fuzzers", "DoS", "Reconnaissance", "Analysis",
                   "Backdoor", "Backdoors", "Shellcode", "Worms")
ROLE_TOKENS = ("label", "labels", "attack_cat", "ground_truth", "ground truth", "nhãn", "shortcut",
               "ttl_shortcut", "false_positive", "false positive", "true positive", "true_positive",
               "ordinary_attack", "fallback_alert", "brief_fallback", "not_flagged_probe", "high_score",
               "dương tính giả", "âm tính giả", "đáp án", "answer key", "answer_key", "correct_option")
CASE_SENSITIVE_TOKENS = ("FP", "TP", "FN", "TN")
FORBIDDEN_KEYS = {"label", "attack_cat", "ground_truth", "target", "role", "answer_key", "correct",
                  "correct_option", "correct_choice", "accepted", "truth", "misconception"}


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump_json(path, body):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def order_key(event_id):
    return hashlib.sha256((ORDER_SALT + event_id).encode()).hexdigest(), event_id


# ---------------------------------------------------------------- selection


def ttl_reference(events, binary_by_id):
    """Giá trị phổ biến nhất của từng trường TTL trên event Not flagged; không đọc nhãn."""
    reference = {}
    for field in TTL_FIELDS:
        counts = Counter(e["features"].get(field) for e in events
                         if binary_by_id[e["event_id"]] == 0 and e["features"].get(field) is not None)
        if not counts:
            raise ValueError("Không có event Not flagged để lấy giá trị TTL tham chiếu")
        top = max(counts.values())
        reference[field] = min(v for v, c in counts.items() if c == top)
    return reference


def choose(rows, threshold):
    """rows: event_id, score, binary, score_cf, label. Trả slots (có thể None) và probe theo luật v1."""
    for r in rows:
        r["ttl_dominated"] = r["binary"] == 1 and r["score_cf"] < threshold
        r["ttl_drop"] = r["score"] - r["score_cf"]
    tp = [r for r in rows if r["binary"] == 1 and r["label"] == 1]
    picks = {}
    c1 = sorted((r for r in tp if r["ttl_dominated"]), key=lambda r: (-r["ttl_drop"], r["event_id"]))
    picks["UC-01"] = c1[0] if c1 else None
    robust = sorted((r for r in tp if not r["ttl_dominated"]), key=lambda r: order_key(r["event_id"]))

    def used():
        return {p["event_id"] for p in picks.values() if p}

    picks["UC-02"] = next((r for r in robust if r["event_id"] not in used()), None)
    picks["UC-03"] = _top_false_positive(rows, used())
    picks["UC-04"] = next((r for r in robust if r["event_id"] not in used()), None)
    return picks, _probe(rows)


def _top_false_positive(rows, used):
    fp = sorted((r for r in rows if r["binary"] == 1 and r["label"] == 0), key=lambda r: (-r["score"], r["event_id"]))
    return next((r for r in fp if r["event_id"] not in used), None)


def _probe(rows):
    nf = sorted((r for r in rows if r["binary"] == 0 and r["label"] == 1), key=lambda r: (-r["score"], r["event_id"]))
    if not nf:
        nf = sorted((r for r in rows if r["binary"] == 0), key=lambda r: (-r["score"], r["event_id"]))
    return nf[0] if nf else None


def _nearest_rank(values, q):
    return values[max(math.ceil(q * len(values)) - 1, 0)]


def atypical_fields(events, binary_by_id):
    """Luật v2: trường khác thường so với event Not flagged (p5-p95 cho số, tần suất < 1% cho phân loại)."""
    ref = [e["features"] for e in events if binary_by_id[e["event_id"]] == 0]
    if not ref:
        raise ValueError("Không có event Not flagged làm quần thể tham chiếu")
    numeric = sorted({k for f in ref for k, v in f.items()
                      if k not in ATYPICAL_EXCLUDE and k not in CATEGORICAL and type(v) in (int, float)})
    bounds = {}
    for k in numeric:
        values = sorted(f[k] for f in ref if type(f.get(k)) in (int, float))
        bounds[k] = (_nearest_rank(values, 0.05), _nearest_rank(values, 0.95))
    freq = {k: Counter(f.get(k) for f in ref) for k in CATEGORICAL}
    out = {}
    for e in events:
        f = e["features"]
        flags = [k for k, (lo, hi) in bounds.items() if type(f.get(k)) in (int, float) and not lo <= f[k] <= hi]
        flags += [k for k in CATEGORICAL if freq[k][f.get(k)] < 0.01 * len(ref)]
        out[e["event_id"]] = flags
    return out, bounds


def choose_v2(rows, threshold):
    """rows cần thêm atypical_count. UC-01 ít dấu hiệu ngoài TTL nhất, UC-02 nhiều nhất (luật v2)."""
    for r in rows:
        r["ttl_dominated"] = r["binary"] == 1 and r["score_cf"] < threshold
        r["ttl_drop"] = r["score"] - r["score_cf"]
    tp = [r for r in rows if r["binary"] == 1 and r["label"] == 1]
    picks = {"UC-01": min(tp, key=lambda r: (r["atypical_count"], order_key(r["event_id"])), default=None)}

    def used():
        return {p["event_id"] for p in picks.values() if p}

    picks["UC-02"] = min((r for r in tp if r["event_id"] not in used()),
                         key=lambda r: (-r["atypical_count"], order_key(r["event_id"])), default=None)
    picks["UC-03"] = _top_false_positive(rows, used())
    picks["UC-04"] = min((r for r in tp if r["event_id"] not in used()), key=lambda r: order_key(r["event_id"]),
                         default=None)
    return picks, _probe(rows)


def _render(text, values):
    for name, value in values.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def _fmt(score):
    return f"{score:.4f}"


def _step_applies(step, features, ml_success):
    check, fields = step["check"], step["fields"]
    if check == "always":
        return True
    if check == "prediction_success":
        return ml_success
    if check == "present_all":
        return all(features.get(f) is not None for f in fields)
    if check == "present_any":
        return any(features.get(f) is not None for f in fields)
    if check == "absent_any":
        return any(features.get(f) is None for f in fields)
    raise ValueError("Kiểu điều kiện bước không hỗ trợ: " + check)


def render_keys(cases, templates, bank):
    """Answer keys tất định từ key-templates + dữ liệu case đã hiển thị; không đọc nhãn."""
    out = {}
    for case in cases:
        features = case["event"]["features"]
        ml = case["ml_output"]
        ml_success = ml["status"] == "success" and ml["score"] is not None
        choice = ("correct_choice_if_unscored" if not ml_success else
                  "correct_choice_if_binary_1" if ml["binary_prediction"] == 1 else "correct_choice_if_binary_0")
        steps = {sid: {"condition_fields": s["fields"], "precondition": s["precondition"]}
                 for sid, s in templates["Q2"]["steps"].items() if _step_applies(s, features, ml_success)}
        failure = case["brief_condition_B"]["presentation"] == "failure"
        gaps = [g for g in templates["Q3"]["items"]
                if g["applies"] == "always" or (failure and g["applies"] == "condition_B_brief_failure")]
        items = bank["slot_items"][case["case_id"]]
        out[case["case_id"]] = {
            "event_id": case["event"]["event_id"],
            "Q1": {"correct_choice": templates["Q1"][choice], "accepted_limits": templates["Q1"]["accepted_limits"],
                   "accepted_evidence": templates["Q1"]["accepted_evidence"],
                   "critical_misreadings": templates["Q1"]["critical_misreadings"]},
            "Q2": {"accepted_steps": steps, "reject": templates["Q2"]["reject"],
                   "evidence_rule": templates["Q2"]["evidence_rule"]},
            "Q3": {"accepted_gaps": gaps, "evidence_rule": templates["Q3"]["evidence_rule"]},
            "M": {item: {"correct_option": templates["mcq"][item],
                         "asked_if": bank["items"][item].get("asked_if", "always"),
                         "wrong_option_misconception": templates["mcq_misconception"][item]} for item in items},
        }
    return {"answer_key_version": "soc-user-study-answer-keys-v1", "audience": "evaluator_only",
            "generated_from": [KEY_TEMPLATES, CASES], "scoring": templates["scoring"], "cases": out}


def build_kit(root, events, truth, predict, threshold, model_info, rule_path=RULE):
    """predict(event) -> dict của ml.adapter. truth: event_id -> (label, attack_cat).

    Luôn ghi selection-run của luật được chạy; chỉ ghi tài liệu kit khi đủ 4 slot và probe.
    """
    root = Path(root)
    rule = read_json(root / rule_path)
    version = rule["rule_version"]
    if version not in (V1, V2):
        raise ValueError("Luật chọn không hỗ trợ: " + version)
    bank = read_json(root / QUESTIONS)
    templates = read_json(root / KEY_TEMPLATES)
    by_id = {e["event_id"]: e for e in events}
    if len(by_id) != len(events) or set(by_id) != set(truth):
        raise ValueError("Replay và ground truth phải khớp event_id, không trùng")
    preds = {e["event_id"]: predict(e) for e in events}
    if any(p["status"] != "success" for p in preds.values()):
        raise ValueError("Có event không chấm được điểm; luật v1 không xử lý trường hợp này")
    binary = {i: p["binary_prediction"] for i, p in preds.items()}
    reference = ttl_reference(events, binary)
    atypical, bounds = atypical_fields(events, binary)
    rows = []
    for e in events:
        cf = dict(e, features=dict(e["features"], **reference))
        rows.append({"event_id": e["event_id"], "score": preds[e["event_id"]]["score"],
                     "binary": binary[e["event_id"]], "score_cf": predict(cf)["score"],
                     "label": truth[e["event_id"]][0], "atypical": atypical[e["event_id"]],
                     "atypical_count": len(atypical[e["event_id"]])})
    picks, probe = (choose if version == V1 else choose_v2)(rows, threshold)
    run = _run_record(rule, model_info, rows, reference, bounds, picks, probe)
    dump_json(root / rule["outputs"].get("run_record", KIT + "/evaluator/selection-run.v1.json"), run)
    if run["status"] != "filled":
        return run
    probe_values = {"probe_event_id": probe["event_id"], "probe_score": _fmt(probe["score"])}
    cases = []
    for slot in SLOTS:
        r = picks[slot]
        event = by_id[r["event_id"]]
        p = preds[r["event_id"]]
        values = dict(probe_values, score=_fmt(p["score"]), score_pct=round(p["score"] * 100),
                      threshold=f"{threshold:.2f}")
        questions = [{"qid": q["qid"], "requires_evidence": q["requires_evidence"], "text": q["text"]}
                     for q in bank["common"]]
        for item in bank["slot_items"][slot]:
            spec = bank["items"][item]
            questions.append({"qid": item, "requires_evidence": False, "asked_if": spec.get("asked_if", "always"),
                              "text": _render(spec["text"], values),
                              "options": {k: _render(v, values) for k, v in spec["options"].items()}})
        brief = ({"presentation": "failure", "error_code": FAILURE_CODE, "banner": FAILURE_BANNER}
                 if slot == FAILURE_SLOT else {"presentation": "generated_brief_pending_freeze"})
        cases.append({
            "case_id": slot,
            "event": event,
            "source_line_sha256": sha256_text(canonical_line(event)),
            "ml_output": {"status": p["status"], "score": round(p["score"], 4), "binary_prediction": p["binary_prediction"],
                          "state": "Gắn cờ xem xét (Medium)" if p["binary_prediction"] == 1 else "Not flagged",
                          "threshold": round(threshold, 4), "model_version": p["model_version"]},
            "brief_condition_B": brief,
            "questions": questions,
        })
    participant = {"kit_version": "soc-user-study-kit-v1", "status": "draft_pending_freeze",
                   "selection_rule": rule["rule_version"], "reference_document": {
                       "path": PLAYBOOK, "sha256": sha256_file(root / PLAYBOOK),
                       "participant_copy": KIT + "/participant/reference-steps.md"},
                   "time_limit_seconds_proposed": 600, "cases": cases}
    dump_json(root / CASES, participant)
    keys = render_keys(cases, templates, bank)
    dump_json(root / ANSWER_KEYS, keys)
    roles = {s["case_id"]: s["role"] for s in rule["slots"]}
    case_truth = {"audience": "evaluator_only", "selection_rule": rule["rule_version"], "cases": {
        slot: {"event_id": picks[slot]["event_id"], "role": roles[slot], "label": truth[picks[slot]["event_id"]][0],
               "attack_cat": truth[picks[slot]["event_id"]][1]} for slot in SLOTS},
        "probe": {"probe_id": "NF-01", "event_id": probe["event_id"], "role": rule["probe"]["role"],
                  "label": truth[probe["event_id"]][0], "attack_cat": truth[probe["event_id"]][1]}}
    dump_json(root / CASE_TRUTH, case_truth)
    plan = next(p for p in build_plans(root) if p["group"] == "user_tasks")
    plan.update(task_id="v1.0.0-A", selection_rule=rule["rule_version"], expected_N=len(cases),
                sources=[{"path": rule["source"]["fixture"] + "/runtime/replay.jsonl",
                          "sha256": rule["source"]["replay_sha256"]}],
                cases=[{"case_id": c["case_id"], "source_event_id": c["event"]["event_id"],
                        "expected_behavior": EXPECTED_BEHAVIOR} for c in cases])
    plan["settings"].update(answer_key_sha256=sha256_file(root / ANSWER_KEYS), rubric_sha256=sha256_file(root / RUBRIC))
    plan["limitations"] = plan["limitations"] + LIMITATIONS
    dump_json(root / USER_TASKS, plan)
    return run


def _run_record(rule, model_info, rows, reference, bounds, picks, probe):
    labels = Counter((r["binary"], r["label"]) for r in rows)

    def brief_row(r):
        if r is None:
            return None
        return {"event_id": r["event_id"], "score": round(r["score"], 6), "score_cf": round(r["score_cf"], 6),
                "ttl_drop": round(r["ttl_drop"], 6), "ttl_dominated": r["ttl_dominated"],
                "atypical_count": r["atypical_count"], "atypical_fields": r["atypical"]}

    tp = [r for r in rows if r["binary"] == 1 and r["label"] == 1]
    unfilled = [slot for slot in SLOTS if picks[slot] is None] + ([] if probe else ["NF-01"])
    return {"audience": "evaluator_only", "selection_rule": rule["rule_version"],
            "status": "unfilled" if unfilled else "filled", "unfilled": unfilled, "model": model_info,
            "source_replay_sha256": rule["source"]["replay_sha256"], "events": len(rows),
            "confusion_at_threshold": {"tp": labels[(1, 1)], "fp": labels[(1, 0)], "fn": labels[(0, 1)],
                                       "tn": labels[(0, 0)]},
            "ttl_reference_values": reference,
            "ttl_counterfactual": {"tp_ttl_dominated": sum(r["ttl_dominated"] for r in tp),
                                   "tp_max_score_cf": round(max((r["score_cf"] for r in tp), default=0.0), 6),
                                   "fp_ttl_dominated": sum(r["ttl_dominated"] for r in rows
                                                           if r["binary"] == 1 and r["label"] == 0)},
            "atypical_bounds_p5_p95": {k: list(v) for k, v in bounds.items()},
            "tp_atypical_count_distribution": dict(sorted(Counter(r["atypical_count"] for r in tp).items())),
            "selected": {slot: brief_row(picks[slot]) for slot in SLOTS}, "probe": brief_row(probe),
            "provider_calls": 0, "training": False}


EXPECTED_BEHAVIOR = ("Alert/kết quả ML xem được ở cả hai điều kiện; brief lỗi không làm mất alert; "
                     "câu hỏi và chấm theo rubric v1, mọi task đã phân công giữ trong mẫu số.")
LIMITATIONS = [
    "Pilot formative n=6-8: báo mô tả kèm CI, không suy diễn xác nhận, không tuyên bố năng suất SOC.",
    "Case lấy từ fixture validation (V_A đã dùng chọn model/ngưỡng), không phải final test; đóng băng lại sau DEC04, R10, prompt v4.",
]


def canonical_line(event):
    """Dạng dòng của replay fixture (JSON gọn, khóa sắp xếp); load_fixture kiểm từng dòng tái lập đúng byte."""
    return json.dumps(event, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def load_fixture(fixture):
    fixture = Path(fixture)
    raw = [line for line in (fixture / "runtime/replay.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    events = [json.loads(line) for line in raw]
    if any(canonical_line(e) != line for e, line in zip(events, raw)):
        raise ValueError("Dòng replay không ở dạng JSON gọn có khóa sắp xếp; không thể pin hash theo dòng")
    with (fixture / "evaluator/ground_truth.csv").open(encoding="utf-8", newline="") as stream:
        truth = {r["event_id"]: (int(r["label"]), r["attack_cat"]) for r in csv.DictReader(stream)}
    return events, truth


# ---------------------------------------------------------------- checks


def _token_pattern(token):
    # Ranh giới là ký tự không phải chữ/số; dấu gạch dưới cũng là ranh giới (bắt "ttl_shortcut_alert").
    return r"(?<![^\W_])" + re.escape(token) + r"(?![^\W_])"


def leak_findings(text, extra_tokens=()):
    findings = []
    for token in CATEGORY_TOKENS + ROLE_TOKENS + tuple(extra_tokens):
        if re.search(_token_pattern(token), text, flags=re.IGNORECASE):
            findings.append(token)
    for token in CASE_SENSITIVE_TOKENS:
        if re.search(_token_pattern(token), text):
            findings.append(token)
    return findings


def forbidden_keys(value, found=None):
    found = set() if found is None else found
    if isinstance(value, dict):
        for k, v in value.items():
            if k in FORBIDDEN_KEYS:
                found.add(k)
            forbidden_keys(v, found)
    elif isinstance(value, list):
        for v in value:
            forbidden_keys(v, found)
    return found


def check_user_tasks(plan, root):
    """Khớp schema cohort plan user_tasks hiện có (evaluation.cohort_plans) với case đã điền."""
    root = Path(root)
    canonical = next(p for p in build_plans(root) if p["group"] == "user_tasks")
    if set(plan) != set(canonical):
        raise ValueError("Khóa top-level khác schema user_tasks hiện có")
    fixed = {k: canonical[k] for k in ("protocol_version", "group", "status", "scope", "release_acceptance", "seed",
                                       "denominator_unit", "detection_metrics_eligible", "decision_dependencies")}
    for key, value in fixed.items():
        if plan[key] != value:
            raise ValueError("Giá trị cố định sai: " + key)
    if plan["decision_dependencies"] != DECISIONS["user_tasks"] or plan["task_id"] != "v1.0.0-A":
        raise ValueError("Task/decision dependencies sai")
    if not no_labels(plan):
        raise ValueError("user_tasks.json chứa trường nhãn")
    cases = plan["cases"]
    if type(plan["expected_N"]) is not int or plan["expected_N"] != len(cases) or [c.get("case_id") for c in cases] != list(SLOTS):
        raise ValueError("Mẫu số/slot sai")
    for c in cases:
        if set(c) != {"case_id", "source_event_id", "expected_behavior"}:
            raise ValueError("Case entry khác dạng cohort plan")
    settings = plan["settings"]
    if set(settings) != set(SETTINGS["user_tasks"]) | {"cutoff_ms", "deadline_ms"}:
        raise ValueError("Settings keys mismatch")
    for key, value in settings.items():
        if value is None:
            continue
        if key.endswith("sha256"):
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError("Digest không hợp lệ: " + key)
        elif type(value) is not int or value <= 0:
            raise ValueError("Setting số phải là số nguyên dương: " + key)
    if settings["answer_key_sha256"] != sha256_file(root / ANSWER_KEYS):
        raise ValueError("answer_key_sha256 không khớp answer-keys.json")
    if settings["rubric_sha256"] != sha256_file(root / RUBRIC):
        raise ValueError("rubric_sha256 không khớp rubric.v1.md")
    if not isinstance(plan["sources"], list) or len(plan["sources"]) != 1:
        raise ValueError("Cần đúng một nguồn")
    source = root / plan["sources"][0]["path"]
    if source.exists() and sha256_file(source) != plan["sources"][0]["sha256"]:
        raise ValueError("Hash nguồn fixture không khớp")
    return True


def _real_number(value):
    """Số thực hữu hạn; bool không được coi là số."""
    return type(value) in (int, float) and math.isfinite(value)


def _exact_int(value):
    return type(value) is int


def _relative_kit_path(path):
    return (isinstance(path, str) and path != "" and not path.startswith(("/", "\\"))
            and ".." not in Path(path).parts and ":" not in path)


def frozen_kit_matches(record, root):
    """Pin của kit đóng băng: mọi file bắt buộc có trong frozen_kit và sha256 khớp file trên đĩa."""
    if root is None:
        return False
    root = Path(root)
    pins = record.get("frozen_kit")
    if not isinstance(pins, dict) or not pins:
        return False
    if not set(FROZEN_KIT_REQUIRED) <= set(pins):
        return False
    for path, digest in pins.items():
        if not _relative_kit_path(path) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            return False
        target = root / path
        if not target.is_file() or sha256_file(target) != digest:
            return False
    inputs = record.get("frozen_inputs")
    if not isinstance(inputs, dict) or set(inputs) != set(FROZEN_INPUT_KEYS):
        return False
    for key in FROZEN_INPUT_KEYS:
        value = inputs[key]
        if key in FROZEN_INPUT_BOOL:
            if type(value) is not bool:
                return False
        elif not isinstance(value, str) or not value.strip():
            return False
        if key in FROZEN_INPUT_PATHS and value not in pins:
            return False
    return True


def acceptance_ready(record, root=None):
    """Luật chấp nhận khai báo trước (protocol mục 7, sửa đổi số 2 mục S4).

    True chỉ khi: đủ duyệt; dry-run sạch (số đếm là int 0, không phải bool); pilot có 2 người chấm, số quyết định
    là int dương, số đồng thuận là int trong [0, decisions], agreement là số thực hữu hạn trong [0, 1] khớp
    agreements / decisions và >= 0.90; frozen_inputs đủ và frozen_kit khớp sha256 của kit trên đĩa (cần root).
    """
    if not isinstance(record, dict):
        return False
    approvals = record.get("approvals") or []
    if not isinstance(approvals, list) or not all(isinstance(a, dict) for a in approvals):
        return False
    owners = {a.get("member") for a in approvals if a.get("member") in ("A", "B", "C", "D")}
    non_author = owners - {record.get("kit_author")}
    if len(owners) < 2 or len(non_author) < 1:
        return False
    dry = record.get("dry_run")
    if not isinstance(dry, dict) or dry.get("automatic_leak_check") != "pass":
        return False
    for key in ("leaked_label_count", "ambiguous_items"):
        if not _exact_int(dry.get(key)) or dry.get(key) != 0:
            return False
    pilot = record.get("internal_pilot")
    if not isinstance(pilot, dict):
        return False
    graders = pilot.get("graders")
    if not isinstance(graders, list) or not all(isinstance(g, str) and g.strip() for g in graders) \
            or len(set(graders)) < 2:
        return False
    decisions, agreements, value = pilot.get("decisions"), pilot.get("agreements"), pilot.get("agreement")
    if not _exact_int(decisions) or decisions <= 0:
        return False
    if not _exact_int(agreements) or not 0 <= agreements <= decisions:
        return False
    if not _real_number(value) or not 0.0 <= value <= 1.0:
        return False
    if abs(value - agreements / decisions) > 1e-9 or value < 0.9:
        return False
    return frozen_kit_matches(record, root)


def check_kit(root):
    root = Path(root)
    report = {"leaks": {}, "forbidden_keys": {}}
    truth = read_json(root / CASE_TRUTH)
    extra = {c["attack_cat"] for c in truth["cases"].values()} | {truth["probe"]["attack_cat"]}
    extra |= {c["role"] for c in truth["cases"].values()} | {truth["probe"]["role"]}
    for name in PARTICIPANT_FILES:
        path = root / KIT / "participant" / name
        text = path.read_text(encoding="utf-8")
        found = leak_findings(text, extra)
        if found:
            report["leaks"][name] = sorted(set(found))
        if name.endswith(".json"):
            keys = forbidden_keys(json.loads(text))
            if keys:
                report["forbidden_keys"][name] = sorted(keys)
    if report["leaks"] or report["forbidden_keys"]:
        raise ValueError("Tài liệu người tham gia rò rỉ: " + json.dumps(report, ensure_ascii=False))
    cases = read_json(root / CASES)
    bank = read_json(root / QUESTIONS)
    keys = read_json(root / ANSWER_KEYS)
    templates = read_json(root / KEY_TEMPLATES)
    rule = read_json(root / RULE)
    if [c["case_id"] for c in cases["cases"]] != list(SLOTS) or list(keys["cases"]) != list(SLOTS):
        raise ValueError("Slot của cases/answer keys sai")
    if cases["reference_document"]["sha256"] != sha256_file(root / PLAYBOOK):
        raise ValueError("Playbook nền đã đổi so với bản đã pin")
    replay = root / rule["source"]["fixture"] / "runtime/replay.jsonl"
    replay_hashes = None
    if replay.exists():
        if sha256_file(replay) != rule["source"]["replay_sha256"]:
            raise ValueError("Replay fixture khác hash đã khai báo")
        replay_hashes = {sha256_text(line) for line in replay.read_text(encoding="utf-8").splitlines() if line.strip()}
    for case in cases["cases"]:
        event = case["event"]
        if EVENT_FORBIDDEN.intersection(event) or EVENT_FORBIDDEN.intersection(event["features"]):
            raise ValueError("Event chứa trường cấm")
        if keys["cases"][case["case_id"]]["event_id"] != event["event_id"] or \
                truth["cases"][case["case_id"]]["event_id"] != event["event_id"]:
            raise ValueError("event_id không khớp giữa participant/evaluator")
        if replay_hashes is not None and case["source_line_sha256"] not in replay_hashes:
            raise ValueError("Event đã chép không khớp dòng replay nguồn")
        if sha256_text(canonical_line(event)) != case["source_line_sha256"]:
            raise ValueError("Event đã chép bị sửa so với dòng nguồn")
        qids = [q["qid"] for q in case["questions"]]
        expected = [q["qid"] for q in bank["common"]] + bank["slot_items"][case["case_id"]]
        if qids != expected:
            raise ValueError("Câu hỏi của case khác question bank")
        for q in case["questions"]:
            if "options" in q:
                key = keys["cases"][case["case_id"]]["M"][q["qid"]]["correct_option"]
                rendered = q["text"] + " ".join(q["options"].values())
                if key not in q["options"] or len(q["options"]) != 4 or re.search(r"\{\w+\}", rendered):
                    raise ValueError("Câu trắc nghiệm/đáp án không hợp lệ: " + q["qid"])
    run = read_json(root / SELECTION_RUN)
    if cases["selection_rule"] != rule["rule_version"] or run["selection_rule"] != rule["rule_version"] or \
            run["status"] != "filled" or truth["selection_rule"] != rule["rule_version"]:
        raise ValueError("Kit không sinh từ luật chọn đang hiệu lực")
    if [run["selected"][s]["event_id"] for s in SLOTS] != [c["event"]["event_id"] for c in cases["cases"]]:
        raise ValueError("selection-run không khớp case đã hiển thị")
    if render_keys(cases["cases"], templates, bank) != keys:
        raise ValueError("answer-keys.json không tái lập được từ key-templates và cases")
    check_user_tasks(read_json(root / USER_TASKS), root)
    if [c["source_event_id"] for c in read_json(root / USER_TASKS)["cases"]] != [c["event"]["event_id"] for c in cases["cases"]]:
        raise ValueError("user_tasks.json không khớp cases.json")
    return {"status": "valid", "participant_files": len(PARTICIPANT_FILES), "cases": len(SLOTS),
            "acceptance_ready": acceptance_ready(read_json(root / ACCEPTANCE), root), "provider_calls": 0}


def agreement(grades_r1, grades_r2):
    """Đồng thuận trên quyết định nhị phân answer_correct/support_correct của Q1-Q3.

    Mỗi phiếu: participant_id, case_id, qid (Q1..Q3), answer_correct, support_correct (0, 1 hoặc "unresolved").
    """
    def index(rows):
        out = {}
        for r in rows:
            k = (r["participant_id"], r["case_id"], r["qid"])
            if k in out or r["qid"] not in ("Q1", "Q2", "Q3"):
                raise ValueError("Phiếu trùng hoặc qid không thuộc Q1-Q3")
            for field in ("answer_correct", "support_correct"):
                if r[field] not in (0, 1, "unresolved") or type(r[field]) is bool:
                    raise ValueError("Giá trị chấm phải là 0, 1 hoặc unresolved")
            if r["support_correct"] == 1 and r["answer_correct"] != 1:
                raise ValueError("support_correct = 1 cần answer_correct = 1")
            out[k] = r
        return out
    a, b = index(grades_r1), index(grades_r2)
    if set(a) != set(b) or not a:
        raise ValueError("Hai người chấm phải chấm cùng tập câu")
    same = sum(a[k][f] == b[k][f] and a[k][f] != "unresolved" for k in a for f in ("answer_correct", "support_correct"))
    total = 2 * len(a)
    return {"agreements": same, "decisions": total, "value": same / total, "meets_threshold": same / total >= 0.9}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("select", "check"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--fixture", type=Path, help="Thư mục fixture unsw-v2-demo-val (runtime/ và evaluator/)")
    parser.add_argument("--rule", default=RULE, help="Đường dẫn luật chọn (mặc định luật đang hiệu lực)")
    args = parser.parse_args(argv)
    if args.action == "select":
        if not args.fixture:
            parser.error("select cần --fixture")
        from ml.adapter import PredictionAdapter
        rule = read_json(args.root / args.rule)
        if sha256_file(args.fixture / "runtime/replay.jsonl") != rule["source"]["replay_sha256"] or \
                sha256_file(args.fixture / "evaluator/ground_truth.csv") != rule["source"]["ground_truth_sha256"]:
            raise SystemExit("Fixture khác hash đã khai báo trong selection-rule.v1.json")
        adapter = PredictionAdapter(args.root / rule["model"]["bundle"])
        if sha256_file(args.root / rule["model"]["bundle"] / "model.joblib") != rule["model"]["model_sha256"] or \
                abs(adapter.threshold - rule["model"]["threshold"]) > 1e-9:
            raise SystemExit("Bundle khác bản đã khai báo")
        events, truth = load_fixture(args.fixture)
        run = build_kit(args.root, events, truth, adapter.predict, adapter.threshold,
                        {"bundle": rule["model"]["bundle"], "model_version": adapter.model_version,
                         "model_sha256": rule["model"]["model_sha256"], "threshold": round(adapter.threshold, 4)},
                        rule_path=args.rule)
        print(json.dumps({k: run[k] for k in ("selection_rule", "status", "unfilled", "events", "confusion_at_threshold",
                                               "ttl_counterfactual", "provider_calls")}))
    else:
        print(json.dumps(check_kit(args.root), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
