"""Guard cho claim EN/VI tường minh; không thay kiểm tra semantic hoặc human review."""
from decimal import Decimal, InvalidOperation
import ipaddress
import re
import unicodedata

from llm.gemini import GenerationError


def normalized(text):
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).casefold().replace("đ", "d")


def _negated(prefix):
    # Phủ định phải gắn ngay với claim; không dùng một từ "không" ở đầu đoạn
    # để miễn kiểm tra phát biểu khẳng định ở câu/mệnh đề sau.
    return re.search(
        r"\b(?:(?:khong|chua)(?:\s+(?:the|duoc|tung|he|phai|da|cho phep|du can cu de|du bang chung de))*|"
        r"(?:not|never|cannot)(?:\s+(?:yet|been|be|fully|a))*|no)\s*$", prefix
    ) is not None


def _clauses(prose):
    return re.split(r"[;\n!?]|(?<!\d)\.(?!\d)|\b(?:nhung|but|however|tuy nhien)\b", prose)


def _incident_claims(prose):
    patterns = (
        r"\b(?:da\s+)?xac nhan(?:\s+(?:he thong|da|bi|la|co|mot|cuoc|thanh cong))*\s+(?:xam nhap|intrusion|compromise|exfiltration)\b",
        r"\bconfirmed\s+(?:successful\s+)?(?:intrusion|compromise|exfiltration)\b",
        r"\b(?:intrusion|compromise|exfiltration)\s+(?:(?:is|has|been|was|successfully)\s+)*confirmed\b",
    )
    for clause in _clauses(prose):
        for pattern in patterns:
            for claim in re.finditer(pattern, clause):
                if not _negated(clause[:claim.start()]):
                    raise GenerationError("ERR_LLM_CONFIRMED_INCIDENT")


# Mỗi alias gắn với đúng field, tránh chỉ so số với tập mọi giá trị evidence.
_NUMERIC_FIELDS = {
    "spkts": r"spkts|so goi(?: tin)? nguon|source packets?",
    "dpkts": r"dpkts|so goi(?: tin)? dich|destination packets?",
    "sbytes": r"sbytes|so byte nguon|source bytes?",
    "dbytes": r"dbytes|so byte dich|destination bytes?",
    "dur": r"dur",
}


def _numeric_claims(features, prose):
    for field, aliases in _NUMERIC_FIELDS.items():
        pattern = (rf"\b(?:{aliases})\s*(?:(?:la|is|are|equals?)\s*|[:=]\s*)"
                   r"([+-]?\d+(?:[.,]\d+)*(?:e[+-]?\d+)?)")
        for claim in re.finditer(pattern, prose):
            value = features.get(field)
            try:
                actual = Decimal(claim[1])
                expected = Decimal(str(value)) if type(value) in (int, float) else None
            except InvalidOperation:
                actual, expected = None, None
            if actual is None or expected is None or not actual.is_finite() or actual != expected:
                raise GenerationError("ERR_LLM_NUMERIC_ASSERTION")


def _corpus_claims(prose):
    for clause in _clauses(prose):
        for claim in re.finditer(
            r"\b(?:corpus|kho nguon|kho tai lieu)\b.{0,60}?\blegacy development\b|"
            r"\blegacy development\s+corpus\b", clause
        ):
            prefix = clause[:claim.start()]
            body = claim[0]
            negated_use = re.search(r"\b(?:khong|chua)\s+(?:su dung|dung)\s*$", prefix)
            negated_description = re.search(r"\b(?:khong phai|chua phai|is not|not a)\s+(?:la\s+)?legacy development\b", body)
            if not (_negated(prefix) or negated_use or negated_description):
                raise GenerationError("ERR_LLM_SOURCE_CHARACTERIZATION")


def _ip_claims(text):
    # Profile UNSW hiện tại không có trường IP được duyệt. Không lấy địa chỉ
    # từ note/raw text làm whitelist. Bổ sung IP hợp lệ cần protocol mới/review.
    if re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text):
        raise GenerationError("ERR_LLM_INVENTED_IP")
    for match in re.finditer(r"(?<![\w:])[0-9a-f:]*:[0-9a-f:.]+(?:%[a-z0-9_.-]+)?", text.casefold()):
        candidate = match[0].rstrip(".")
        if candidate.count(":") < 2:
            continue
        try:
            ipaddress.IPv6Address(candidate)
        except ipaddress.AddressValueError:
            continue
        raise GenerationError("ERR_LLM_INVENTED_IP")


def validate_explicit_facts(job, brief, passages):
    prose = normalized(brief.summary + "\n" + brief.uncertainty)
    features = job.allowed_evidence.get("features", {})
    proto = features.get("proto")
    patterns = (
        r"\b(?:giao thuc|protocol|proto)\s*(?:(?:la|is)\s*|[:=]\s*)?(tcp|udp|icmp|esp)\b",
        r"\b(?:ket noi|giao tiep|luong|connection|flow)\s+(tcp|udp|icmp|esp)\b",
        r"\b(tcp|udp|icmp|esp)\s+(?:connection|flow)\b",
    )
    for pattern in patterns:
        if any(not isinstance(proto, str) or claim != proto.casefold()
               for claim in re.findall(pattern, prose)):
            raise GenerationError("ERR_LLM_PROTOCOL_ASSERTION")
    _incident_claims(prose)
    _numeric_claims(features, prose)
    if any(getattr(p, "metadata", None) is not None for p in passages):
        _corpus_claims(prose)
    _ip_claims("\n".join([brief.summary, *brief.checklist, brief.uncertainty]))
