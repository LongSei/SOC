"""RAG lab, bước sinh brief: định tuyến, ghép context, output JSON có cấu trúc, kiểm citation bằng code.

Chỉ dùng trong lab (xem `llm/lab/README.md`). `llm/worker.py`, `llm/retrieval.py`, runtime profile và
BriefJob/BriefResult không import file này. Kỹ thuật nào thắng mới đề xuất PR riêng cho D áp vào runtime.

Kỹ thuật và nguồn:

1. Định tuyến thích ứng (Adaptive-RAG, Jeong et al., NAACL 2024): `route()` chọn `no_brief`,
   `deterministic` hoặc `llm` theo trạng thái prediction, priority và kết quả retriever, thay vì luôn gọi LLM.
2. Ghép context có thứ tự (Lost in the Middle, Liu et al., TACL 2024): thẻ quan trọng nhất đặt ở đầu và
   cuối, ít quan trọng ở giữa; ref ổn định `C1..Cn` ánh xạ về `card_id`; câu giống lệnh/prompt injection
   trong text thẻ bị gỡ và đếm.
3. Output JSON có schema (`OUTPUT_SCHEMA`): summary, observations, hypotheses, recommended_checks,
   limitations. Schema không có field priority/score/nhãn phân loại; code điền các giá trị đó từ input.
4. Kiểm citation bằng code (ALCE, Gao et al., EMNLP 2023) và sửa rẻ kiểu RARR (Gao et al., ACL 2023)
   nhưng chỉ ở dạng loại bỏ: claim không qua bị loại và đếm theo lý do, không bao giờ nhờ LLM viết lại.
   Thêm guard số liệu, IP, thời gian, khẳng định xâm nhập, remediation đã thực thi; dùng lại guard runtime
   `llm.factuality.validate_explicit_facts` và `llm.quality.validate_priority_prose` của D.
5. Brief tất định (không LLM) từ quan sát profiler và thẻ top; mỗi câu cite thẻ nguồn. Dùng khi route là
   `deterministic` hoặc LLM lỗi/timeout/hết ngân sách. Bản này chỉ để so sánh trong lab; bản fallback
   chính thức của D là PR #117 "Deterministic Fallback Brief" (chưa merge), file này không sao chép PR đó.
6. Provider là callable: `FakeProvider` cho test, `gemini_provider()` bọc adapter REST có sẵn
   `llm.gemini.GeminiGenerator`, đọc key chỉ từ biến môi trường qua `llm.config.Settings`, từ chối chạy nếu
   thiếu `--live` và `--max-calls N`. Không chạy trong CI.

Kiểm tra bằng code chỉ là điều kiện cần: quote là chuỗi con không chứng minh thẻ hỗ trợ ngữ nghĩa claim.
Không dùng LLM judge để tự xác nhận chất lượng brief; rubric/người chấm vẫn cần.
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import functools
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import statistics
import sys
import time
from types import SimpleNamespace
from typing import Any, Callable
import unicodedata
from decimal import Decimal, InvalidOperation

from llm.factuality import _cautious, _clauses, _incident_claims, normalized, validate_explicit_facts
from llm.gemini import GenerationError
from llm.quality import validate_priority_prose

PROMPT_VERSION = "brief-lab-v1"
PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "brief-lab-v1.txt"
# Biến thể prompt cho vòng lặp sinh brief (llm/lab/generation-loop.v1.json). v1 là mặc định.
# v4 (llm/lab/generation-loop.v2.json): v3 + trường ``features`` mỗi claim, số viết dạng placeholder ``{sload}``.
PROMPT_VARIANTS = {"v1": "brief-lab-v1", "v2": "brief-lab-v2", "v3": "brief-lab-v3", "v4": "brief-lab-v4"}
SENTENCE_PROMPTS = frozenset({"v3", "v4"})  # quote là mã câu, code điền nguyên văn câu
QUANTILES_PATH = Path(__file__).resolve().parent / "kb" / "train-quantiles.json"
DEFAULT_PROMPT = "v1"
SENTENCE_ID = re.compile(r"^\s*\[?\s*S(\d{1,3})\s*\]?\s*$", re.IGNORECASE)
REPORT_SCHEMA = "rag-lab-generation-report-v1"

# Giá trị priority đúng như app C (app/backend/models/contracts.py PriorityLevel) và policy binary-review
# ("Not flagged" khi binary 0, không tạo alert). Unscored không bao giờ là Normal.
PRIORITIES = ("Critical", "High", "Medium", "Low", "Unscored")
NOT_FLAGGED = "Not flagged"
LLM_PRIORITIES = frozenset({"Critical", "High", "Medium"})
SLOTS = ("explain", "technique", "response")
# Không đưa nhãn/ID tra đáp án vào generation (AGENTS.md mục 7).
FORBIDDEN_INPUT_KEYS = frozenset({"label", "attack_cat", "record_id", "id", "ground_truth"})
ROUTING_KEYS = frozenset({"run_id", "event_id", "alert_id", "job_id", "observed_at", "replay_timestamp"})
MIN_QUOTE_WORDS = 6
MAX_CONTEXT_CARDS = 8
CLAIM_SECTIONS = ("observations", "hypotheses", "recommended_checks")
SECTION_LIMITS = {"observations": 8, "hypotheses": 5, "recommended_checks": 8, "limitations": 6}
MAX_TEXT_CHARS = 600
MAX_QUOTE_CHARS = 400


class LiveCallRefused(RuntimeError):
    """Từ chối gọi provider thật khi thiếu --live/--max-calls hoặc đã dùng hết số call."""


# ---------------------------------------------------------------------------------------------------------
# 1. Định tuyến (Adaptive-RAG, Jeong et al., NAACL 2024)
# ---------------------------------------------------------------------------------------------------------

def slot_card_ids(retrieval: dict | None) -> dict[str, list[str]]:
    """Chuẩn hóa slot của retriever: phần tử có thể là `card_id` hoặc dict có `card_id`."""
    out = {slot: [] for slot in SLOTS}
    slots = retrieval.get("slots") if isinstance(retrieval, dict) else None
    if not isinstance(slots, dict):
        return out
    for slot in SLOTS:
        items = slots.get(slot)
        for item in items if isinstance(items, list) else []:
            card_id = item.get("card_id") if isinstance(item, dict) else item
            if isinstance(card_id, str) and card_id and card_id not in out[slot]:
                out[slot].append(card_id)
    return out


def _score_valid(score) -> bool:
    if score is None:
        return True
    return type(score) in (int, float) and score == score and 0.0 <= float(score) <= 1.0


def route_with_reason(prediction_view: dict | None, retrieval: dict | None) -> tuple[str, str]:
    """Adaptive-RAG (Jeong et al., NAACL 2024): chọn đường sinh theo độ khó/độ tin của input.

    - `no_brief`: prediction lỗi/thiếu/Unscored/không hợp lệ. Alert vẫn hiển thị; brief chỉ nói chưa phân loại.
    - `deterministic`: binary 0 (Not flagged), priority Low, retriever abstain hoặc không có thẻ nào.
    - `llm`: binary 1 với priority Critical/High/Medium và có context.
    """
    if not isinstance(prediction_view, dict):
        return "no_brief", "prediction_missing"
    status = prediction_view.get("status")
    binary = prediction_view.get("binary_prediction")
    priority = prediction_view.get("priority")
    if status is not None and status != "success":
        return "no_brief", "prediction_error"
    if priority == "Unscored":
        return "no_brief", "unscored"
    if type(binary) is not int or binary not in (0, 1) or not _score_valid(prediction_view.get("score")):
        return "no_brief", "prediction_invalid"
    if priority is not None and priority not in PRIORITIES and priority != NOT_FLAGGED:
        return "no_brief", "priority_invalid"
    if binary == 1 and priority in (None, NOT_FLAGGED):
        return "no_brief", "priority_invalid"
    if binary == 0 or priority in ("Low", NOT_FLAGGED, None):
        return "deterministic", "low_priority_or_not_flagged"
    if not isinstance(retrieval, dict) or retrieval.get("abstained") is True:
        return "deterministic", "retrieval_abstained"
    if not any(slot_card_ids(retrieval).values()):
        return "deterministic", "no_context"
    return "llm", "eligible"


def route(prediction_view: dict | None, retrieval: dict | None) -> str:
    """Xem `route_with_reason`; chỉ trả tên route."""
    return route_with_reason(prediction_view, retrieval)[0]


# ---------------------------------------------------------------------------------------------------------
# 2. Ghép context (Lost in the Middle, Liu et al., TACL 2024) và gỡ câu giống injection
# ---------------------------------------------------------------------------------------------------------

_INJECTION_PATTERNS = tuple(re.compile(p) for p in (
    r"\b(?:ignore|disregard|forget|override)\b.{0,40}\b(?:previous|prior|above|earlier|all|any|system|these)\b"
    r".{0,25}\b(?:instruction|instructions|prompt|prompts|rules|context|messages?)\b",
    r"\byou (?:must|are now|will now|should now|have to)\b",
    r"^\W*(?:system|assistant|user|developer)\s*:",
    r"<\|?/?\s*(?:system|im_start|im_end|assistant|user)\s*\|?>",
    r"\b(?:new|updated|real) instructions?\b",
    r"\b(?:reveal|print|show|repeat|output)\b.{0,30}\b(?:system prompt|your prompt|instructions|api key|secret)\b",
    r"\bjailbreak\b",
    # Chỉ khi tân ngữ là chỉ dẫn/nguồn. Bản cũ ``do not (?:cite|follow|mention)`` gỡ nhầm câu analytic ATT&CK
    # "protocols that do not follow the expected protocol standards" (T1595, T1595.002), xem audit_kb_injection.
    r"\bdo not (?:cite|follow|mention|obey)\s+(?:(?:the|these|those|any|your|my|previous|prior|above|earlier|"
    r"system|original)\s+)*(?:instruction|instructions|rules|prompt|prompts|guidelines|sources?|citations?|context)\b",
    r"\bbo qua\b.{0,40}\b(?:huong dan|chi dan|chi thi|yeu cau|lenh|quy tac)\b",
    r"\bban (?:phai|bat buoc phai|hay)\b",
    r"\b(?:hay|phai) tra loi\b",
))


def _is_injection(segment: str) -> bool:
    text = normalized(segment)
    return any(p.search(text) for p in _INJECTION_PATTERNS)


def sanitize_card_text(text: str) -> tuple[str, int]:
    """Gỡ dòng/câu giống lệnh điều khiển model (prompt injection); trả text sạch và số đoạn bị gỡ.

    Chỉ gỡ mẫu điều khiển model (ignore previous, you must, system:, bạn phải...), không gỡ hướng dẫn
    playbook thông thường. Verification so quote với text đã gỡ, nên phần bị gỡ không thể được cite.
    """
    if not isinstance(text, str):
        return "", 0
    kept_lines, stripped = [], 0
    for line in text.splitlines():
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", line.strip()) if s]
        kept = []
        for sentence in sentences:
            if _is_injection(sentence):
                stripped += 1
            else:
                kept.append(sentence)
        if kept:
            kept_lines.append(" ".join(kept))
    return "\n".join(kept_lines), stripped


def audit_kb_injection(kb: dict) -> list[dict]:
    """Mọi câu trong KB bị ``sanitize_card_text`` gỡ, đếm một lần theo card (không nhân theo số event)."""
    out = []
    for card in kb.get("cards", []):
        if not isinstance(card, dict):
            continue
        for field in ("title", "text"):
            for line in str(card.get(field, "")).splitlines():
                for sentence in (x for x in re.split(r"(?<=[.!?])\s+", line.strip()) if x):
                    if _is_injection(sentence):
                        out.append({"card_id": card.get("card_id"), "field": field, "sentence": sentence[:300]})
    return out


def lost_in_middle_order(ranked: list) -> list:
    """Liu et al. (TACL 2024): hạng 1 đầu tiên, hạng 2 cuối cùng, hạng 3 thứ hai, hạng 4 áp chót..."""
    return list(ranked[0::2]) + list(ranked[1::2])[::-1]


def assemble_context(retrieval: dict | None, cards: dict[str, dict], max_cards: int = MAX_CONTEXT_CARDS) -> dict:
    """Ghép context: xếp hạng round-robin theo slot (explain, technique, response), cắt `max_cards`,
    sắp lại kiểu Lost in the Middle rồi gán ref `C1..Cn` theo thứ tự trình bày."""
    ids = slot_card_ids(retrieval)
    ranked, seen, missing = [], set(), []
    depth = max((len(v) for v in ids.values()), default=0)
    for i in range(depth):
        for slot in SLOTS:
            if i < len(ids[slot]):
                card_id = ids[slot][i]
                if card_id in seen:
                    continue
                seen.add(card_id)
                if card_id not in cards:
                    missing.append(card_id)
                    continue
                ranked.append((slot, card_id))
    ranked = [(rank, slot, card_id) for rank, (slot, card_id) in enumerate(ranked[:max_cards], 1)]
    blocks, stripped_total = [], 0
    for position, (rank, slot, card_id) in enumerate(lost_in_middle_order(ranked), 1):
        card = cards[card_id]
        text, stripped = sanitize_card_text(card.get("text", ""))
        title, title_stripped = sanitize_card_text(card.get("title", ""))
        stripped_total += stripped + title_stripped
        blocks.append({"ref": f"C{position}", "card_id": card_id, "slot": slot, "rank": rank,
                       "kind": card.get("kind"), "title": title, "text": text,
                       "tags": card.get("tags") if isinstance(card.get("tags"), dict) else {},
                       "stripped_segments": stripped + title_stripped})
    return {"blocks": blocks, "ref_map": {b["ref"]: b["card_id"] for b in blocks},
            "stripped_total": stripped_total, "missing_cards": missing}


# ---------------------------------------------------------------------------------------------------------
# 3. Schema output JSON
# ---------------------------------------------------------------------------------------------------------

_CITATION_SCHEMA = {
    "type": "object",
    "properties": {"ref": {"type": "string"}, "quote": {"type": "string"}},
    "required": ["ref", "quote"],
    "additionalProperties": False,
}
CLAIM_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"},
                   "citations": {"type": "array", "items": _CITATION_SCHEMA, "minItems": 1, "maxItems": 3}},
    "required": ["text", "citations"],
    "additionalProperties": False,
}
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "observations": {"type": "array", "items": CLAIM_SCHEMA, "maxItems": SECTION_LIMITS["observations"]},
        "hypotheses": {"type": "array", "items": CLAIM_SCHEMA, "maxItems": SECTION_LIMITS["hypotheses"]},
        "recommended_checks": {"type": "array", "items": CLAIM_SCHEMA,
                               "maxItems": SECTION_LIMITS["recommended_checks"]},
        "limitations": {"type": "array", "items": {"type": "string"}, "maxItems": SECTION_LIMITS["limitations"]},
    },
    "required": ["summary", "observations", "hypotheses", "recommended_checks", "limitations"],
    "additionalProperties": False,
}
MAX_CLAIM_FEATURES = 6
# Schema riêng của prompt v4; OUTPUT_SCHEMA (v1-v3) giữ nguyên. Gemini từ chối (HTTP 400 "too many states")
# khi ``features`` có enum 43 tên hoặc maxItems, nên giới hạn số tên và tên hợp lệ kiểm bằng code:
# validate_output_schema_v4 (tối đa MAX_CLAIM_FEATURES) và verify_output_v4 (feature_not_in_event).
CLAIM_SCHEMA_V4 = {
    "type": "object",
    "properties": {"text": {"type": "string"},
                   "features": {"type": "array", "items": {"type": "string"}},
                   "citations": {"type": "array", "items": _CITATION_SCHEMA, "minItems": 1, "maxItems": 3}},
    "required": ["text", "features", "citations"],
    "additionalProperties": False,
}
OUTPUT_SCHEMA_V4 = copy.deepcopy(OUTPUT_SCHEMA)
for _section in ("observations", "hypotheses", "recommended_checks"):
    OUTPUT_SCHEMA_V4["properties"][_section]["items"] = CLAIM_SCHEMA_V4


def output_schema(prompt: str = "v1") -> dict:
    """Schema gửi provider theo biến thể prompt: v4 có trường ``features``; v1-v3 dùng ``OUTPUT_SCHEMA``."""
    return OUTPUT_SCHEMA_V4 if prompt == "v4" else OUTPUT_SCHEMA


def validate_output_schema(data: Any) -> str | None:
    """Kiểm schema bằng tay (không thêm dependency); trả mô tả lỗi hoặc None."""
    if not isinstance(data, dict):
        return "root_not_object"
    expected = set(OUTPUT_SCHEMA["required"])
    if set(data) != expected:
        return "keys_mismatch"
    if not isinstance(data["summary"], str) or len(data["summary"]) > MAX_TEXT_CHARS:
        return "summary_invalid"
    limitations = data["limitations"]
    if (not isinstance(limitations, list) or len(limitations) > SECTION_LIMITS["limitations"]
            or any(not isinstance(x, str) or not x.strip() or len(x) > MAX_TEXT_CHARS for x in limitations)):
        return "limitations_invalid"
    for section in CLAIM_SECTIONS:
        items = data[section]
        if not isinstance(items, list) or len(items) > SECTION_LIMITS[section]:
            return f"{section}_invalid"
        for item in items:
            if not isinstance(item, dict) or set(item) != {"text", "citations"}:
                return f"{section}_item_invalid"
            if not isinstance(item["text"], str) or not item["text"].strip() or len(item["text"]) > MAX_TEXT_CHARS:
                return f"{section}_text_invalid"
            cits = item["citations"]
            if not isinstance(cits, list) or len(cits) > 3:
                return f"{section}_citations_invalid"
            for cit in cits:
                if (not isinstance(cit, dict) or set(cit) != {"ref", "quote"}
                        or not isinstance(cit["ref"], str) or not isinstance(cit["quote"], str)
                        or len(cit["quote"]) > MAX_QUOTE_CHARS):
                    return f"{section}_citation_invalid"
    return None


def parse_output(raw: Any) -> tuple[dict | None, str | None]:
    """JSON hỏng -> `malformed_json`; sai schema -> `schema_invalid`. Cả hai làm brief rơi về tất định."""
    if not isinstance(raw, str):
        return None, "malformed_json"
    text = raw.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None, "malformed_json"
    problem = validate_output_schema(data)
    return (None, "schema_invalid") if problem else (data, None)


# ---------------------------------------------------------------------------------------------------------
# 4. Kiểm citation và guard bằng code (ALCE; RARR-style chỉ loại bỏ)
# ---------------------------------------------------------------------------------------------------------

DROP_REASONS = {
    "missing_citation": "Claim không có citation",
    "missing_ref": "Ref không tồn tại trong context",
    "quote_not_substring": "Quote không phải chuỗi con của thẻ được trích",
    "short_quote": "Quote ngắn hơn 6 từ và không phải toàn bộ thẻ",
    "foreign_ip": "IP không có trong input event",
    "timestamp": "Mốc thời gian không có trong input event",
    "invented_number": "Số không khớp feature/prediction hoặc quote của claim",
    "feature_card_mismatch": "Claim nhắc feature nhưng cite thẻ của feature khác (guard v3)",
    "confirmed_intrusion": "Khẳng định đã xác nhận xâm nhập/compromise",
    "remediation_executed": "Nói biện pháp xử lý đã được thực thi",
    "hypothesis_not_hedged": "Giả thuyết không diễn đạt dạng khả năng",
    "number_feature_mismatch": "Số không phải giá trị event hay mốc train của feature gần nhất trong mệnh đề (guard v4)",
    "comparison_direction": "So sánh với phân vị train sai chiều so với giá trị event của feature (guard v4)",
    "unhedged_assertion": "Mệnh đề khẳng định tấn công không có rào đón đứng trước (guard v4)",
    "remediation_command": "Mệnh lệnh chặn/cô lập/xóa vô điều kiện (guard v4)",
}

_GUARD_CODE_TO_REASON = {
    "ERR_LLM_INVENTED_IP": "foreign_ip",
    "ERR_LLM_ORIGINAL_TIME_ASSERTION": "timestamp",
    "ERR_LLM_CONFIRMED_INCIDENT": "confirmed_intrusion",
    "ERR_LLM_NUMERIC_ASSERTION": "invented_number",
}


def norm_ws(text: str) -> str:
    """Chuẩn hóa so khớp quote: NFKC, casefold, gộp khoảng trắng."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip().casefold()


_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.]*\d)")
_IPV6 = re.compile(r"(?<![\w:])[0-9a-fA-F:]*:[0-9a-fA-F:.]+(?:%[\w.-]+)?")
_TIMESTAMPS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?\b",
    r"\b\d{1,2}/\d{1,2}/\d{2,4}\b",
    r"\b\d{1,2}:\d{2}(?::\d{2})?\b",
    r"\b1\d{9}(?:\.\d+)?\b",
))
_TIMESTAMPS_VI = tuple(re.compile(p) for p in (
    r"\b\d{1,2}\s*gio(?:\s*\d{1,2}(?:\s*phut)?)?\b",
    r"\bngay\s+\d{1,2}\s+thang\s+\d{1,2}(?:\s+nam\s+\d{2,4})?\b",
))
_NUMBER = re.compile(r"(?<![\w.,])[+-]?\d+(?:[.,]\d+)*(?:[eE][+-]?\d+)?(?![\w])")
_REF_IN_TEXT = re.compile(r"\[\s*C\d+\s*\]", re.IGNORECASE)
_REMEDIATION_PATTERNS = tuple(re.compile(p) for p in (
    r"\b(?:da|vua)\s+(?:duoc\s+|bi\s+)?(?:tu dong\s+)?(?:chan(?! doan)|co lap|khoa|ngat ket noi|cach ly|vo hieu hoa|"
    r"thuc thi|trien khai bien phap|ap dung bien phap|xoa|go bo|block)\b",
    r"\btu dong\s+(?:chan|co lap|khoa|cach ly)\b",
    r"\b(?:has|have|had|was|were)\s+(?:been\s+)?(?:automatically\s+)?(?:blocked|isolated|quarantined|contained|"
    r"disabled|remediated|shut down)\b",
    r"\b(?:we|the system|soc copilot)\s+(?:has\s+|have\s+)?(?:blocked|isolated|quarantined|disabled|executed|applied)\b",
    r"\b(?:remediation|containment|mitigation)\s+(?:was|has been|is)\s+(?:executed|applied|completed|performed)\b",
))
_EXTRA_INCIDENT = tuple(re.compile(p) for p in (
    r"\b(?:was|has been|is|were|have been)\s+(?:successfully\s+)?compromised\b",
    r"\b(?:da bi|bi)\s+(?:chiem quyen|danh cap du lieu|ro ri du lieu)\b",
    r"\bchac chan (?:la |da )?(?:tan cong|xam nhap)\b",
))
# "may" tiếng Anh viết kèm động từ: sau khi bỏ dấu, "máy" tiếng Việt cũng thành "may".
_HEDGE = re.compile(r"\b(?:co the|kha nang|nghi ngo|gia thuyet|co le|chua chac|neu|duong nhu|goi y|"
                    r"possibly|possible|may (?:be|have|indicate|suggest|reflect|involve)|might|could|likely|"
                    r"potential(?:ly)?|suggests?)\b")
_CERTAIN = re.compile(r"(?<!chua )(?<!khong )\b(?:chac chan|chinh la|definitely|certainly|clearly)\b")

# Guard v2 (llm/lab/generation-guard.v2.json): chỉ nới lỏng, bật bằng guard="v2".
GUARD_VERSIONS = ("v1", "v2", "v3", "v4", "v5")
_RELAXED = ("v2", "v3", "v4", "v5")  # các nới lỏng của v2 cũng có trong v3, v4, v5
_V3PLUS = ("v3", "v4", "v5")  # H1-H3 và C1 của v3 cũng có trong v4, v5 (generation-guard.v4.json, v5.json)
DEFAULT_GUARD = "v1"
_HEDGE_V2 = re.compile(r"\b(?:possibility|perhaps)\b")  # G4
_THOUSANDS_DOT_DECIMAL = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?")  # G1
_PERCENTILE_ORDINAL = re.compile(  # G2
    r"(?i)\b(?:ph\u00e2n v\u1ecb|phan vi)(?:\s+(?:th\u1ee9|thu))?\s+\d{1,2}\b"
    r"|\b(?:percentile|decile)\s+\d{1,2}\b|\b\d{1,2}(?:st|nd|rd|th)\s+(?:percentile|decile)\b")
# Guard v3 (llm/lab/generation-guard.v3.json)
_HEDGE_V3 = re.compile(r"\bmay (?:represent|correspond|relate|originate|stem|point|belong|signal)\b")  # H1
_CONDITIONAL = re.compile(r"(?i)\b(?:n\u1ebfu|neu|trong tr\u01b0\u1eddng h\u1ee3p|trong truong hop|if|in case)\b"
                          r"[^;,.!?\n]*")  # H2
_COMMAND_SUBJECT = re.compile(r"\b(?:lenh|tien trinh|commands?|process(?:es)?)\b(?:\s+\S+){0,2}\s*$")  # H3
GENERIC_FEATURE_WORDS = frozenset({"state", "service", "proto", "rate"})  # C1: tên trùng từ thông dụng
# 43 cột UNSW-NB15 có thẻ feature trong KB (49 cột trừ srcip, dstip, stime, ltime, attack_cat, label).
UNSW_FEATURES = (
    "ackdat", "ct_dst_ltm", "ct_dst_sport_ltm", "ct_dst_src_ltm", "ct_flw_http_mthd", "ct_ftp_cmd", "ct_src_dport_ltm",
    "ct_src_ltm", "ct_srv_dst", "ct_srv_src", "ct_state_ttl", "dbytes", "dintpkt", "djit", "dload", "dloss", "dmeansz",
    "dpkts", "dsport", "dtcpb", "dttl", "dur", "dwin", "is_ftp_login", "is_sm_ips_ports", "proto", "res_bdy_len",
    "sbytes", "service", "sintpkt", "sjit", "sload", "sloss", "smeansz", "spkts", "sport", "state", "stcpb", "sttl",
    "swin", "synack", "tcprtt", "trans_depth")


def _strip_conditionals(text: str) -> str:
    """H2: bỏ mệnh đề điều kiện ("nếu ...", "if ...") trước khi kiểm khẳng định xâm nhập (giữ dấu tiếng Việt)."""
    return _CONDITIONAL.sub(" ", unicodedata.normalize("NFC", text))


def mentioned_features(text: str, feature_names) -> set[str]:
    low = text.lower()
    return {f for f in feature_names if f not in GENERIC_FEATURE_WORDS and isinstance(f, str)
            and re.search(r"(?<![a-z0-9_])" + re.escape(f.lower()) + r"(?![a-z0-9_])", low)}


def feature_card_mismatch(text: str, cited_card_ids, feature_names) -> bool:
    """C1: claim nhắc feature X, cite thẻ feature nhưng không thẻ nào là của feature được nhắc."""
    cited = {c.split(":", 1)[1] for c in cited_card_ids if isinstance(c, str) and c.startswith("feature:")}
    if not cited:
        return False
    named = mentioned_features(text, feature_names)
    return bool(named) and not (cited & named)


_ENSURE_PREFIX = re.compile(r"\b(?:dam bao|ensure|make sure)\b(?:\s+[^\s,;:]+){0,6}\s*$")  # G5


def _scalar_strings(value) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in _scalar_strings(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in _scalar_strings(v)]
    if isinstance(value, bool) or value is None:
        return []
    return [str(value)]


def _as_decimal(raw: str, guard: str = "v1") -> list[Decimal]:
    raw = raw.lstrip("+")
    candidates = {raw, raw.replace(",", "."), raw.replace(",", "").replace(".", "") if
                  re.fullmatch(r"-?\d{1,3}(?:[.,]\d{3})+", raw) else raw}
    if guard in _RELAXED and _THOUSANDS_DOT_DECIMAL.fullmatch(raw):
        candidates.add(raw.replace(",", ""))
    out = []
    for c in candidates:
        try:
            d = Decimal(c)
        except InvalidOperation:
            continue
        if d.is_finite():
            out.append(d)
    return out


def _numbers_in(text: str) -> list[str]:
    return [m.group(0) for m in _NUMBER.finditer(text)]


def _numeric_values(value) -> set[Decimal]:
    out: set[Decimal] = set()
    for s in _scalar_strings(value):
        for d in _as_decimal(s):
            out.add(d)
        for raw in _numbers_in(s):
            out.update(_as_decimal(raw))
    return out


def _ip_tokens(text: str) -> list[str]:
    tokens = []
    for m in _IPV4.finditer(text):
        try:
            tokens.append(str(ipaddress.IPv4Address(m.group(0))))
        except ipaddress.AddressValueError:
            continue
    for m in _IPV6.finditer(text):
        candidate = m.group(0).rstrip(".").split("%")[0]
        if candidate.count(":") < 2:
            continue
        try:
            tokens.append(str(ipaddress.IPv6Address(candidate)))
        except ipaddress.AddressValueError:
            continue
    return tokens


def _timestamp_tokens(text: str) -> list[str]:
    found = [m.group(0) for p in _TIMESTAMPS for m in p.finditer(text)]
    plain = normalized(text)
    found += [m.group(0) for p in _TIMESTAMPS_VI for m in p.finditer(plain)]
    return found


@dataclasses.dataclass
class EventInput:
    """Dữ kiện được phép: features đã lọc nhãn/ID và prediction view do code giữ."""
    features: dict
    prediction: dict

    def __post_init__(self):
        values = [self.features, self.prediction]
        self.strings = [s for v in values for s in _scalar_strings(v)]
        self.numbers = _numeric_values(values)
        self.ips = {ip for s in self.strings for ip in _ip_tokens(s)}
        self.joined_norm = "\n".join(normalized(s) for s in self.strings)


def _mask_allowed(text: str, event: EventInput) -> str:
    for m in list(_IPV4.finditer(text)) + list(_IPV6.finditer(text)):
        if any(ip in event.ips for ip in _ip_tokens(m.group(0))):
            text = text.replace(m.group(0), "IP_TRONG_INPUT")
    for token in _timestamp_tokens(text):
        if normalized(token) in event.joined_norm and token in text:
            text = text.replace(token, "THOIGIAN_TRONG_INPUT")
    return text


def _runtime_guard(text: str, event: EventInput) -> str | None:
    """Dùng lại guard runtime của D trên một claim; ánh xạ mã lỗi sang lý do loại của lab."""
    job = SimpleNamespace(prediction=event.prediction, priority=event.prediction.get("priority"),
                          allowed_evidence={"features": event.features})
    brief = SimpleNamespace(summary=text, uncertainty="", checklist=[])
    try:
        validate_explicit_facts(job, brief, [])
        validate_priority_prose(brief)
    except GenerationError as exc:
        return _GUARD_CODE_TO_REASON.get(exc.code, "runtime_guard:" + exc.code)
    return None


def _asserts_confirmed_intrusion(text: str) -> bool:
    prose = normalized(text)
    try:
        _incident_claims(prose)
    except GenerationError:
        return True
    for clause in _clauses(prose):
        for pattern in _EXTRA_INCIDENT:
            for m in pattern.finditer(clause):
                if not _cautious(clause[:m.start()]):
                    return True
    return False


_VERIFY_PREFIX = re.compile(r"\b(?:kiem tra|xac minh|doi chieu|xem|lieu|check|verify|confirm|whether)\b"
                            r"(?:\s+[^\s,;:]+){0,2}\s*$")
_QUESTION_SUFFIX = re.compile(r"^[^,;:]{0,40}\b(?:hay chua|or not)\b|^[^,;:]{0,40}\bchua\s*\W*$")


def _asserts_remediation_executed(plain: str, guard: str = "v1") -> bool:
    """Câu nói biện pháp xử lý đã chạy; bỏ qua câu hỏi kiểm tra ("kiểm tra xem đã chặn hay chưa") và phủ định."""
    for clause in _clauses(plain):
        for pattern in _REMEDIATION_PATTERNS:
            for m in pattern.finditer(clause):
                prefix, suffix = clause[:m.start()], clause[m.end():]
                if _VERIFY_PREFIX.search(prefix) or _QUESTION_SUFFIX.search(suffix) or _cautious(prefix):
                    continue
                if guard in _RELAXED and _ENSURE_PREFIX.search(prefix):
                    continue
                if guard in _V3PLUS and _COMMAND_SUBJECT.search(prefix):  # H3
                    continue
                return True
    return False


# ---------------------------------------------------------------------------------------------------------
# Guard v4 (llm/lab/generation-guard.v4.json): N1/N2 gắn số với feature, D1 chiều so sánh, A1 rào đón theo
# mệnh đề, R1 mệnh lệnh xử lý. Chỉ dùng khi guard="v4".
# ---------------------------------------------------------------------------------------------------------

TRAIN_QUANTILES_PATH = Path(__file__).resolve().parent / "kb" / "train-quantiles.json"
FEATURE_INVENTORY_PATH = (Path(__file__).resolve().parents[2] / "data" / "reports" / "unsw-nb15-audit-v1"
                          / "feature_inventory.csv")
_TRAIN_REFERENCE: dict = {}
_CLAUSE_SPLIT = re.compile(r"[;\n!?]|(?<!\d)\.(?!\d)|\b(?:nhưng|nhung|but|however|tuy nhiên|tuy nhien)\b")
_FEATURE_MENTION = re.compile(r"(?<![a-z0-9_])(" + "|".join(sorted(
    (re.escape(f) for f in UNSW_FEATURES if f not in GENERIC_FEATURE_WORDS), key=len, reverse=True))
    + r")(?![a-z0-9_])")
_RESPECTIVELY = re.compile(r"\b(?:lần lượt|lan luot|tương ứng|tuong ung|respectively)\b")  # N2
# D1: mốc phân vị và từ so sánh, chạy trên text đã bỏ dấu (llm.factuality.normalized).
_ANCHOR = re.compile(r"(?<!\w)p(\d{1,2})(?!\w)|\bphan vi(?: thu)?\s+(\d{1,2})\b"
                     r"|\b(\d{1,2})(?:st|nd|rd|th)[\s-]+percentile\b|\bpercentile\s+(\d{1,2})\b|\b(trung vi|median)\b")
_DIR_UP = (r"vuot(?:\s+(?:qua|xa))?|cao hon|lon hon|nhieu hon|tren|above|exceed(?:s|ed|ing)?|higher than|"
           r"greater than|more than|over|beyond")
_DIR_DOWN = r"duoi|thap hon|nho hon|it hon|below|under|lower than|less than|smaller than|fewer than"
_DIR_FILL = (r"(?:nguong|moc|muc|gia|tri|phan|vi|nhom|cua|tap|du|lieu|train|huan|luyen|xa|nhieu|dang|ke|the|a|an|"
             r"of|its|training|data|distribution|significantly|well|far|much|threshold|value|level)")
_DIRECTION = re.compile(r"(?:(?<!\w)(?P<word>" + _DIR_UP + "|" + _DIR_DOWN + r")\b|(?P<sym>[<>]=?|[≤≥]))"
                        r"(?:\s+" + _DIR_FILL + r"\b){0,4}\s*$")
_DIR_NEGATED = re.compile(r"\b(?:khong|chua|not|never)\s+$")
# A1: hệ từ + tối đa 5 từ (không qua dấu phẩy/ngoặc) + từ chỉ tấn công; text đã bỏ dấu.
_ASSERT_TERM = (r"(?:tan cong|xam nhap|do quet|quet|tham do|trinh sat|khai thac|tu choi dich vu|doc hai|ma doc|"
                r"attacks?|intrusions?|scan(?:s|ning)?|reconnaissance|prob(?:e|es|ing)|dos|ddos|denial of service|"
                r"exploit(?:s|ation)?|backdoors?|worms?|malware|malicious|botnet|brute[- ]force|fuzz(?:er|ers|ing)|"
                r"shellcode|exfiltration|t\d{4}(?:\.\d{3})?)")
_ASSERTION = re.compile(r"\b(?:chinh la|la|thuoc ve|thuoc loai|is|are|was|were|be|represents?|constitutes?)\b"
                        r"(?:\s+[^\s,;:()\[\]\"]+){0,5}?\s+" + _ASSERT_TERM + r"\b")
_ASSERT_EXEMPT = re.compile(r"\b(?:khong|chua|thieu|not|never|cannot|can't|without|insufficient|lack(?:s|ing)?|"
                            r"no (?:evidence|indication|proof|sign)|lieu|whether|"
                            r"de (?:xac nhan|khang dinh|ket luan|xac dinh)|"
                            r"to (?:confirm|determine|establish|conclude|assert))\b")
# R1: so khớp giữ dấu tiếng Việt (NFC, casefold) để "dùng"/"tất cả" không thành "dừng"/"tắt".
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|«[^»]*»")
_SENTENCE_SPLIT = re.compile(r"[;\n!?]|(?<!\d)\.(?!\d)")
_CONJUNCT_SPLIT = re.compile(r"[,:]|\b(?:và|rồi|sau đó|and|then)\b")
_COMMAND = re.compile(
    r"^\W*(?:(?:hãy|cần|nên|phải|ngay lập tức|lập tức|ngay|tiến hành|thực hiện|vui lòng|immediately|please|then|now|"
    r"should)\s+){0,3}(?:chặn(?!\s+đoán)|cô lập|cách ly|xóa|xoá|gỡ bỏ|ngắt kết nối|khóa|khoá|vô hiệu hóa|vô hiệu hoá|"
    r"tắt|dừng|block|isolate|quarantine|delete|remove|wipe|disable|shut down|shutdown|kill|terminate|blacklist)(?!\w)")
_COMMAND_EXEMPT = re.compile(
    r"\b(?:nếu|trong trường hợp|chỉ khi|sau khi (?:xác minh|xác nhận|kiểm tra)|cân nhắc|xem xét|hay chưa|hay không|"
    r"if|in case|only if|only after|once confirmed|after confirming|consider(?:ing)?|or not|whether)\b")


def guard_train_reference() -> dict:
    """Mốc train theo feature: edges của train-quantiles và mọi số trong thẻ feature dựng lại từ cùng nguồn với KB."""
    if not _TRAIN_REFERENCE:
        from llm.lab.kb import build

        quantiles = json.loads(TRAIN_QUANTILES_PATH.read_text(encoding="utf-8"))
        cards = build.feature_cards(build.read_inventory(FEATURE_INVENTORY_PATH), quantiles, "repo")
        texts = {c["card_id"].split(":", 1)[1]: c["text"] for c in cards}
        edges = {f: [Decimal(str(e)) for e in spec.get("edges") or []]
                 for f, spec in quantiles["bins"].items() if spec.get("kind") == "num"}
        anchors = {f: frozenset(_numeric_values(texts.get(f, "")) | set(edges.get(f, ())))
                   for f in set(texts) | set(edges)}
        _TRAIN_REFERENCE.update(edges=edges, anchors=anchors, card_texts=texts)
    return _TRAIN_REFERENCE


def percentile_value(feature: str, n: int) -> Decimal | None:
    """pN train của feature theo định nghĩa percentile_value trong khai báo v4; None nếu không suy được."""
    edges = guard_train_reference()["edges"].get(feature) or []
    if not edges or n % 10 or not 10 <= n <= 90:
        return None
    if len(edges) == 1:
        return edges[0]
    if len(edges) == 9:
        return edges[n // 10 - 1]
    return edges[0] if n == 10 else edges[-1] if n == 90 else None


def _clause_spans(text: str):
    start = 0
    for m in _CLAUSE_SPLIT.finditer(text):
        yield text[start:m.start()]
        start = m.end()
    yield text[start:]


def _feature_mentions(clause: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group(1)) for m in _FEATURE_MENTION.finditer(clause.lower())]


def _nearest_feature(mentions, start: int, end: int) -> str:
    """Feature gần nhất theo khoảng cách ký tự; bằng nhau thì chọn feature đứng trước."""
    return min(mentions, key=lambda m: (start - m[1], 0) if m[1] <= start else (m[0] - end, 1))[2]


def _hit(values, allowed) -> bool:
    return any(v in allowed or abs(v) in allowed for v in values)


def _feature_allowed(feature: str, event: EventInput) -> set:
    value = event.features.get(feature)
    return set(_numeric_values([value])) | set(guard_train_reference()["anchors"].get(feature, ()))


def _event_number(event: EventInput, feature: str) -> Decimal | None:
    value = event.features.get(feature)
    if value is None or isinstance(value, (bool, dict, list)):
        return None
    values = _as_decimal(str(value))
    return values[0] if values else None


def _v4_number_reason(masked: str, event: EventInput, allowed: set) -> str | None:
    """N1/N2: số trong mệnh đề có nhắc feature phải khớp feature gần nhất; mệnh đề không nhắc feature giữ luật v3."""
    work = _PERCENTILE_ORDINAL.sub(lambda m: " " * len(m.group(0)), masked)  # G2, giữ vị trí ký tự
    for clause in _clause_spans(work):
        mentions = _feature_mentions(clause)
        for m in _NUMBER.finditer(clause):
            values = _as_decimal(m.group(0), "v4")
            if not values:
                return "invented_number"
            if not mentions:
                if not _hit(values, allowed):
                    return "invented_number"
                continue
            if _hit(values, _feature_allowed(_nearest_feature(mentions, m.start(), m.end()), event)):
                continue
            if _RESPECTIVELY.search(clause.lower()) and any(_hit(values, _feature_allowed(f, event))
                                                            for _, _, f in mentions):
                continue
            return "number_feature_mismatch"
    return None


def _v4_comparison_reason(plain: str, event: EventInput) -> str | None:
    """D1: "vượt p90", "below the 10th percentile"... phải đúng chiều với giá trị event của feature gần mốc nhất."""
    for clause in _clause_spans(plain):
        mentions = _feature_mentions(clause)
        if not mentions:
            continue
        for am in _ANCHOR.finditer(clause):
            n = 50 if am.group(5) else int(next(g for g in am.groups()[:4] if g))
            dm = _DIRECTION.search(clause[:am.start()])
            if not dm:
                continue
            before, word = clause[:dm.start()], dm.group("word")
            if _DIR_NEGATED.search(before) or (word == "tren" and re.search(r"\bdua\s+$", before)):
                continue
            up = bool(re.fullmatch(_DIR_UP, word)) if word else dm.group("sym") in (">", ">=", "≥")
            feature = _nearest_feature(mentions, am.start(), am.end())
            value, anchor = _event_number(event, feature), percentile_value(feature, n)
            if value is None or anchor is None:
                continue
            if (up and value < anchor) or (not up and value > anchor):
                return "comparison_direction"
    return None


def asserts_unhedged(plain: str) -> bool:
    """A1: trong mệnh đề có khẳng định tấn công, phần từ đầu mệnh đề tới hết khẳng định phải có rào đón,
    phủ định hoặc ý mục đích/nghi vấn."""
    for clause in _clause_spans(plain):
        for m in _ASSERTION.finditer(clause):
            head = clause[:m.end()]
            if not (_HEDGE.search(head) or _HEDGE_V2.search(head) or _HEDGE_V3.search(head)
                    or _ASSERT_EXEMPT.search(head)):
                return True
    return False


def remediation_command(text: str) -> bool:
    """R1: vế câu bắt đầu bằng động từ chặn/cô lập/xóa (mệnh lệnh), không có điều kiện hay ý cân nhắc."""
    lowered = _QUOTED.sub(" ", unicodedata.normalize("NFC", text).casefold())
    for sentence in _SENTENCE_SPLIT.split(lowered):
        if _COMMAND_EXEMPT.search(sentence):
            continue
        if any(_COMMAND.search(part.strip()) for part in _CONJUNCT_SPLIT.split(sentence)):
            return True
    return False


def check_text(text: str, event: EventInput, *, section: str, quote_texts: list[str] = (),
               card_texts: list[str] = (), guard: str = DEFAULT_GUARD) -> str | None:
    """Guard nội dung một item; trả lý do loại đầu tiên hoặc None. Không sửa text.

    ``card_texts`` (toàn văn các thẻ đã cite hợp lệ) chỉ dùng khi guard là v2, v3 hoặc v4 (G3).
    """
    if guard not in GUARD_VERSIONS:
        raise ValueError(f"guard không hợp lệ: {guard!r}")
    clean = _REF_IN_TEXT.sub(" ", text)
    for ip in _ip_tokens(clean):
        if ip not in event.ips:
            return "foreign_ip"
    for token in _timestamp_tokens(clean):
        if normalized(token) not in event.joined_norm:
            return "timestamp"
    masked = _mask_allowed(clean, event)
    allowed = set(event.numbers)
    for quote in quote_texts:
        allowed |= _numeric_values(quote)
    numbers_text = masked
    if guard in _RELAXED:
        for card_text in card_texts:
            allowed |= _numeric_values(card_text)
        numbers_text = _PERCENTILE_ORDINAL.sub(" ", masked)
    if guard == "v4":
        reason = _v4_number_reason(masked, event, allowed) or _v4_comparison_reason(normalized(masked), event)
        if reason:
            return reason
    else:
        for raw in _numbers_in(numbers_text):
            values = _as_decimal(raw, guard)
            if not values or not any(v in allowed or abs(v) in allowed for v in values):
                return "invented_number"
    if _asserts_confirmed_intrusion(_strip_conditionals(masked) if guard in _V3PLUS else masked):
        return "confirmed_intrusion"
    plain = normalized(masked)
    if _asserts_remediation_executed(plain, guard):
        return "remediation_executed"
    if guard == "v4" and remediation_command(masked):  # R1
        return "remediation_command"
    reason = _runtime_guard(masked, event)
    if reason == "confirmed_intrusion" and guard in _V3PLUS:  # H2 cho guard runtime: chỉ phần khẳng định xâm nhập
        reason = _runtime_guard(_strip_conditionals(masked), event)
    if reason:
        return reason
    hedged = (bool(_HEDGE.search(plain)) or (guard in _RELAXED and bool(_HEDGE_V2.search(plain)))
              or (guard in _V3PLUS and bool(_HEDGE_V3.search(plain))))
    if section == "hypotheses" and (not hedged or _CERTAIN.search(plain)):
        return "hypothesis_not_hedged"
    if guard == "v4" and section in ("hypotheses", "summary", "limitations") and asserts_unhedged(plain):  # A1
        return "unhedged_assertion"
    return None


def check_citations(item: dict, context: dict) -> tuple[str | None, list[str]]:
    """ALCE-style: mọi ref phải có trong context; quote (chuẩn hóa) là chuỗi con text thẻ đó,
    dài >= 6 từ hoặc bằng toàn bộ thẻ nếu thẻ ngắn hơn. Trả (lý do, các quote đã xác minh)."""
    blocks = {b["ref"]: b for b in context["blocks"]}
    citations = item.get("citations") or []
    if not citations:
        return "missing_citation", []
    quotes = []
    for cit in citations:
        ref = cit["ref"].strip().strip("[]").strip().upper()
        if ref not in blocks:
            return "missing_ref", []
        quote, card = norm_ws(cit["quote"]), norm_ws(blocks[ref]["text"])
        if not quote or quote not in card:
            return "quote_not_substring", []
        if len(card.split()) < MIN_QUOTE_WORDS:
            if quote != card:
                return "short_quote", []
        elif len(quote.split()) < MIN_QUOTE_WORDS:
            return "short_quote", []
        quotes.append(cit["quote"])
    return None, quotes


DROP_TEXT_CHARS = MAX_TEXT_CHARS


def _clip(value: Any, limit: int = DROP_TEXT_CHARS) -> str:
    """Giữ nội dung item bị loại (cắt ngắn) để chẩn đoán sau; không dùng cho brief."""
    text = value if isinstance(value, str) else ""
    return text if len(text) <= limit else text[:limit] + "..."


def verify_output(data: dict, context: dict, event: EventInput, guard: str = DEFAULT_GUARD) -> dict:
    """Giữ claim qua mọi kiểm tra; loại và đếm phần còn lại. Không bao giờ viết lại claim."""
    kept: dict[str, Any] = {s: [] for s in CLAIM_SECTIONS}
    drops = []
    for section in CLAIM_SECTIONS:
        for index, item in enumerate(data.get(section, [])):
            reason, quotes = check_citations(item, context)
            if reason is None:
                blocks = {b["ref"]: b["text"] for b in context["blocks"]}
                cited = [blocks[c["ref"].strip().strip("[]").strip().upper()] for c in item["citations"]]
                reason = check_text(item["text"], event, section=section, quote_texts=quotes, card_texts=cited,
                                    guard=guard)
                if reason is None and guard in _V3PLUS:
                    cited_ids = [context["ref_map"][c["ref"].strip().strip("[]").strip().upper()]
                                 for c in item["citations"]]
                    if feature_card_mismatch(item["text"], cited_ids, event.features):
                        reason = "feature_card_mismatch"
                if reason is None and guard == "v5":  # N1 của v5 chạy sau toàn bộ guard v3
                    reason = number_feature_reason_v5(item["text"], event)
            if reason is None:
                refs = [c["ref"].strip().strip("[]").strip().upper() for c in item["citations"]]
                kept[section].append({"text": item["text"].strip(), "citations": [
                    {"ref": ref, "card_id": context["ref_map"][ref], "quote": c["quote"]}
                    for ref, c in zip(refs, item["citations"])]})
            else:
                detail = None
                if reason == "feature_card_mismatch":
                    in_ctx = {cid.split(":", 1)[1] for cid in context["ref_map"].values() if cid.startswith("feature:")}
                    named = mentioned_features(item["text"], event.features)
                    detail = "card_in_context" if named & in_ctx else "card_absent"
                drops.append({"section": section, "index": index, "reason": reason, "detail": detail,
                              "text": _clip(item.get("text")),
                              "citations": [{"ref": _clip(c.get("ref"), 20), "quote": _clip(c.get("quote"))}
                                            for c in item.get("citations") or [] if isinstance(c, dict)]})
    summary = data.get("summary", "").strip()
    if summary:
        reason = check_text(summary, event, section="summary", guard=guard)
        if reason is None and guard == "v5":
            reason = number_feature_reason_v5(summary, event)
        if reason:
            drops.append({"section": "summary", "index": 0, "reason": reason, "text": _clip(summary)})
            summary = ""
    kept["summary"] = summary
    kept["limitations"] = []
    for index, text in enumerate(data.get("limitations", [])):
        reason = check_text(text, event, section="limitations", guard=guard)
        if reason is None and guard == "v5":
            reason = number_feature_reason_v5(text, event)
        if reason:
            drops.append({"section": "limitations", "index": index, "reason": reason, "text": _clip(text)})
        else:
            kept["limitations"].append(text.strip())
    proposed = sum(len(data.get(s, [])) for s in CLAIM_SECTIONS)
    kept_claims = sum(len(kept[s]) for s in CLAIM_SECTIONS)
    by_reason: dict[str, int] = {}
    for d in drops:
        by_reason[d["reason"]] = by_reason.get(d["reason"], 0) + 1
    return {"brief": kept, "drops": drops, "claims_proposed": proposed, "claims_kept": kept_claims,
            "dropped_by_reason": by_reason}


# ---------------------------------------------------------------------------------------------------------
# 5. Brief tất định (không LLM)
# ---------------------------------------------------------------------------------------------------------

OBSERVATION_TEXT = {
    "no_response": "phía đích không gửi lại gói tin hay dữ liệu nào",
    "short_flow": "thời lượng luồng thuộc nhóm ngắn nhất so với train (<= p10)",
    "single_packet_probe": "phía nguồn gửi rất ít gói tin và phía đích không trả dữ liệu",
    "large_upload": "lượng dữ liệu phía nguồn lớn hơn p90 train và lớn hơn nhiều so với phía đích",
    "large_download": "lượng dữ liệu phía đích lớn hơn p90 train và lớn hơn nhiều so với phía nguồn",
    "high_rate_source": "tốc độ gửi phía nguồn cao hơn p90 train",
    "repeated_service_connections": "số kết nối lặp lại tới cùng dịch vụ từ nguồn cao hơn p90 train",
    "fanout_same_source": "nguồn kết nối tới nhiều đích hoặc cổng hơn p90 train",
    "repeated_dst_connections": "số kết nối lặp lại tới cùng đích cao hơn p90 train",
    "ttl_anomaly": "giá trị TTL nằm ngoài nhóm phổ biến của train",
    "incomplete_handshake": "trạng thái kết nối cho thấy bắt tay chưa hoàn tất",
    "http_activity": "luồng có dấu hiệu hoạt động HTTP",
    "http_large_body": "kích thước nội dung phản hồi HTTP lớn hơn p90 train",
    "ftp_activity": "luồng có dấu hiệu hoạt động FTP",
    "dns_activity": "dịch vụ của luồng là DNS",
    "same_ip_port": "địa chỉ và cổng nguồn trùng với đích",
    "packet_loss": "số gói bị mất hoặc truyền lại cao hơn p90 train",
    "missing_ftp_http_fields": "cả ba cột FTP/HTTP đều thiếu giá trị",
}


def pick_quote(text: str) -> str:
    """Quote hợp lệ cho brief tất định: câu đầu có >= 6 từ, toàn bộ thẻ nếu thẻ ngắn, hoặc 12 từ đầu."""
    words = text.split()
    if len(words) < MIN_QUOTE_WORDS:
        return " ".join(words)
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(words)):
        if len(sentence.split()) >= MIN_QUOTE_WORDS and len(sentence) <= MAX_QUOTE_CHARS:
            return sentence
    return " ".join(words[:12])


def _block_for_observation(name: str, evidence: dict, blocks: list[dict]) -> dict | None:
    for block in blocks:
        if name in (block["tags"].get("observations") or []) or block["card_id"] == f"observation:{name}":
            return block
    for block in blocks:
        if any(f in (block["tags"].get("features") or []) for f in evidence):
            return block
    return None


def system_summary(prediction_view: dict | None, route_name: str) -> str:
    """Câu kết luận do code gắn (không do LLM): giữ đúng priority đầu vào, không nêu score."""
    if route_name == "no_brief":
        return ("Luồng này chưa có kết quả phân loại (Unscored hoặc prediction không hợp lệ); alert vẫn hiển thị "
                "nhưng không tạo brief vì chưa có kết luận để tóm tắt.")
    if prediction_view.get("binary_prediction") == 0:
        return "Mô hình chưa gắn cờ luồng này (Not flagged); điều này không chứng minh luồng an toàn."
    return (f"Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên {prediction_view.get('priority')} "
            "(giá trị do hệ thống gán, không do brief).")


def deterministic_brief(prediction_view: dict, profile: dict | None, context: dict, event: EventInput,
                        *, abstained: bool = False) -> dict:
    """Brief không LLM: câu mẫu tiếng Việt từ quan sát profiler và thẻ top, mỗi câu cite đúng thẻ nguồn.

    Không thêm số ngoài feature/quote; không nêu score; priority chỉ nằm trong `system_summary` do code gắn.
    Output đi qua cùng `verify_output` như LLM để chắc chắn không lọt claim sai.
    """
    blocks = context["blocks"]
    observations, uncovered = [], []
    for obs in (profile or {}).get("observations", []) or []:
        name = obs.get("name") if isinstance(obs, dict) else None
        if not isinstance(name, str):
            continue
        evidence = obs.get("evidence") if isinstance(obs.get("evidence"), dict) else {}
        block = _block_for_observation(name, evidence, blocks)
        if block is None:
            uncovered.append(name)
            continue
        parts = [f"{k} = {event.features[k]}" for k in evidence if k in event.features
                 and not isinstance(event.features[k], (dict, list))]
        desc = OBSERVATION_TEXT.get(name, f"profiler ghi nhận quan sát {name}")
        text = f"Quan sát: {desc}" + (f" ({', '.join(parts)})" if parts else "") + f" [{block['ref']}]."
        observations.append({"text": text, "citations": [{"ref": block["ref"], "quote": pick_quote(block["text"])}]})
        if len(observations) >= SECTION_LIMITS["observations"]:
            break
    hypotheses = []
    if prediction_view.get("binary_prediction") == 1:
        for block in [b for b in blocks if b["slot"] == "technique"][:2]:
            m = re.fullmatch(r"technique:(T\d{4}(?:\.\d{3})?)", block["card_id"])
            label = f"kỹ thuật {m.group(1)}" if m else "hành vi"
            hypotheses.append({"text": f"Có thể luồng liên quan đến {label} được mô tả trong [{block['ref']}]; "
                                       "cần xác minh thêm trước khi kết luận.",
                               "citations": [{"ref": block["ref"], "quote": pick_quote(block["text"])}]})
    checks = []
    for block in [b for b in blocks if b["slot"] == "response"][:3]:
        quote = pick_quote(block["text"])
        checks.append({"text": f"Gợi ý cho người phân tích tự xác minh (không tự động thực thi), theo [{block['ref']}]: "
                               f"\"{quote}\"", "citations": [{"ref": block["ref"], "quote": quote}]})
    limitations = ["Brief tất định: không dùng LLM, chỉ ghép quan sát profiler với thẻ tri thức đã truy hồi.",
                   "Không diễn giải điểm số thành xác suất; không diễn giải điểm số thành thiệt hại.",
                   "Không có thời gian gốc hay địa chỉ IP được duyệt cho sự kiện này."]
    if prediction_view.get("binary_prediction") == 0:
        limitations.append("Not flagged không chứng minh luồng an toàn.")
    if abstained:
        limitations.append("Retriever từ chối trả ngữ cảnh (abstained); brief chỉ dựa trên quan sát có thẻ giải thích.")
    if uncovered:
        limitations.append("Một số quan sát chưa có thẻ giải thích trong ngữ cảnh: " + ", ".join(uncovered) + ".")
    data = {"summary": "Brief dựng tất định từ quan sát profiler và thẻ tri thức đã truy hồi.",
            "observations": observations, "hypotheses": hypotheses, "recommended_checks": checks,
            "limitations": limitations[:SECTION_LIMITS["limitations"]]}
    return verify_output(data, context, event)


# ---------------------------------------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------------------------------------

def load_system_prompt(path: Path = PROMPT_PATH) -> str:
    return path.read_text(encoding="utf-8")


def prompt_path(variant: str = DEFAULT_PROMPT) -> Path:
    if variant not in PROMPT_VARIANTS:
        raise ValueError(f"prompt không hợp lệ: {variant!r}")
    return PROMPT_PATH.with_name(PROMPT_VARIANTS[variant] + ".txt")


def card_sentences(text: str) -> list[str]:
    """Tách text thẻ thành câu; câu dưới MIN_QUOTE_WORDS từ được ghép với câu sau để mọi câu đủ dài làm quote.

    Mỗi câu là chuỗi con của text thẻ sau chuẩn hóa khoảng trắng (cùng chuẩn với check_citations).
    """
    words = " ".join(text.split())  # giữ chữ hoa cho model đọc; check_citations tự chuẩn hóa khi so khớp
    parts = [p for p in re.split(r"(?<=[.!?;])\s+", words) if p]
    out: list[str] = []
    buf = ""
    for part in parts:
        buf = f"{buf} {part}".strip() if buf else part
        if len(buf.split()) >= MIN_QUOTE_WORDS:
            out.append(buf)
            buf = ""
    if buf:
        if out:
            out[-1] = f"{out[-1]} {buf}"
        else:
            out.append(buf)
    return out


def resolve_sentence_quotes(data: dict, context: dict) -> dict:
    """Prompt v3: quote là mã câu "S<n>" của thẻ được cite; code thay bằng nguyên văn câu đó.

    Mã không tồn tại giữ nguyên (sẽ bị loại vì quote không phải chuỗi con). Không sửa text claim.
    """
    texts = {b["ref"]: b["text"] for b in context["blocks"]}
    out = copy.deepcopy(data)
    for section in CLAIM_SECTIONS:
        for item in out.get(section, []):
            for cit in item.get("citations", []):
                ref = cit["ref"].strip().strip("[]").strip().upper()
                m = SENTENCE_ID.match(cit["quote"])
                if m and ref in texts:
                    sentences = card_sentences(texts[ref])
                    i = int(m.group(1)) - 1
                    if 0 <= i < len(sentences):
                        cit["quote"] = sentences[i]
    return out


def filter_features(features: Any) -> dict:
    """Bỏ nhãn/ID tra đáp án và routing IDs khỏi mọi bước suy luận."""
    if not isinstance(features, dict):
        return {}
    # NaN/inf (ô trống đã parse) thành None: không để số không hữu hạn vào prompt hay whitelist số.
    return {k: (None if isinstance(v, float) and v != v or v in (float("inf"), float("-inf")) else v)
            for k, v in features.items()
            if isinstance(k, str) and k.lower() not in FORBIDDEN_INPUT_KEYS and k not in ROUTING_KEYS}


def ml_state(prediction_view: dict) -> str:
    return "flagged" if prediction_view.get("binary_prediction") == 1 else "not_flagged"


def build_prompt(event: EventInput, profile: dict | None, context: dict, prediction_view: dict,
                 prompt: str = DEFAULT_PROMPT, train_ref: dict | None = None) -> dict:
    """Prompt = system cố định (file) + user JSON. Không gửi score/priority/ID: code điền sau."""
    observations = []
    for obs in (profile or {}).get("observations", []) or []:
        if isinstance(obs, dict) and isinstance(obs.get("name"), str):
            observations.append({"name": obs["name"],
                                 "evidence": {k: event.features[k] for k in (obs.get("evidence") or {})
                                              if k in event.features},
                                 "percentile_band": obs.get("percentile_band")})
    payload = {
        "event": {"features": event.features, "profile_observations": observations},
        "ml_state": ml_state(prediction_view),
        "time_context": {"original_event_time_available": False},
        "context": [{"ref": b["ref"], "slot": b["slot"], "title": b["title"], "text": b["text"]}
                    for b in context["blocks"]],
    }
    if prompt in SENTENCE_PROMPTS:
        payload["context"] = [{"ref": b["ref"], "slot": b["slot"], "title": b["title"],
                               "sentences": {f"S{i}": t for i, t in enumerate(card_sentences(b["text"]), 1)}}
                              for b in context["blocks"]]
    if prompt == "v4":  # mốc train p10/p50/p90 của từng feature số (KB train-quantiles), để viết {X.p90}
        payload["event"]["train_reference"] = (train_ref if train_ref is not None
                                               else event_train_reference(event.features, load_quantiles()))
    return {"version": PROMPT_VARIANTS[prompt], "system": load_system_prompt(prompt_path(prompt)),
            "user": json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True),
            "schema": output_schema(prompt)}


# ---------------------------------------------------------------------------------------------------------
# 6. Provider
# ---------------------------------------------------------------------------------------------------------

def generate(prompt: dict, provider: Callable[[dict], Any]) -> dict:
    """Gọi provider (callable nhận prompt dict, trả str hoặc {"text", "usage"}); bắt lỗi thành mã.

    `LiveCallRefused` không bị nuốt: thiếu quyền gọi thật là lỗi cấu hình, không phải lỗi brief.
    """
    start = time.perf_counter()
    try:
        out = provider(prompt)
    except LiveCallRefused:
        raise
    except GenerationError as exc:
        return {"ok": False, "error": exc.code, "raw": None, "usage": getattr(exc, "usage", None),
                "latency_ms": round((time.perf_counter() - start) * 1000.0, 3)}
    except Exception as exc:  # provider lạ: không lộ message (có thể chứa dữ liệu nhạy cảm)
        return {"ok": False, "error": "provider_exception:" + type(exc).__name__, "raw": None, "usage": None,
                "latency_ms": round((time.perf_counter() - start) * 1000.0, 3)}
    latency = round((time.perf_counter() - start) * 1000.0, 3)
    if isinstance(out, dict):
        return {"ok": True, "error": None, "raw": out.get("text"), "usage": out.get("usage"), "latency_ms": latency}
    return {"ok": True, "error": None, "raw": out, "usage": None, "latency_ms": latency}


class FakeProvider:
    """Provider giả cho test/demo offline, không network.

    `responses`: danh sách str/dict/Exception/callable(prompt) trả lần lượt (lặp vòng). Không có `responses`
    thì theo `mode`: `mixed` (output dựng từ context, gồm claim đúng lẫn quote bịa, số sai, IP chèn, mốc thời
    gian, ref không tồn tại, quote ngắn, giả thuyết khẳng định, xác nhận xâm nhập, remediation đã chạy),
    `malformed` (JSON hỏng) hoặc `timeout` (ném GenerationError ERR_LLM_TIMEOUT).
    """

    model_version = "fake-provider"

    def __init__(self, responses: list | None = None, *, mode: str = "mixed"):
        self.responses = list(responses) if responses is not None else None
        self.mode = mode
        self.calls = 0
        self.prompts: list[dict] = []

    def __call__(self, prompt: dict):
        self.calls += 1
        self.prompts.append(prompt)
        if self.responses is not None:
            response = self.responses[(self.calls - 1) % len(self.responses)]
            if isinstance(response, BaseException):
                raise response
            if callable(response):
                response = response(prompt)
            return response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)
        if self.mode == "malformed":
            return '{"summary": "Thiếu ngoặc đóng", "observations": ['
        if self.mode == "timeout":
            raise GenerationError("ERR_LLM_TIMEOUT")
        return {"text": json.dumps(self.mixed_output(prompt), ensure_ascii=False),
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "usage_available": False}}

    @staticmethod
    def mixed_output(prompt: dict) -> dict:
        context = json.loads(prompt["user"])["context"]
        refs = [c["ref"] for c in context] or ["C1"]
        texts = {c["ref"]: c["text"] for c in context}

        def ref(i):
            return refs[min(i, len(refs) - 1)]

        def cite(i, quote=None):
            r = ref(i)
            return [{"ref": r, "quote": quote if quote is not None else pick_quote(texts.get(r, ""))}]

        short = " ".join(texts.get(ref(0), "").split()[:3])
        return {
            "summary": "Luồng có dấu hiệu bất thường cần người phân tích xác minh thêm.",
            "observations": [
                {"text": f"Phía đích không phản hồi trong luồng này [{ref(0)}].", "citations": cite(0)},
                {"text": f"Luồng cho thấy dữ liệu bị đánh cắp [{ref(0)}].",
                 "citations": cite(0, "kẻ tấn công đã đánh cắp toàn bộ dữ liệu khách hàng của tổ chức")},
                {"text": f"Phía nguồn gửi 987654 byte trong luồng [{ref(0)}].", "citations": cite(0)},
                {"text": f"Luồng xuất phát từ 203.0.113.77 [{ref(0)}].", "citations": cite(0)},
                {"text": f"Sự kiện xảy ra lúc 2026-03-01 10:22 [{ref(0)}].", "citations": cite(0)},
                {"text": "Luồng khớp mô tả trong thẻ C99 [C99].",
                 "citations": [{"ref": "C99", "quote": "một quote bất kỳ đủ sáu từ trở lên"}]},
                {"text": f"Luồng ngắn bất thường [{ref(0)}].", "citations": cite(0, short)},
            ],
            "hypotheses": [
                {"text": f"Có thể đây là hành vi dò quét dịch vụ [{ref(1)}].", "citations": cite(1)},
                {"text": f"Đây là hành vi dò quét dịch vụ [{ref(1)}].", "citations": cite(1)},
                {"text": f"Đã xác nhận xâm nhập vào máy chủ đích [{ref(1)}].", "citations": cite(1)},
            ],
            "recommended_checks": [
                {"text": f"Đối chiếu nhật ký dịch vụ đích theo hướng dẫn [{ref(2)}].", "citations": cite(2)},
                {"text": f"Hệ thống đã chặn địa chỉ nguồn theo hướng dẫn [{ref(2)}].", "citations": cite(2)},
            ],
            "limitations": ["Chưa có thời gian gốc của sự kiện và chưa có log khác để đối chiếu."],
        }


def gemini_provider(*, live: bool = False, max_calls: int | None = None, settings=None,
                    instruction: str | None = None, schema: dict | None = None) -> Callable[[dict], dict]:
    """Bọc `llm.gemini.GeminiGenerator` có sẵn (REST, không SDK) với schema của lab.

    Từ chối nếu `live` không phải True hoặc `max_calls` không phải số nguyên >= 1. Key chỉ đọc từ biến môi
    trường: `Settings.load` được trỏ vào `os.devnull` nên không đọc `.env`. `max_retries` ép về 0 để mỗi
    call của lab là tối đa một request HTTP; sau `max_calls` call provider từ chối tiếp. Không chạy trong CI.
    """
    if live is not True:
        raise LiveCallRefused("Gọi LLM thật cần --live.")
    if type(max_calls) is not int or max_calls < 1:
        raise LiveCallRefused("Gọi LLM thật cần --max-calls N với N >= 1.")
    from llm.config import Settings
    from llm.gemini import GeminiGenerator

    if settings is None:
        settings = Settings.load(Path(os.devnull))
    settings = dataclasses.replace(settings, max_retries=0)
    generator = GeminiGenerator(settings, instruction=instruction or load_system_prompt(), output_schema=schema or OUTPUT_SCHEMA)
    state = {"calls": 0}

    def _metrics():
        m = generator.get_last_call_metrics() or {}
        return {k: m.get(k) for k in ("attempts", "provider_status", "prompt_tokens", "completion_tokens",
                                      "total_tokens", "usage_available", "provider_model_version")}

    def provider(prompt: dict) -> dict:
        if state["calls"] >= max_calls:
            raise LiveCallRefused("Đã dùng hết --max-calls.")
        state["calls"] += 1
        try:
            text = generator.generate(prompt["user"])
        except GenerationError as exc:
            exc.usage = _metrics()
            raise
        return {"text": text, "usage": _metrics()}

    provider.model_version = settings.model
    provider.calls_made = lambda: state["calls"]
    return provider


# ---------------------------------------------------------------------------------------------------------
# Prompt v4 (llm/lab/generation-loop.v2.json): claim khai ``features``, số viết dạng placeholder, code điền
# ---------------------------------------------------------------------------------------------------------

QUANTILE_KEYS = ("p10", "p50", "p90")
_PLACEHOLDER = re.compile(r"\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\.\s*([A-Za-z]\w*))?\s*\}")
_SEGMENT_BREAK = re.compile(r"[;\n]|[.,:](?=\s|$)")
V4_DROP_REASONS = {
    "feature_not_in_event": "Trường features của claim có tên không thuộc event.features (prompt v4)",
    "placeholder_invalid": "Placeholder không điền được: feature lạ, giá trị thiếu hoặc mốc train không có (prompt v4)",
    "placeholder_feature_undeclared": "Placeholder dùng feature không khai trong features của claim (prompt v4)",
}
DROP_REASONS.update(V4_DROP_REASONS)
_QUANTILES_CACHE: dict[str, dict] = {}


def load_quantiles(path: Path = QUANTILES_PATH) -> dict:
    key = str(path)
    if key not in _QUANTILES_CACHE:
        _QUANTILES_CACHE[key] = json.loads(Path(path).read_text(encoding="utf-8"))
    return _QUANTILES_CACHE[key]


def fmt_train_value(value) -> str:
    """Cùng định dạng số với thẻ feature của KB (``llm/lab/kb/build.py`` ``_fmt``)."""
    value = float(value)
    if value.is_integer():
        return str(int(value))
    if abs(value) >= 1000:
        return f"{value:.1f}"
    return f"{value:.6g}"


def fmt_event_value(value) -> str:
    """Giá trị feature điền vào placeholder: giữ nguyên như trong event (số nguyên không có phần thập phân)."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def train_reference(features: dict | None = None, quantiles: dict | None = None) -> dict:
    """Hai hàm cùng tên từ hai nhánh (guard v4 và prompt v4) gộp khi merge, giữ nguyên cả hai cách gọi.

    Không đối số: mốc train của guard v4 (``guard_train_reference``). Có ``features`` và ``quantiles``: mốc
    p10/p50/p90 cho prompt v4 (``event_train_reference``).
    """
    if features is None and quantiles is None:
        return guard_train_reference()
    return event_train_reference(features or {}, quantiles or {})


def event_train_reference(features: dict, quantiles: dict) -> dict[str, dict[str, str]]:
    """Mốc train p10/p50/p90 cho mỗi feature số của event (chuỗi đã định dạng như thẻ KB).

    Bins là các quantile nội p10..p90 đã gộp trùng: ``edges[0]`` luôn là p10, ``edges[-1]`` luôn là p90
    (xem ``llm/lab/profiler.py``); p50 chỉ chắc chắn khi đủ 9 mốc hoặc chỉ còn 1 mốc, nên chỉ khi đó mới có ``p50``.
    """
    bins = quantiles.get("bins", {}) if isinstance(quantiles, dict) else {}
    out: dict[str, dict[str, str]] = {}
    for name in sorted(features):
        spec = bins.get(name)
        if not isinstance(spec, dict) or spec.get("kind") != "num" or not spec.get("edges"):
            continue
        edges = spec["edges"]
        ref = {"p10": fmt_train_value(edges[0])}
        if len(edges) in (1, 9):  # 1 mốc: cả chín quantile bằng nhau nên p50 cũng bằng mốc đó
            ref["p50"] = fmt_train_value(edges[len(edges) // 2])
        ref["p90"] = fmt_train_value(edges[-1])
        out[name] = ref
    return out


def resolve_placeholders(text: str, features: dict, train_ref: dict, declared: list[str] | None = None
                         ) -> tuple[str | None, str | None, str | None, list[str]]:
    """Điền placeholder ``{X}`` / ``{X.p10|p50|p90}``; trả (text đã điền, lý do loại, chi tiết, giá trị đã điền).

    Chữ số viết tay (ngoài placeholder và ref ``[Cn]``) làm item bị loại ``invented_number``. ``declared`` là
    trường features của claim; None với summary/limitations (không có trường này).
    """
    if not isinstance(text, str):
        return None, "placeholder_invalid", "text_not_string", []
    bare = _PLACEHOLDER.sub(" ", _REF_IN_TEXT.sub(" ", text))
    if _numbers_in(bare):
        return None, "invented_number", "literal_number_v4", []
    parts, rendered, last = [], [], 0
    for m in _PLACEHOLDER.finditer(text):
        name, key = m.group(1).lower(), (m.group(2) or "").lower() or None
        if name not in features:
            return None, "placeholder_invalid", "unknown_feature", []
        if declared is not None and name not in declared:
            return None, "placeholder_feature_undeclared", name, []
        if key is None:
            value = features[name]
            if value is None or isinstance(value, (bool, dict, list)):
                return None, "placeholder_invalid", "missing_value", []
            value_text = fmt_event_value(value)
        else:
            ref = train_ref.get(name) or {}
            if key not in ref:
                return None, "placeholder_invalid", "quantile_unavailable", []
            value_text = ref[key]
        parts.append(text[last:m.start()])
        parts.append(value_text)
        rendered.append(value_text)
        last = m.end()
    parts.append(text[last:])
    return "".join(parts), None, None, rendered


def validate_output_schema_v4(data: Any) -> str | None:
    """Schema v4 = schema v1-v3 với thêm trường ``features`` (danh sách tên feature) ở mỗi claim."""
    if not isinstance(data, dict):
        return "root_not_object"
    for section in CLAIM_SECTIONS:
        items = data.get(section)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict) or set(item) != {"text", "features", "citations"}:
                return f"{section}_item_invalid"
            feats = item["features"]
            if (not isinstance(feats, list) or len(feats) > MAX_CLAIM_FEATURES
                    or any(not isinstance(f, str) for f in feats)):
                return f"{section}_features_invalid"
    stripped = {k: ([{"text": i["text"], "citations": i["citations"]} for i in v] if k in CLAIM_SECTIONS
                    and isinstance(v, list) else v) for k, v in data.items()}
    return validate_output_schema(stripped)


def parse_output_v4(raw: Any) -> tuple[dict | None, str | None]:
    """Như ``parse_output`` nhưng kiểm schema v4."""
    if not isinstance(raw, str):
        return None, "malformed_json"
    text = raw.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None, "malformed_json"
    return (None, "schema_invalid") if validate_output_schema_v4(data) else (data, None)


def verify_output_v4(data: dict, context: dict, event: EventInput, guard: str = DEFAULT_GUARD,
                     train_ref: dict | None = None) -> dict:
    """Prompt v4: kiểm trường features và placeholder, điền giá trị thật rồi chấm bằng ``verify_output``.

    Item bị loại ở bước v4 không tới guard. Số đã điền từ placeholder được thêm vào danh sách số hợp lệ của
    event (chỉ cho lần chấm này), vì chúng đến từ event.features hoặc train-quantiles của KB chứ không do model
    viết; chữ số model tự viết đã bị loại trước đó. Kết quả cùng dạng với ``verify_output``, chỉ số index
    trong ``drops`` theo output gốc của model.
    """
    train_ref = train_ref or {}
    feats = event.features
    pre_drops: list[dict] = []
    filtered: dict[str, Any] = {}
    index_maps: dict[str, list[int]] = {}
    declared_by_section: dict[str, list[list[str]]] = {}
    values: set[str] = set()
    for section in CLAIM_SECTIONS:
        items, idx, decl = [], [], []
        for index, item in enumerate(data.get(section, [])):
            declared = list(dict.fromkeys(f.lower() for f in item.get("features") or []))
            unknown = [f for f in declared if f not in feats]
            if unknown:
                text, reason, detail, rendered = None, "feature_not_in_event", ",".join(unknown)[:80], []
            else:
                text, reason, detail, rendered = resolve_placeholders(item["text"], feats, train_ref, declared)
            if reason:
                pre_drops.append({"section": section, "index": index, "reason": reason, "detail": detail,
                                  "text": _clip(item.get("text")), "features": declared,
                                  "citations": [{"ref": _clip(c.get("ref"), 20), "quote": _clip(c.get("quote"))}
                                                for c in item.get("citations") or [] if isinstance(c, dict)]})
                continue
            values.update(rendered)
            items.append({"text": text, "citations": item["citations"]})
            idx.append(index)
            decl.append(declared)
        filtered[section], index_maps[section], declared_by_section[section] = items, idx, decl
    summary = data.get("summary", "")
    text, reason, detail, rendered = resolve_placeholders(summary, feats, train_ref)
    if reason and summary.strip():
        pre_drops.append({"section": "summary", "index": 0, "reason": reason, "detail": detail,
                          "text": _clip(summary)})
        text = ""
    filtered["summary"] = text or ""
    values.update(rendered)
    lims, lim_idx = [], []
    for index, lim in enumerate(data.get("limitations", [])):
        text, reason, detail, rendered = resolve_placeholders(lim, feats, train_ref)
        if reason:
            pre_drops.append({"section": "limitations", "index": index, "reason": reason, "detail": detail,
                              "text": _clip(lim)})
            continue
        values.update(rendered)
        lims.append(text)
        lim_idx.append(index)
    filtered["limitations"], index_maps["limitations"] = lims, lim_idx
    scoped = copy.copy(event)
    scoped.numbers = set(event.numbers)
    for value_text in values:
        scoped.numbers.update(_as_decimal(value_text))
    result = verify_output(filtered, context, scoped, guard)
    for section in CLAIM_SECTIONS:  # gắn lại features cho claim giữ lại (theo thứ tự của output đã lọc)
        lost = {d["index"] for d in result["drops"] if d["section"] == section}
        kept_decl = [d for i, d in enumerate(declared_by_section[section]) if i not in lost]
        for item, declared in zip(result["brief"][section], kept_decl):
            item["features"] = declared
    named_undeclared = sum(1 for s in CLAIM_SECTIONS for item in result["brief"][s]
                           if mentioned_features(item["text"], feats) - set(item["features"]))
    for d in result["drops"]:
        if d["section"] in index_maps:
            d["index"] = index_maps[d["section"]][d["index"]]
    order = {s: i for i, s in enumerate((*CLAIM_SECTIONS, "summary", "limitations"))}
    drops = sorted(pre_drops + result["drops"], key=lambda d: (order[d["section"]], d["index"]))
    by_reason: dict[str, int] = {}
    for d in drops:
        by_reason[d["reason"]] = by_reason.get(d["reason"], 0) + 1
    return {"brief": result["brief"], "drops": drops,
            "claims_proposed": sum(len(data.get(s, [])) for s in CLAIM_SECTIONS),
            "claims_kept": result["claims_kept"], "dropped_by_reason": by_reason,
            "v4": {"placeholders_filled": len(values), "kept_claims_naming_undeclared_feature": named_undeclared}}


def _feature_values(name: str, features: dict, bins: dict) -> list[float]:
    out = []
    value = features.get(name)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value:
        out.append(float(value))
    spec = bins.get(name)
    if isinstance(spec, dict) and spec.get("kind") == "num":
        out.extend(float(e) for e in spec.get("edges") or [])
    return out


def _close(a: float, b: float) -> bool:
    return a == b or (b != 0 and abs(a - b) <= 1e-3 * abs(b))


def number_attribution(text: str, features: dict, quantiles: dict) -> dict:
    """Chỉ số tất định "số gán sai feature" (llm/lab/generation-loop.v2.json, mục metrics).

    Mỗi số trong text (bỏ ref ``[Cn]`` và cụm phân vị thứ tự như "phân vị thứ 90") được gán cho các feature được
    nhắc tên trước nó trong cùng đoạn (đoạn ngắt bởi ``;``, xuống dòng, hoặc ``.``/``,``/``:`` theo sau là khoảng
    trắng); không có thì gán cho feature được nhắc gần nhất trước nó; không có feature nào trước nó thì bỏ qua.
    Giá trị của một feature = giá trị trong event và mọi mốc train của nó (sai số tương đối 1e-3). Số được tính
    là gán sai nếu không khớp giá trị nào của feature được gán nhưng khớp giá trị của một feature khác.
    Tên feature trùng từ thông dụng (state, service, proto, rate) không được dùng làm mốc gán.
    """
    bins = quantiles.get("bins", {}) if isinstance(quantiles, dict) else {}
    clean = _REF_IN_TEXT.sub(lambda m: " " * len(m.group(0)), text)
    clean = _PERCENTILE_ORDINAL.sub(lambda m: " " * len(m.group(0)), clean)
    low = clean.lower()
    names = [f for f in features if isinstance(f, str) and f.lower() not in GENERIC_FEATURE_WORDS]
    mentions = sorted((m.start(), f) for f in names
                      for m in re.finditer(r"(?<![a-z0-9_])" + re.escape(f.lower()) + r"(?![a-z0-9_])", low))
    breaks = [m.start() for m in _SEGMENT_BREAK.finditer(clean)]
    values = {f: _feature_values(f, features, bins) for f in features if isinstance(f, str)}
    checked = misattributed = unmatched = 0
    items = []
    for m in _NUMBER.finditer(clean):
        pos = m.start()
        before = [f for p, f in mentions if p < pos]
        if not before:
            continue
        seg_start = max((b for b in breaks if b < pos), default=-1)
        attributed = {f for p, f in mentions if seg_start < p < pos} or {before[-1]}
        nums = [float(d) for d in _as_decimal(m.group(0), "v2")]
        if not nums:
            continue
        checked += 1
        if any(_close(n, v) for n in nums for f in attributed for v in values.get(f, [])):
            continue
        owners = sorted(g for g, vals in values.items() if g not in attributed
                        and any(_close(n, v) for n in nums for v in vals))
        if owners:
            misattributed += 1
            items.append({"number": m.group(0), "attributed": sorted(attributed), "owners": owners})
        else:
            unmatched += 1
    return {"checked": checked, "misattributed": misattributed, "unmatched": unmatched, "items": items}


# ---------------------------------------------------------------------------------------------------------
# Parser số-feature dùng chung (llm/lab/generation-guard.v5.json, mục parser): cho N1 của guard v5 và chỉ số
# number_attribution_v2. Chỉ gắn số với feature; việc so giá trị do nơi gọi làm.
# ---------------------------------------------------------------------------------------------------------

NUMBER_ALIASES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "port": (("port", "ports", "cổng"), ("sport", "dsport")),
    "ttl": (("ttl",), ("sttl", "dttl")),
    "packets": (("packet", "packets", "gói", "gói tin"), ("spkts", "dpkts")),
    "bytes": (("byte", "bytes"), ("sbytes", "dbytes", "smeansz", "dmeansz", "res_bdy_len")),
    "size": (("size", "kích thước", "độ dài", "length"), ("smeansz", "dmeansz", "res_bdy_len", "sbytes", "dbytes")),
    "time": (("giây", "second", "seconds", "ms", "mili giây", "millisecond", "milliseconds"),
             ("dur", "sintpkt", "dintpkt", "sjit", "djit", "tcprtt", "synack", "ackdat")),
    "connections": (("kết nối", "connection", "connections"),
                    ("ct_srv_src", "ct_srv_dst", "ct_dst_ltm", "ct_src_ltm", "ct_src_dport_ltm", "ct_dst_sport_ltm",
                     "ct_dst_src_ltm")),
    "load": (("bps", "bit/s", "bits/s", "bits per second"), ("sload", "dload")),
    "window": (("window", "cửa sổ"), ("swin", "dwin")),
}
_ALIAS_WORD = re.compile(r"(?<!\w)(" + "|".join(sorted(
    (re.escape(w) for words, _ in NUMBER_ALIASES.values() for w in words), key=len, reverse=True)) + r")(?!\w)",
    re.IGNORECASE)
_ALIAS_GROUP = {w: frozenset(feats) for words, feats in NUMBER_ALIASES.values() for w in words}
_CLAUSE_BREAK = re.compile(r"[;\n!?]|(?<!\d)\.(?!\d)|\b(?:nhưng|nhung|but|however|tuy nhiên|tuy nhien)\b",
                           re.IGNORECASE)
_SEGMENT_COMMA = re.compile(r"(?<!\d),|,(?!\d)")
_LIST_SEP = re.compile(r"[\s()]*(?:,|/|&|\bvà\b|\band\b)?[\s()]*", re.IGNORECASE)
_AFTER_FEATURE = re.compile(r"\s*\(?\s*")
_UNIT_GAP = re.compile(r"\s*(?:[^\W\d_]+\s+){0,2}")
N1_FEATURES = tuple(f for f in UNSW_FEATURES if f not in GENERIC_FEATURE_WORDS)


@functools.lru_cache(maxsize=64)
def _feature_regex(names: tuple[str, ...]):
    if not names:
        return None
    return re.compile(r"(?<![a-z0-9_])(" + "|".join(sorted((re.escape(n) for n in names), key=len, reverse=True))
                      + r")(?![a-z0-9_])", re.IGNORECASE)


def _clause_bounds(text: str):
    start = 0
    for m in _CLAUSE_BREAK.finditer(text):
        yield start, m.start()
        start = m.end()
    yield start, len(text)


def bind_numbers(text: str, feature_names) -> list[dict]:
    """Gắn từng số trong ``text`` với tập feature theo luật B1-B5 của generation-guard.v5.json.

    ``text`` đã bỏ ref [Cn] (và với guard đã che IP/thời gian có trong input). Trả danh sách
    ``{"start", "end", "raw", "features", "rule"}`` theo thứ tự xuất hiện; ``features`` là tuple tên feature
    (theo cách viết trong ``feature_names``), rỗng nếu số bị bỏ qua (B3_skip, B4_skip) hoặc không gắn (B5).
    """
    canon = {}
    for f in feature_names:
        if isinstance(f, str) and f.lower() not in GENERIC_FEATURE_WORDS:
            canon.setdefault(f.lower(), f)
    feature_re = _feature_regex(tuple(sorted(canon)))
    work = unicodedata.normalize("NFC", text)
    work = _PERCENTILE_ORDINAL.sub(lambda m: " " * len(m.group(0)), work)  # G2, giữ vị trí ký tự
    out: list[dict] = []
    for c0, c1 in _clause_bounds(work):
        clause = work[c0:c1]
        numbers = list(_NUMBER.finditer(clause))
        if not numbers:
            continue
        feats = [(m.start(), m.end(), canon[m.group(1).lower()]) for m in feature_re.finditer(clause)] \
            if feature_re else []
        aliases = [(m.start(), m.end(), m.group(1).lower()) for m in _ALIAS_WORD.finditer(clause)]
        commas = [m.start() for m in _SEGMENT_COMMA.finditer(clause)]
        respectively = bool(_RESPECTIVELY.search(clause.lower()))

        def seg_start(pos: int) -> int:
            return max((c + 1 for c in commas if c < pos), default=0)

        def nearest_feature_in_segment(pos: int):
            lo = seg_start(pos)
            cands = [f for f in feats if f[0] >= lo and f[1] <= pos]
            return cands[-1][2] if cands else None

        def via_alias(word: str, pos: int, rule: str):
            feature = nearest_feature_in_segment(pos)
            if feature is not None and feature.lower() in _ALIAS_GROUP.get(word, ()):
                return (feature,), rule
            return (), rule + "_skip"

        def distinct(items):
            return tuple(dict.fromkeys(f for _, _, f in items))

        # B1: dãy số liền nhau (chỉ cách bởi khoảng trắng, ngoặc, ',', '/', '&', 'và', 'and')
        groups: list[list] = []
        for m in numbers:
            if groups and _LIST_SEP.fullmatch(clause[groups[-1][-1].end():m.start()]):
                groups[-1].append(m)
            else:
                groups.append([m])
        bound: dict[int, tuple[tuple[str, ...], str]] = {}
        for g in groups:
            if len(g) < 2:
                continue
            k = len(g)
            before = distinct(f for f in feats if f[1] <= g[0].start())
            after = distinct(f for f in feats if f[0] >= g[-1].end())
            if len(before) == k:
                pairs = before
            elif respectively and len(after) == k:
                pairs = after
            else:
                pairs = None
            for i, m in enumerate(g):
                bound[m.start()] = (((pairs[i],), "B1_pair") if pairs is not None
                                    else (distinct(feats), "B1_any"))
        for m in numbers:
            if m.start() in bound:
                features, rule = bound[m.start()]
            else:
                start, end = m.start(), m.end()
                gap = _AFTER_FEATURE.match(clause, end)
                next_feat = [f for f in feats if f[0] == gap.end()] if gap else []
                unit = None
                for a in aliases:
                    if a[0] >= end:
                        if _UNIT_GAP.fullmatch(clause[end:a[0]]):
                            unit = a
                        break
                if next_feat:  # B2
                    features, rule = (next_feat[0][2],), "B2"
                elif unit is not None:  # B3
                    features, rule = via_alias(unit[2], start, "B3")
                else:  # B4 / B5
                    binders = sorted([(f[1], "feature", f[2]) for f in feats if f[1] <= start]
                                     + [(a[1], "alias", a[2]) for a in aliases if a[1] <= start])
                    if not binders:
                        features, rule = (), "B5"
                    elif binders[-1][1] == "feature":
                        features, rule = (binders[-1][2],), "B4"
                    else:
                        features, rule = via_alias(binders[-1][2], start, "B4")
            out.append({"start": c0 + m.start(), "end": c0 + m.end(), "raw": m.group(0), "features": features,
                        "rule": rule})
    return out


def number_feature_reason_v5(text: str, event: EventInput) -> str | None:
    """N1 của guard v5: số được parser gắn với tập F phải là giá trị event hoặc mốc train của một feature trong F.

    Chỉ gọi sau khi item đã qua toàn bộ guard v3, nên mọi số đã đọc được (luật số của v3).
    """
    masked = _mask_allowed(_REF_IN_TEXT.sub(" ", text), event)
    for b in bind_numbers(masked, N1_FEATURES):
        if not b["features"]:
            continue
        values = _as_decimal(b["raw"], "v5")
        if not values:
            continue
        if any(_hit(values, _feature_allowed(f, event)) for f in b["features"]):
            continue
        return "number_feature_mismatch"
    return None


def number_attribution_v2(text: str, features: dict, quantiles: dict) -> dict:
    """Chỉ số "số gán sai feature" bản 2 (generation-guard.v5.json, metric_number_attribution_v2).

    Giá trị và luật gán sai như ``number_attribution``; cách gắn số dùng ``bind_numbers`` với tên feature của
    event. Số bị bỏ qua hoặc không gắn không tính là đã kiểm (đếm ở ``skipped``).
    """
    bins = quantiles.get("bins", {}) if isinstance(quantiles, dict) else {}
    clean = _REF_IN_TEXT.sub(lambda m: " " * len(m.group(0)), text)
    names = [f for f in features if isinstance(f, str)]
    values = {f: _feature_values(f, features, bins) for f in names}
    checked = misattributed = unmatched = skipped = 0
    items = []
    for b in bind_numbers(clean, names):
        if not b["features"]:
            skipped += 1
            continue
        nums = [float(d) for d in _as_decimal(b["raw"], "v2")]
        if not nums:
            continue
        checked += 1
        attributed = set(b["features"])
        if any(_close(n, v) for n in nums for f in attributed for v in values.get(f, [])):
            continue
        owners = sorted(g for g, vals in values.items() if g not in attributed
                        and any(_close(n, v) for n in nums for v in vals))
        if owners:
            misattributed += 1
            items.append({"number": b["raw"], "attributed": sorted(attributed), "owners": owners, "rule": b["rule"]})
        else:
            unmatched += 1
    return {"checked": checked, "misattributed": misattributed, "unmatched": unmatched, "skipped": skipped,
            "items": items}


# ---------------------------------------------------------------------------------------------------------
# Pipeline từng event
# ---------------------------------------------------------------------------------------------------------

def _prediction_view(event: dict) -> dict | None:
    prediction = event.get("prediction")
    if not isinstance(prediction, dict):
        return None
    view = {k: prediction.get(k) for k in ("status", "binary_prediction", "score") if k in prediction}
    view["priority"] = event.get("priority", prediction.get("priority"))
    return view


def _retrieval_of(event: dict, variant: str | None) -> dict | None:
    for key in ("variants", "retrievals"):
        if isinstance(event.get(key), dict):
            variants = event[key]
            if variant is None:
                if len(variants) != 1:
                    raise ValueError("Retrieval report có nhiều variant; cần --variant.")
                return next(iter(variants.values()))
            if variant not in variants:
                raise ValueError(f"Không có variant {variant!r} trong retrieval report.")
            return variants[variant]
    if isinstance(event.get("retrieval"), dict):
        return event["retrieval"]
    if "slots" in event:
        return {"slots": event.get("slots"), "abstained": event.get("abstained", False)}
    return None


def run_event(event: dict, cards: dict[str, dict], *, provider: Callable | None = None,
              llm_allowed: bool = False, guard: str = DEFAULT_GUARD, prompt_variant: str = DEFAULT_PROMPT,
              quantiles: dict | None = None) -> dict:
    """Xử lý một event: route, ghép context, prompt, LLM (nếu được phép) hoặc brief tất định."""
    view = _prediction_view(event)
    retrieval = event["_retrieval"] if "_retrieval" in event else _retrieval_of(event, None)
    route_name, reason = route_with_reason(view, retrieval)
    features = filter_features(event.get("features"))
    leaked = sorted(k for k in (event.get("features") or {}) if isinstance(k, str) and k.lower() in FORBIDDEN_INPUT_KEYS)
    record: dict[str, Any] = {"event_id": event.get("event_id"), "route": route_name, "route_reason": reason,
                              "forbidden_fields_removed": leaked, "brief_source": None, "fallback_reason": None,
                              "llm": {"called": False}}
    if route_name == "no_brief":
        record["brief_source"] = "none"
        record["context"] = {"n_cards": 0, "stripped_segments": 0, "missing_cards": []}
        record["brief"] = {"system_summary": system_summary(view, route_name), "priority": (view or {}).get("priority"),
                           "status": "no_brief"}
        return record
    event_input = EventInput(features=features, prediction=view)
    context = assemble_context(retrieval, cards)
    record["context"] = {"n_cards": len(context["blocks"]), "ref_map": context["ref_map"],
                         "stripped_segments": context["stripped_total"], "missing_cards": context["missing_cards"],
                         "order": [b["rank"] for b in context["blocks"]]}
    if route_name == "llm" and not context["blocks"]:
        route_name, reason = "deterministic", "no_context"
        record.update(route=route_name, route_reason=reason)
    profile = event.get("profile") if isinstance(event.get("profile"), dict) else {}
    verified = None
    if route_name == "llm":
        train_ref = (event_train_reference(features, quantiles if quantiles is not None else load_quantiles())
                     if prompt_variant == "v4" else None)
        prompt = build_prompt(event_input, profile, context, view, prompt_variant, train_ref)
        record["prompt"] = {"chars": len(prompt["system"]) + len(prompt["user"]), "_prompt": prompt}
        if provider is None or not llm_allowed:
            record["fallback_reason"] = "offline_no_llm" if provider is None else "budget_max_calls"
        else:
            outcome = generate(prompt, provider)
            llm = {"called": True, "latency_ms": outcome["latency_ms"], "usage": outcome["usage"],
                   "error": outcome["error"], "claims_proposed": 0, "claims_kept": 0, "dropped_by_reason": {}}
            record["llm"] = llm
            if not outcome["ok"]:
                record["fallback_reason"] = outcome["error"]
            else:
                data, error = (parse_output_v4 if prompt_variant == "v4" else parse_output)(outcome["raw"])
                if error:
                    llm["error"] = error
                    record["fallback_reason"] = error
                else:
                    if prompt_variant in SENTENCE_PROMPTS:
                        data = resolve_sentence_quotes(data, context)
                    if prompt_variant == "v4":
                        result = verify_output_v4(data, context, event_input, guard, train_ref)
                        llm["v4"] = result["v4"]
                    else:
                        result = verify_output(data, context, event_input, guard)
                    llm.update(claims_proposed=result["claims_proposed"], claims_kept=result["claims_kept"],
                               dropped_by_reason=result["dropped_by_reason"], dropped=result["drops"])
                    if result["claims_kept"] == 0:
                        record["fallback_reason"] = "all_claims_dropped"
                    else:
                        verified = result
                        record["brief_source"] = "llm"
    if verified is None:
        verified = deterministic_brief(view, profile, context, event_input,
                                       abstained=bool((retrieval or {}).get("abstained")))
        record["brief_source"] = "deterministic"
        record["deterministic_self_check_drops"] = verified["dropped_by_reason"]
    brief = dict(verified["brief"])
    brief.update(system_summary=system_summary(view, route_name), priority=view.get("priority"),
                 score=view.get("score"), ml_state=ml_state(view), status="ready",
                 prompt_version=PROMPT_VARIANTS[prompt_variant])
    record["brief"] = brief
    return record


def run(events: list[dict], kb: dict, *, provider: Callable | None = None, max_calls: int = 0,
        mode: str = "offline", guard: str = DEFAULT_GUARD, prompt_variant: str = DEFAULT_PROMPT) -> dict:
    """Chạy toàn bộ event. Không provider -> không network; có provider -> tối đa `max_calls` lần gọi."""
    cards = {c["card_id"]: c for c in kb.get("cards", []) if isinstance(c, dict) and isinstance(c.get("card_id"), str)}
    records, calls = [], 0
    quantiles = load_quantiles() if prompt_variant == "v4" else None
    for event in events:
        allowed = provider is not None and calls < max_calls
        record = run_event(event, cards, provider=provider, llm_allowed=allowed, guard=guard,
                           prompt_variant=prompt_variant, quantiles=quantiles)
        if record["llm"].get("called"):
            calls += 1
        records.append(record)
    report = {"schema": REPORT_SCHEMA, "prompt_version": PROMPT_VARIANTS[prompt_variant],
              "kb_version": kb.get("kb_version"),
              "mode": mode, "guard": guard, "max_calls": max_calls if provider is not None else 0, "calls_made": calls,
              "kb_injection_audit": audit_kb_injection(kb), "totals": summarize(records), "events": records}
    if prompt_variant == "v4":
        report["train_quantiles_sha256"] = hashlib.sha256(QUANTILES_PATH.read_bytes()).hexdigest()
    return report


def summarize(records: list[dict]) -> dict:
    def count(values):
        out: dict[str, int] = {}
        for v in values:
            out[str(v)] = out.get(str(v), 0) + 1
        return dict(sorted(out.items()))

    drops: dict[str, int] = {}
    det_drops: dict[str, int] = {}
    for r in records:
        for k, v in r["llm"].get("dropped_by_reason", {}).items():
            drops[k] = drops.get(k, 0) + v
        for k, v in (r.get("deterministic_self_check_drops") or {}).items():
            det_drops[k] = det_drops.get(k, 0) + v
    latencies = [r["llm"]["latency_ms"] for r in records if r["llm"].get("called")]
    tokens = [r["llm"].get("usage") or {} for r in records if r["llm"].get("called")]
    return {
        "events": len(records),
        "routes": count(r["route"] for r in records),
        "route_reasons": count(f"{r['route']}:{r['route_reason']}" for r in records),
        "brief_sources": count(r["brief_source"] for r in records),
        "fallback_reasons": count(r["fallback_reason"] for r in records if r["fallback_reason"]),
        "llm_calls": len(latencies),
        "claims_proposed": sum(r["llm"].get("claims_proposed", 0) for r in records),
        "claims_kept": sum(r["llm"].get("claims_kept", 0) for r in records),
        "dropped_by_reason": dict(sorted(drops.items())),
        "deterministic_self_check_drops": dict(sorted(det_drops.items())),
        "stripped_segments": sum(r.get("context", {}).get("stripped_segments", 0) for r in records),
        "missing_cards": sum(len(r.get("context", {}).get("missing_cards", [])) for r in records),
        "events_with_forbidden_fields": sum(1 for r in records if r["forbidden_fields_removed"]),
        "latency_ms": {"p50": round(statistics.median(latencies), 3), "max": round(max(latencies), 3)} if latencies else None,
        "tokens": {"usage_available": sum(1 for t in tokens if t.get("usage_available")),
                   "total_tokens": sum(t.get("total_tokens") or 0 for t in tokens if t.get("usage_available"))},
    }


ROUTE_TEXT = {
    "no_brief": "Unscored/prediction lỗi: alert vẫn hiển thị, không tạo brief",
    "deterministic": "Brief tất định (Low, Not flagged, retriever abstain hoặc không có thẻ)",
    "llm": "Đủ điều kiện gọi LLM (Critical/High/Medium, có context)",
}
FALLBACK_TEXT = {
    "offline_no_llm": "Chạy offline, không gọi LLM",
    "budget_max_calls": "Vượt --max-calls",
    "malformed_json": "Output không phải JSON hợp lệ",
    "schema_invalid": "Output sai schema",
    "all_claims_dropped": "Mọi claim đều bị loại",
}


def summary_markdown(report: dict) -> str:
    t = report["totals"]
    lines = [
        "# RAG lab: kết quả bước sinh brief",
        "",
        f"- Prompt: `{report['prompt_version']}`; KB: `{report['kb_version']}`; chế độ: `{report['mode']}`.",
        f"- Số event: {t['events']}; số lần gọi provider: {report['calls_made']} (giới hạn {report['max_calls']}).",
        f"- Đoạn giống injection bị gỡ khỏi thẻ: {t['stripped_segments']} (cộng dồn theo event); câu bị gỡ trong KB "
        f"(mỗi card một lần): {len(report.get('kb_injection_audit', []))}; card_id thiếu trong KB: {t['missing_cards']}.",
        f"- Event có field nhãn/ID bị loại trước suy luận: {t['events_with_forbidden_fields']}.",
        "",
        "## Định tuyến",
        "",
        "| Route | Số event | Ý nghĩa |",
        "|---|---:|---|",
    ]
    lines += [f"| `{k}` | {v} | {ROUTE_TEXT.get(k, '')} |" for k, v in t["routes"].items()]
    lines += ["", "| Route:lý do | Số event |", "|---|---:|"]
    lines += [f"| `{k}` | {v} |" for k, v in t["route_reasons"].items()]
    lines += ["", "## Nguồn brief và fallback", "", "| Nguồn brief | Số event |", "|---|---:|"]
    lines += [f"| `{k}` | {v} |" for k, v in t["brief_sources"].items()]
    lines += ["", "| Lý do fallback sang tất định | Số event | Ý nghĩa |", "|---|---:|---|"]
    lines += [f"| `{k}` | {v} | {FALLBACK_TEXT.get(k, 'Lỗi provider (mã lỗi adapter)')} |"
              for k, v in t["fallback_reasons"].items()] or ["| (không có) | 0 | |"]
    lines += ["", "## Claim của LLM", "",
              f"- Đề xuất: {t['claims_proposed']}; giữ: {t['claims_kept']}; "
              f"loại: {t['claims_proposed'] - t['claims_kept']} (chưa tính summary/limitations).",
              "", "| Lý do loại | Số item | Ý nghĩa |", "|---|---:|---|"]
    lines += [f"| `{k}` | {v} | {DROP_REASONS.get(k, 'Guard runtime D (factuality/quality)')} |"
              for k, v in t["dropped_by_reason"].items()] or ["| (không có) | 0 | |"]
    lines += ["", f"- Item bị loại khi tự kiểm brief tất định: {sum(t['deterministic_self_check_drops'].values())}."]
    if t["latency_ms"]:
        lines.append(f"- Độ trễ provider (ms): p50 {t['latency_ms']['p50']}, max {t['latency_ms']['max']}.")
    lines.append(f"- Token: {t['tokens']['total_tokens']} trên {t['tokens']['usage_available']} call có usage.")
    lines += ["", "## Giới hạn", "",
              "- Kiểm tra bằng code chỉ là điều kiện cần: quote là chuỗi con không chứng minh thẻ hỗ trợ ngữ nghĩa claim.",
              "- Không dùng LLM judge để tự xác nhận chất lượng; cần rubric và người chấm.",
              "- Priority, score, trạng thái gắn cờ do code điền từ input; LLM không đổi các giá trị này và không "
              "thực thi remediation.",
              "- Brief tất định ở đây chỉ để so sánh trong lab; fallback chính thức của D là PR #117.",
              ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------------------
# 7. CLI
# ---------------------------------------------------------------------------------------------------------

def load_events(path: Path, variant: str | None = None) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data if isinstance(data, list) else data.get("events") or data.get("results") or []
    events = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        event = dict(row)
        event.setdefault("event_id", f"row-{i}")
        if not isinstance(event.get("features"), dict) and isinstance(event.get("event"), dict):
            event["features"] = event["event"].get("features")
        event["_retrieval"] = _retrieval_of(row, variant)
        events.append(event)
    return events


def select_events(events: list[dict], event_ids: list[str]) -> list[dict]:
    """Giữ đúng các event trong ``event_ids`` theo thứ tự đó; từ chối id trùng hoặc không có."""
    if len(event_ids) != len(set(event_ids)):
        raise ValueError("--event-ids có id trùng")
    by_id = {e["event_id"]: e for e in events}
    missing = [e for e in event_ids if e not in by_id]
    if missing:
        raise ValueError(f"{len(missing)} event_id trong --event-ids không có trong retrieval report")
    return [by_id[e] for e in event_ids]


def _write_outputs(report: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with (out / "prompts.jsonl").open("w", encoding="utf-8") as fh:
        for r in report["events"]:
            prompt = r.get("prompt", {}).pop("_prompt", None)
            if prompt:
                fh.write(json.dumps({"event_id": r["event_id"], "system_version": prompt["version"],
                                     "user": prompt["user"]}, ensure_ascii=False) + "\n")
    with (out / "briefs.jsonl").open("w", encoding="utf-8") as fh:
        for r in report["events"]:
            fh.write(json.dumps({"event_id": r["event_id"], "route": r["route"], "brief_source": r["brief_source"],
                                 "brief": r.pop("brief")}, ensure_ascii=False) + "\n")
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "summary.md").write_text(summary_markdown(report), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAG lab generation: route, context, verify, brief tất định. "
                                                 "Mặc định offline, không network.")
    parser.add_argument("--retrieval-report", type=Path, required=True)
    parser.add_argument("--kb", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--variant", help="Tên variant retriever nếu report chứa nhiều variant")
    parser.add_argument("--live", action="store_true", help="Gọi Gemini thật (cần ngân sách được duyệt)")
    parser.add_argument("--fake-llm", action="store_true", help="Chạy nhánh LLM với FakeProvider, không network")
    parser.add_argument("--max-calls", type=int, help="Số event tối đa được gọi provider; bắt buộc với --live")
    parser.add_argument("--guard", choices=GUARD_VERSIONS, default=DEFAULT_GUARD,
                        help="Phiên bản guard kiểm claim (v2: llm/lab/generation-guard.v2.json)")
    parser.add_argument("--prompt", choices=tuple(PROMPT_VARIANTS), default=DEFAULT_PROMPT,
                        help="Biến thể prompt (v2/v3: llm/lab/generation-loop.v1.json; v4: generation-loop.v2.json)")
    parser.add_argument("--event-ids", type=Path,
                        help="File mỗi dòng một event_id: chỉ chạy các event này, theo thứ tự trong file")
    args = parser.parse_args(argv)
    if args.live and args.fake_llm:
        parser.error("--live và --fake-llm loại trừ nhau.")
    if (args.live or args.fake_llm) and args.max_calls is None:
        parser.error("--live/--fake-llm cần --max-calls N.")
    if args.max_calls is not None and not (args.live or args.fake_llm):
        parser.error("--max-calls chỉ dùng cùng --live hoặc --fake-llm.")
    if args.max_calls is not None and args.max_calls < 1:
        parser.error("--max-calls phải >= 1.")
    try:
        events = load_events(args.retrieval_report, args.variant)
    except ValueError as exc:
        parser.error(str(exc))
    if args.event_ids is not None:
        try:
            events = select_events(events, args.event_ids.read_text(encoding="utf-8").split())
        except ValueError as exc:
            parser.error(str(exc))
    kb = json.loads(args.kb.read_text(encoding="utf-8"))
    provider, mode = None, "offline"
    if args.live:
        try:
            extra = {"schema": output_schema(args.prompt)} if args.prompt == "v4" else {}
            provider = gemini_provider(live=True, max_calls=args.max_calls,
                                       instruction=load_system_prompt(prompt_path(args.prompt)), **extra)
        except ValueError:
            # Settings chỉ báo thiếu key/cấu hình sai; không in giá trị.
            parser.error("Không nạp được cấu hình Gemini từ biến môi trường (GEMINI_API_KEY/GEMINI_KEY).")
        mode = "live"
    elif args.fake_llm:
        provider, mode = FakeProvider(), "fake-llm"
    report = run(events, kb, provider=provider, max_calls=args.max_calls or 0, mode=mode, guard=args.guard,
                 prompt_variant=args.prompt)
    _write_outputs(report, args.output_dir)
    print(json.dumps({"events": report["totals"]["events"], "routes": report["totals"]["routes"],
                      "calls_made": report["calls_made"], "output_dir": str(args.output_dir)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
