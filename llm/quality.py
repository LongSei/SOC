"""Ràng buộc development bổ sung; không thay semantic/human review."""
import json
import re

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


def validate_quality(job, brief, passages):
    candidates = set(checklist_candidates(passages))
    if any(item not in candidates for item in brief.checklist):
        raise GenerationError("ERR_LLM_UNSUPPORTED_STEP")
    if len(set(brief.checklist)) != len(brief.checklist):
        raise GenerationError("ERR_LLM_DUPLICATE_STEP")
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
