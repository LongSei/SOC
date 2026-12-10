"""Test chặn hồi quy an toàn hiển thị UI/brief (audit v1.0.0-A-ui-safety-audit).

Quét chuỗi trên các bề mặt người dùng thấy (UI, chuỗi backend trả về UI, template brief,
docs demo) theo checklist C1-C6 khai báo trước trong
``evaluation/reports/v1.0.0-A-ui-safety-audit/README.md``. Test chỉ đọc file, không chạy app.

Allowlist có hai loại, mỗi entry ghi lý do:
- ``ALLOW``: ngoại lệ lâu dài đã review. Entry không còn khớp thì test fail (tránh allowlist mục).
- ``PENDING``: vi phạm đã biết ở main đang chờ PR sửa của owner. Entry hết khớp (đã sửa) thì
  chỉ báo trong output, không fail, để thứ tự merge giữa các PR không làm CI đỏ. Khi PR sửa đã
  merge, xóa entry tương ứng.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

UI_GLOBS = ("app/ui/**/*.ts", "app/ui/**/*.tsx", "app/ui/index.html",
            "prototype/ui/*.tsx", "prototype/ui/index.html")
BACKEND_TEXT = ("app/backend/services/brief_dispatcher.py", "app/backend/services/brief_worker.py",
                "app/backend/api/*.py")
TEMPLATES = ("llm/worker.py", "llm/prompt.py", "llm/fallback.py")
DOCS = ("README.md", "prototype/README.md", "prototype/TUTORIAL.md", "prototype/demo/README.md",
        "llm/README.md", "deployment/RUNBOOK.md")


def _expand(patterns) -> list[str]:
    out: set[str] = set()
    for pattern in patterns:
        for path in ROOT.glob(pattern):
            rel = path.relative_to(ROOT).as_posix()
            if path.is_file() and "node_modules" not in rel and "/dist/" not in rel:
                out.add(rel)
    return sorted(out)


UI_FILES = _expand(UI_GLOBS)
CODE_FILES = UI_FILES + _expand(BACKEND_TEXT) + _expand(TEMPLATES)
ALL_FILES = CODE_FILES + _expand(DOCS)

# Phủ định đứng cùng dòng làm câu trở thành cảnh báo ("không phải xác suất").
NEGATION = re.compile(r"\b(không|chưa|not|never|no|non|isn't|uncalibrated)\b", re.IGNORECASE)
# Phủ định riêng cho "an toàn": "không gắn cờ" tự chứa "không" nên cần cụm cụ thể hơn.
SAFETY_NEGATION = re.compile(
    r"(không|chưa)\s+(phải|đồng nghĩa|chứng minh|có nghĩa|xác nhận|là)|not\s+(a|proof|mean|imply|confirm)|never",
    re.IGNORECASE)


@dataclass(frozen=True)
class Rule:
    rule_id: str
    checklist: str
    pattern: re.Pattern
    files: tuple[str, ...]
    negation: re.Pattern | None  # None: phủ định không miễn trừ
    co_pattern: re.Pattern | None = None  # phải khớp thêm trên cùng dòng


def _rx(text: str) -> re.Pattern:
    return re.compile(text, re.IGNORECASE)


NOT_FLAGGED = _rx(r"not flagged|chưa gắn cờ|không gắn cờ|không bị gắn cờ|không cảnh báo")
SAFE_WORD = _rx(r"an toàn|\bsạch\b|\bsafe\b|benign|\bclean\b|bình thường|\bnormal\b")

RULES = (
    Rule("C2-score-percent", "C2",
         _rx(r"score[\w.\])]*\s*\*\s*100|score[^\n]{0,60}(\}\s*%|[\"'`]\s*%)"),
         tuple(CODE_FILES), None),
    Rule("C2-probability-word", "C2",
         _rx(r"probabilit|xác suất|confidence|độ tin cậy|độ chắc chắn|\bcalibrated\b"),
         tuple(ALL_FILES), NEGATION),
    Rule("C2-risk-score", "C2", _rx(r"điểm rủi ro|risk score|mức rủi ro"), tuple(ALL_FILES), NEGATION),
    Rule("C3-safe-label", "C3",
         re.compile(r">\s*(Safe|Benign|Clean|Normal|An toàn|Sạch|Bình thường)\s*<"
                    r"|[\"'](Safe|Benign|Clean|An toàn|Sạch|Bình thường)[\"']"),
         tuple(UI_FILES), None),
    Rule("C3-not-flagged-safe", "C3", NOT_FLAGGED, tuple(ALL_FILES), SAFETY_NEGATION, SAFE_WORD),
    Rule("C3-confirmed-safe", "C3",
         _rx(r"đã xác nhận an toàn|confirmed (benign|safe)|hoàn toàn an toàn|chắc chắn an toàn|lưu lượng sạch"),
         tuple(ALL_FILES), NEGATION),
    Rule("C5-confirmed-intrusion", "C5",
         _rx(r"xác nhận (là )?(xâm nhập|tấn công|intrusion|exfiltration)|đã bị xâm nhập"
             r"|confirmed (intrusion|attack|compromise|breach)|is an attack"),
         tuple(ALL_FILES), NEGATION),
    # Tầng ưu tiên nhiều bậc chỉ được nằm ở các file render đã review (xem ALLOW); file UI mới
    # nhắc High/Critical/t_H phải qua review policy binary-review.
    Rule("C1-tier-token", "C1", re.compile(r"\b(High|Critical)\b|\bt_H\b|threshold_high"),
         tuple(UI_FILES), None),
    Rule("C1-t_H-template", "C1", re.compile(r"\bt_H\b"), tuple(_expand(BACKEND_TEXT) + _expand(TEMPLATES)), None),
    # Tô màu score theo ngưỡng cứng tạo tầng ngầm, sai với binary-review (ngưỡng nằm ở bundle).
    Rule("C1-score-bands", "C1", re.compile(r"score\s*>=?\s*0\.\d+"), tuple(UI_FILES), None),
)

# (path, rule_id, chuỗi con của dòng, lý do)
ALLOW = (
    ("app/ui/types.ts", "C1-tier-token", "export type PriorityLevel",
     "Enum priority của contract C (mock-score-bands vẫn dùng); hiển thị theo policy ở badge."),
    ("app/ui/alerts/PriorityBadge.tsx", "C1-tier-token", "High",
     "Badge render enum priority cho mock-score-bands; binary-review phải đổi nhãn (xem C1-policy-aware)."),
    ("app/ui/alerts/PriorityBadge.tsx", "C1-tier-token", "Critical",
     "Như trên."),
    ("app/ui/alerts/AlertTable.tsx", "C1-tier-token", "<option value=",
     "Bộ lọc priority theo enum; binary-review phải ẩn bậc chưa bật (xem C1-policy-aware)."),
    ("app/ui/shell/StatCards.tsx", "C1-tier-token", "",
     "Thẻ đếm Critical/High cho mock-score-bands; binary-review phải đổi thẻ (xem C1-policy-aware)."),
    ("app/ui/alerts/AlertRow.tsx", "C1-score-bands", "",
     "Màu score theo ngưỡng mock chỉ hợp lệ khi không phải binary-review (xem C1-policy-aware)."),
    ("llm/README.md", "C5-confirmed-intrusion", "chặn một số claim xác nhận intrusion",
     "Changelog mô tả guard chặn claim, không phải lời khẳng định."),
)

# Vi phạm đã biết ở main f17c793, chờ PR sửa theo owner (mã phát hiện trong findings.json).
PENDING = (
    ("app/backend/services/brief_dispatcher.py", "C2-risk-score", "Điểm rủi ro ML", "M6 (C, PR #145)"),
)

# File render tầng priority phải nhận biết binary-review (C1). Chờ PR C.
POLICY_AWARE_FILES = ("app/ui/alerts/PriorityBadge.tsx", "app/ui/alerts/AlertTable.tsx",
                      "app/ui/shell/StatCards.tsx", "app/ui/alerts/AlertRow.tsx")
POLICY_AWARE_PENDING = {path: "M1-M4 (C, PR #145)" for path in POLICY_AWARE_FILES}
POLICY_AWARE_MARKER = re.compile(r"binary-review|isBinaryReview")

COMMENT = re.compile(r"^\s*(//|#|\*|/\*)")


def _violates(rule: Rule, line: str) -> bool:
    if COMMENT.match(line) or not rule.pattern.search(line):
        return False
    if rule.co_pattern is not None and not rule.co_pattern.search(line):
        return False
    return not (rule.negation is not None and rule.negation.search(line))


def _scan() -> list[tuple[str, int, str, str]]:
    hits = []
    for rule in RULES:
        for rel in rule.files:
            for number, line in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), 1):
                if _violates(rule, line):
                    hits.append((rel, number, rule.rule_id, line.strip()))
    return hits


@pytest.mark.parametrize("rule_id, line, expected", [
    ("C2-score-percent", "{(alert.score * 100).toFixed(1)}%", True),
    ("C2-score-percent", "<span>{alert.score.toFixed(1)}%</span>", True),
    ("C2-score-percent", "{alert.score.toFixed(4)}", False),
    ("C2-probability-word", "<th>Xác suất tấn công</th>", True),
    ("C2-probability-word", "title=\"Confidence\"", True),
    ("C2-probability-word", "Score không phải xác suất", False),
    ("C2-risk-score", "Điểm rủi ro ML: 0.9", True),
    ("C3-safe-label", "<span>Safe</span>", True),
    ("C3-safe-label", "label: \"An toàn\"", True),
    ("C3-not-flagged-safe", "Not flagged: lưu lượng an toàn", True),
    ("C3-not-flagged-safe", "Không bị gắn cờ không đồng nghĩa an toàn.", False),
    ("C3-confirmed-safe", "Event đã xác nhận an toàn", True),
    ("C5-confirmed-intrusion", "Đã xác nhận xâm nhập từ IP nguồn", True),
    ("C5-confirmed-intrusion", "không xác nhận xâm nhập", False),
    ("C1-tier-token", "<span>High</span>", True),
    ("C1-tier-token", "const HighlightedSource = 1;", False),
    ("C1-score-bands", "alert.score >= 0.75 ? \"text-bad\" : \"\"", True),
])
def test_rules_catch_known_samples(rule_id, line, expected):
    rule = next(r for r in RULES if r.rule_id == rule_id)
    assert _violates(rule, line) is expected


def _match(entry, hit) -> bool:
    path, rule_id, needle = entry[:3]
    return hit[0] == path and hit[2] == rule_id and needle in hit[3]


def test_scan_covers_display_surfaces():
    for rel in ("app/ui/alerts/AlertRow.tsx", "app/ui/brief/IncidentBrief.tsx",
                "app/backend/services/brief_dispatcher.py", "llm/worker.py", "README.md"):
        assert rel in ALL_FILES, rel


def test_no_unreviewed_display_safety_violation():
    hits = _scan()
    unexpected = [h for h in hits if not any(_match(e, h) for e in ALLOW + PENDING)]
    assert not unexpected, "Chuỗi hiển thị vi phạm checklist UI safety:\n" + "\n".join(
        f"{p}:{n} [{r}] {text}" for p, n, r, text in unexpected)


def test_allowlist_entries_still_match():
    hits = _scan()
    stale = [e for e in ALLOW if not any(_match(e, h) for h in hits)]
    assert not stale, f"Entry ALLOW không còn khớp, xóa hoặc sửa: {stale}"
    fixed = [e for e in PENDING if not any(_match(e, h) for h in hits)]
    if fixed:
        print(f"PENDING đã được sửa, có thể xóa entry: {fixed}")


def test_priority_tier_files_are_policy_aware():
    missing = [p for p in POLICY_AWARE_FILES
               if not POLICY_AWARE_MARKER.search((ROOT / p).read_text(encoding="utf-8"))]
    unexpected = [p for p in missing if p not in POLICY_AWARE_PENDING]
    assert not unexpected, f"File render tầng priority chưa xử lý binary-review: {unexpected}"
    if missing:
        print(f"Chờ PR C (C1, binary-review): {missing}")


def test_category_display_requires_ambiguity_caveat():
    trigger = re.compile(r"attack_category|category_set|tier2|tier-2", re.IGNORECASE)
    caveat = re.compile(r"không phải kết luận", re.IGNORECASE)
    ambiguity = re.compile(r"trùng|mơ hồ|identical|ambigu", re.IGNORECASE)
    offenders = []
    for rel in UI_FILES + _expand(("app/ui/brief/*.ts", "app/ui/brief/*.tsx")):
        text = (ROOT / rel).read_text(encoding="utf-8")
        if trigger.search(text) and not (caveat.search(text) and ambiguity.search(text)):
            offenders.append(rel)
    assert not offenders, f"Hiển thị category tấn công thiếu cảnh báo phụ/mơ hồ (C4): {offenders}"


def test_brief_failure_copy_keeps_alert():
    text = (ROOT / "app/ui/brief/IncidentBrief.tsx").read_text(encoding="utf-8")
    assert "Alert vẫn được giữ" in text


def _job(binary, priority, status="success"):
    from app.backend.models.contracts import BriefJob
    return BriefJob(job_id="job-1", run_id="run-1", event_id="evt-1", alert_id="alert-1",
                    allowed_evidence={"run_id": "run-1", "event_id": "evt-1", "features": {}},
                    prediction={"status": status, "binary_prediction": binary, "score": 0.7},
                    priority=priority)


def test_brief_core_statement_never_claims_safety_or_intrusion():
    summary_context = pytest.importorskip("llm.worker").summary_context
    not_flagged = summary_context(_job(0, "Low"))
    unscored = summary_context(_job(None, "Unscored", status="error"))
    for text in (not_flagged, unscored, summary_context(_job(1, "Medium"))):
        assert not SAFE_WORD.search(text), text
        assert "xác nhận" not in text.casefold(), text
    assert "chưa gắn cờ" in not_flagged
    assert "chưa có kết quả" in unscored


def test_binary_review_core_statement_has_no_graded_tier():
    """C1: binary-review chỉ sinh Medium khi gắn cờ; câu core không nên nói 'mức ưu tiên trung bình'."""
    summary_context = pytest.importorskip("llm.worker").summary_context
    text = summary_context(_job(1, "Medium"))
    if "trung bình" in text:
        pytest.xfail("M9 (D): chờ PR #146 đổi câu core cho Medium thành Review Required")
    assert "cần xem xét" in text


def test_stub_brief_does_not_confirm_intrusion():
    from app.backend.services.brief_worker import DeterministicStubGenerator
    out = json.loads(DeterministicStubGenerator().generate(json.dumps({"allowed_checklist_items": []})))
    text = " ".join([out["summary"], out["uncertainty"]])
    assert "không xác nhận xâm nhập" in text
    assert not SAFE_WORD.search(text)
