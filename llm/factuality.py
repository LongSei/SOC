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
    # Chỉ xét phủ định gắn với claim, không miễn toàn đoạn.
    patterns = (
        r"(?:khong|chua)(?:\s+(?:the|duoc|tung|he|phai|da|cho phep|su dung|dung|co bang chung|du can cu de|du bang chung de))*",
        r"(?:khong|chua)\s+(?:co|du)\s+(?:bang chung|can cu)(?:\s+de)?(?:\s+(?:xac nhan|khang dinh|ket luan))?",
        r"(?:khong|chua)(?:\s+the)?\s+(?:xac nhan|khang dinh|ket luan|cho rang|coi)(?:\s+(?:rang|la))?",
        r"(?:khong|chua)(?:\s+the)?\s+(?:dien giai|quy doi|chuyen|coi|hieu)\b.{0,30}\b(?:thanh|la|nhu)",
        r"(?:not|never|cannot)(?:\s+(?:yet|been|be|fully|a|calibrated|use|using))*|no",
        r"(?:no|insufficient)\s+evidence(?:\s+to)?(?:\s+(?:confirm|conclude|assert))?",
    )
    return any(re.search(r"\b(?:" + pattern + r")\s*$", prefix) for pattern in patterns)


def _cautious(prefix):
    # Bỏ chủ ngữ ngắn ngay trước claim, không bỏ mệnh đề phủ định bất kỳ.
    prefix = re.sub(r"\b(?:luong(?: nay)?|he thong|su kien|this flow|the system|the event)\s*$", "", prefix)
    return _negated(prefix) or re.search(
        r"\b(?:co the|possibly|may be|might be|chua ro(?: lieu)?|can (?:kiem tra|xac minh)(?: lieu)?)\s*$", prefix
    ) is not None


def _clauses(prose):
    return re.split(r"[;\n!?]|(?<!\d)\.(?!\d)|\b(?:nhung|but|however|tuy nhien)\b", prose)


def _incident_claims(prose):
    patterns = (
        r"\b(?:da\s+)?xac nhan(?:\s+(?:he thong|da|bi|la|co|mot|cuoc|thanh cong))*\s+(?:xam nhap|intrusion|compromise|exfiltration)\b",
        r"\b(?:he thong\s+)?(?:da\s+)?bi xam nhap(?:\s+thanh cong)?\b",
        r"\bconfirmed\s+(?:successful\s+)?(?:intrusion|compromise|exfiltration)\b",
        r"\b(?:intrusion|compromise|exfiltration)\s+(?:(?:is|has|been|was|successfully)\s+)*confirmed\b",
    )
    for clause in _clauses(prose):
        for pattern in patterns:
            for claim in re.finditer(pattern, clause):
                if not _cautious(clause[:claim.start()]):
                    raise GenerationError("ERR_LLM_CONFIRMED_INCIDENT")


# Mỗi alias gắn với đúng field, tránh chỉ so số với tập mọi giá trị evidence.
_NUMERIC_FIELDS = {
    "spkts": r"spkts|so goi(?: tin)? nguon|source packets?",
    "dpkts": r"dpkts|so goi(?: tin)? dich|destination packets?",
    "sbytes": r"sbytes|so byte nguon|source bytes?",
    "dbytes": r"dbytes|so byte dich|destination bytes?",
    "dur": r"dur",
}


_NUMBER = r"([+-]?\d+(?:[.,]\d+)*(?:e[+-]?\d+)?)"


def _check_number(features, field, raw):
    value = features.get(field)
    try:
        actual = Decimal(raw)
        expected = Decimal(str(value)) if type(value) in (int, float) else None
    except InvalidOperation:
        actual, expected = None, None
    if actual is None or expected is None or not actual.is_finite() or actual != expected:
        raise GenerationError("ERR_LLM_NUMERIC_ASSERTION")


def _numeric_claims(features, prose):
    fields = dict(_NUMERIC_FIELDS)
    for key, value in features.items():
        if isinstance(key, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,60}", key) and type(value) in (int, float):
            fields.setdefault(key, re.escape(key))
    for field, aliases in fields.items():
        pattern = rf"\b(?:{aliases})\s*(?:(?:la|is|are|equals?)\s*|[:=]\s*)" + _NUMBER
        for claim in re.finditer(pattern, prose):
            _check_number(features, field, claim[1])
    for side, stem in (("nguon|source", "s"), ("dich|destination", "d")):
        for unit, suffix in (("goi(?: tin)?|packets?", "pkts"), ("bytes?", "bytes")):
            patterns = (
                rf"\b(?:phia )?(?:{side})\s+(?:gui|co|ghi nhan|truyen|sent|sends|has)\s+" + _NUMBER + rf"\s+(?:{unit})\b",
                _NUMBER + rf"\s+(?:{unit})\s+(?:tu |from )?(?:phia )?(?:{side})\b",
            )
            for pattern in patterns:
                for claim in re.finditer(pattern, prose):
                    _check_number(features, stem + suffix, claim[1])


def _interpretation_claims(prose):
    for clause in _clauses(prose):
        for claim in re.finditer(r"\b(?:xac suat|probability|posterior|financial loss|thiet hai)\b", clause):
            if not _cautious(clause[:claim.start()]) and (
                re.search(r"\b(?:score|diem|tan cong|attack)\b|%", clause)
            ):
                raise GenerationError("ERR_LLM_SCORE_INTERPRETATION")
        for claim in re.finditer(
            r"\b(?:(?:hoan toan|chac chan|dam bao) an toan|(?:completely|definitely|guaranteed) safe|"
            r"khong can (?:dieu tra|xac minh|xem xet)|no investigation (?:is )?needed|confirmed benign)\b", clause
        ):
            if not _cautious(clause[:claim.start()]):
                raise GenerationError("ERR_LLM_SAFETY_ASSERTION")


def _time_claims(prose):
    # Profile này chưa có thời gian gốc. Ngày/giờ ở free prose không được
    # cấp quyền bởi replay time hoặc ví dụ trong source; metadata nguồn có UI riêng.
    prose = re.sub(r"\[[^\[\]\n]+\]", "", prose)
    if re.search(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b", prose):
        raise GenerationError("ERR_LLM_ORIGINAL_TIME_ASSERTION")


def _categorical_claims(features, prose, patterns, field, error_code):
    for clause in _clauses(prose):
        for pattern in patterns:
            for claim in re.finditer(pattern, clause):
                if _cautious(clause[:claim.start()]):
                    continue
                value = features.get(field)
                if not isinstance(value, str) or claim[1] != value.casefold():
                    raise GenerationError(error_code)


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


def _prediction_state_claims(job, prose):
    """Explicit raw-model claims only; finite EN/VI forms, not semantic entailment.

    Mirrors summary_context for C projections (status/score may be absent).
    A negation of intrusion does not negate a presupposed flagging result.
    """
    prediction = job.prediction
    binary = prediction.get("binary_prediction")
    state = ("unavailable" if prediction.get("status") == "error"
             or job.priority == "Unscored" or binary is None
             else "flagged" if binary == 1 else "not_flagged")
    subject = r"(?:mo hinh|model|classifier|ml)"
    patterns = (
        ("unavailable", (
            r"\b(?:chua|khong) co ket qua (?:phan loai|du doan)(?: day du)?\b",
            r"\b(?:ml prediction|prediction|classification result) (?:is )?(?:unavailable|missing)\b",
            r"\bno (?:ml )?(?:prediction|classification result) (?:is )?available\b",
        )),
        ("not_flagged", (
            rf"\b{subject} (?:chua|khong)(?: he)? gan co\b",
            rf"\b{subject} (?:has not|had not|did not|does not) (?:flag|flagged)\b",
            r"\b(?:this |the )?flow (?:is not|was not|has not been) flagged\b",
        )),
        ("flagged", (
            rf"\b{subject} (?:da )?gan co\b",
            rf"\b{subject} (?:has |had )?(?:flagged|flags)\b",
            r"\b(?:luong(?: nay)?|su kien(?: nay)?) (?:da )?(?:duoc|bi) gan co\b",
            r"\b(?:this |the )?flow (?:is |was |has been )flagged\b",
            r"\bket qua (?:cua mo hinh )?gan co\b",
            r"\b(?:model )?flagging result\b",
        )),
        ("available", (
            r"\bda co ket qua (?:phan loai|du doan)\b",
            rf"\b{subject} da phan loai\b",
            rf"\b{subject} (?:has )?classified (?:this |the )?flow\b",
            r"\b(?:ml prediction|prediction|classification result) (?:is )?available\b",
        )),
    )
    for clause in _clauses(prose):
        occupied = []
        for claimed, forms in patterns:
            for form in forms:
                for match in re.finditer(form, clause):
                    if any(match.start() < end and match.end() > start
                           for start, end in occupied):
                        continue
                    occupied.append(match.span())
                    prefix = clause[:match.start()]
                    hypothetical = re.search(
                        r"\b(?:neu|gia su|trong truong hop|if|suppose|assuming)"
                        r"(?:\s+(?:co|rang|that|the))*\s*$|"
                        r"\b(?:can (?:kiem tra|xac minh)|verify|check)(?:\s+(?:lieu|whether|if))\s*$",
                        prefix,
                    )
                    absent_reference = claimed in ("flagged", "available") and re.search(
                        r"\b(?:khong co|chua co|no)\s*$", prefix)
                    if hypothetical or absent_reference or _cautious(prefix):
                        continue
                    agrees = (state != "unavailable" if claimed == "available"
                              else state == claimed)
                    if not agrees:
                        raise GenerationError("ERR_LLM_PREDICTION_STATE_ASSERTION")


def validate_explicit_facts(job, brief, passages):
    prose = normalized(brief.summary + "\n" + brief.uncertainty)
    features = job.allowed_evidence.get("features", {})
    _prediction_state_claims(job, prose)
    patterns = (
        r"\b(?:giao thuc|protocol|proto)\s*(?:(?:la|is)\s*|[:=]\s*)?(tcp|udp|icmp|esp)\b",
        r"\b(?:ket noi|giao tiep|luong|connection|flow)\s+(tcp|udp|icmp|esp)\b",
        r"\b(tcp|udp|icmp|esp)\s+(?:connection|flow)\b",
    )
    _categorical_claims(features, prose, patterns, "proto", "ERR_LLM_PROTOCOL_ASSERTION")
    _categorical_claims(features, prose, (
        r"\b(?:dich vu|service)\s*(?:(?:la|is)\s*|[:=]\s*)?(https?|ssh|dns|ftp-data|ftp|smtp|ssl|dhcp|snmp|smb|rdp|telnet|pop3|imap|irc)\b",
    ), "service", "ERR_LLM_SERVICE_ASSERTION")
    _ip_claims("\n".join([brief.summary, *brief.checklist, brief.uncertainty]))
    _time_claims(prose)
    _interpretation_claims(prose)
    _incident_claims(prose)
    _numeric_claims(features, prose)
    if any(getattr(p, "metadata", None) is not None for p in passages):
        _corpus_claims(prose)
