"""Ràng buộc development bổ sung; không thay semantic/human review."""
import json
import re
import unicodedata

from llm.gemini import GenerationError


def checklist_candidates(passages):
    """Chỉ lấy các bước khai báo trong mục chuyên biệt của passage được retrieve."""
    candidates = []
    for passage in passages:
        if getattr(passage, "metadata", None) is not None:
            for step in passage.guidance:
                if step.get("reviewed") is True and step.get("reviewed_by") and step["source_quote"] in passage.text:
                    candidates.append(f"{step['conditions']} {step['instruction']} [{passage.source_id}]")
            continue
        _, marker, steps = passage.text.partition("### Bước xác minh development")
        if not marker:
            continue
        for line in steps.splitlines():
            if line.startswith("### "):
                break
            if line.startswith("- ") and line[2:].strip():
                candidates.append(f"{line[2:].strip()} [{passage.source_id}]")
    return candidates



def validate_priority_prose(brief):
    """Chặn cách gán mức ưu tiên tường minh trong lời model; core trình bày giá trị C.

    Rule EN/VI hữu hạn, không phải semantic entailment. Không sửa/xóa lời model
    để biến output sai thành success. Checklist đã được kiểm exact-match riêng.
    """
    text = unicodedata.normalize("NFKD", brief.summary + "\n" + brief.uncertainty)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold().replace("đ", "d")
    text = re.sub(r"[^a-z0-9_]+", " ", text)
    if re.search(
        r"\b(?:(?:muc )?uu tien|priority)"
        r"(?: (?:xu ly|hien tai|la|is|level|o muc)){0,2} "
        r"(?:rat cao|khan cap|cao|trung binh|thap|critical|high|medium|low|unscored|chua cham diem)\b",
        text,
    ):
        raise GenerationError("ERR_LLM_PRIORITY_ASSERTION")


def validate_quality(job, brief, passages):
    candidates = set(checklist_candidates(passages))
    if any(item not in candidates for item in brief.checklist):
        raise GenerationError("ERR_LLM_UNSUPPORTED_STEP")
    if len(set(brief.checklist)) != len(brief.checklist):
        raise GenerationError("ERR_LLM_DUPLICATE_STEP")
    validate_priority_prose(brief)
    # Chi bat claim tuong minh; khong cham semantic toan van/checklist nguon.
    prose = unicodedata.normalize("NFKD", brief.summary + "\n" + brief.uncertainty)
    prose = "".join(c for c in prose if not unicodedata.combining(c)).casefold()
    proto = job.allowed_evidence.get("features", {}).get("proto")
    claims = re.findall(r"\b(?:giao thuc|protocol|proto)\s*(?:(?:la|is)\s*|[:=]\s*)?(tcp|udp|icmp|esp)\b", prose)
    if any(not isinstance(proto, str) or claim != proto.casefold() for claim in claims):
        raise GenerationError("ERR_LLM_PROTOCOL_ASSERTION")
    if any(getattr(p, "metadata", None) is not None for p in passages) and re.search(
        r"\blegacy development\b", prose
    ):
        raise GenerationError("ERR_LLM_SOURCE_CHARACTERIZATION")
    text = "\n".join([brief.summary, *brief.checklist, brief.uncertainty])
    # Khi protocol chưa có units, không cho model tự gán đơn vị thời lượng.
    if "dur" in job.allowed_evidence.get("features", {}) and re.search(
        r"\b(?:giây|seconds?|milliseconds?|mili\s*giây)\b", text, re.IGNORECASE
    ):
        raise GenerationError("ERR_LLM_UNCONFIRMED_UNIT")
    # Chặn IPv4 xuất hiện trong output nhưng không có ở evidence. Đây không
    # phải validator toàn diện cho IPv6/hostname/time/numeric factuality.
    ipv4 = r"\b(?:\d{1,3}\.){3}\d{1,3}\b"
    known = set(re.findall(ipv4, json.dumps(job.allowed_evidence)))
    if not set(re.findall(ipv4, text)) <= known:
        raise GenerationError("ERR_LLM_INVENTED_IP")
