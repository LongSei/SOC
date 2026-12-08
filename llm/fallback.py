"""Brief dự phòng xác định (Discussion #104), độc lập và chạy offline.

Module này CHƯA được worker/backend gọi. Nó nhận một BriefJob hợp lệ cùng các passage
đã retrieve, rồi hoặc dựng nội dung Brief dự phòng, hoặc từ chối kèm lý do.

Nguyên tắc thiết kế (xem báo cáo Technical Design đi kèm):

* Không LLM, không mạng, không ngẫu nhiên, không đồng hồ: cùng đầu vào cho cùng đầu ra.
* Không có tham số nào nhận raw output của LLM. Việc "không dùng lại output bị reject"
  được bảo đảm bằng chữ ký hàm, không chỉ bằng quy ước.
* Summary chỉ gồm câu phân loại do code hiện hành tạo (``summary_context``) và các quan sát
  lấy từ vài feature được kiểm kiểu/giá trị. Không đọc score, nhãn hay ID định tuyến.
* Checklist là chuỗi nguyên văn của ``checklist_candidates`` (điều kiện + hướng dẫn + citation),
  chỉ từ guidance đã review, qua bảng chính sách theo trạng thái ML, khử trùng hành động,
  sắp xếp ổn định, tối đa ``MAX_STEPS`` bước.
* Nội dung dựng xong vẫn phải qua đúng các validator của worker (citation + ``validate_quality``).
  Không validator nào bị nới. Không qua được thì từ chối, không phát hành nội dung chưa kiểm.
* Fallback chỉ dành cho một allowlist mã lỗi tường minh; mã lạ bị từ chối (default-deny).
* Guidance của passage hỏng cấu trúc (ví dụ bước tự nhận đã review nhưng thiếu ``source_quote``) làm
  quyết định bị từ chối với ``FALLBACK_MALFORMED_GUIDANCE``; không ném KeyError/TypeError ra ngoài và
  không phát hành bước nào của passage đó.

Giới hạn: đây là mẫu cố định, không phải phân tích. Guard của validator là rule hữu hạn,
không chứng minh ngữ nghĩa đúng. Fallback không được tính là LLM generation thành công
và không thay rubric/human review.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Iterable

from pydantic import ValidationError

from llm.gemini import GenerationError
from llm.input_validation import validate_job
from llm.prompt import GeneratedBrief
from llm.quality import checklist_candidates, validate_quality

FALLBACK_VERSION = "template-fallback-v1"
MAX_STEPS = 3

# Trạng thái ML, cùng nghĩa với llm.worker.summary_context và llm.factuality.
STATE_FLAGGED = "flagged"
STATE_NOT_FLAGGED = "not_flagged"
STATE_UNAVAILABLE = "unavailable"

# Lý do từ chối (ổn định, dùng cho metrics/telemetry sau này).
REFUSAL_ERROR_NOT_ELIGIBLE = "FALLBACK_ERROR_NOT_ELIGIBLE"
REFUSAL_INPUT_INVALID = "FALLBACK_INPUT_INVALID"
REFUSAL_NO_EVIDENCE = "FALLBACK_NO_EVIDENCE"
REFUSAL_MALFORMED_GUIDANCE = "FALLBACK_MALFORMED_GUIDANCE"
REFUSAL_NO_EVENT_OBSERVATION = "FALLBACK_NO_EVENT_OBSERVATION"
REFUSAL_NO_APPLICABLE_GUIDANCE = "FALLBACK_NO_APPLICABLE_GUIDANCE"
REFUSAL_SELF_CHECK_FAILED = "FALLBACK_SELF_CHECK_FAILED"

# --- Allowlist mã lỗi được phép fallback -------------------------------------------------
# Chỉ các lỗi mà nguyên nhân nằm ở tầng sinh/kiểm tra output LLM, còn input và evidence
# vẫn tốt. Mọi mã khác (kể cả mã chưa tồn tại) bị từ chối.
_ELIGIBLE_ERROR_CODES = frozenset({
    # Nhà cung cấp không dùng được tạm thời hoặc hết ngân sách/thời gian.
    "ERR_LLM_TIMEOUT", "ERR_LLM_NETWORK", "ERR_LLM_DEADLINE_EXCEEDED", "ERR_LLM_BUDGET_EXCEEDED",
    # Phản hồi của nhà cung cấp không dùng được. ERR_LLM_INCOMPLETE cố ý KHÔNG có ở đây (xem dưới).
    "ERR_LLM_EMPTY", "ERR_LLM_RESPONSE", "ERR_LLM_RESPONSE_SIZE",
    # Output bị schema/citation/validator của D từ chối.
    "ERR_LLM_OUTPUT_SCHEMA", "ERR_LLM_CITATION", "ERR_LLM_UNSUPPORTED_STEP", "ERR_LLM_DUPLICATE_STEP",
    "ERR_LLM_PRIORITY_ASSERTION", "ERR_LLM_PROTOCOL_ASSERTION", "ERR_LLM_SERVICE_ASSERTION",
    "ERR_LLM_NUMERIC_ASSERTION", "ERR_LLM_PREDICTION_STATE_ASSERTION", "ERR_LLM_SCORE_INTERPRETATION",
    "ERR_LLM_SAFETY_ASSERTION", "ERR_LLM_CONFIRMED_INCIDENT", "ERR_LLM_ORIGINAL_TIME_ASSERTION",
    "ERR_LLM_INVENTED_IP", "ERR_LLM_UNCONFIRMED_UNIT", "ERR_LLM_SOURCE_CHARACTERIZATION",
})
# QUYẾT ĐỊNH CÒN MỞ (deadline): allowlist hiện có cả ERR_LLM_TIMEOUT (một lần gọi nhà cung cấp quá
# hạn) lẫn ERR_LLM_DEADLINE_EXCEEDED (deadline hợp tác của cả job đã hết, do worker hoặc adapter phát).
# Hai tình huống khác nhau: sau timeout của nhà cung cấp, job vẫn còn thời gian để dựng brief cục bộ;
# khi deadline toàn job đã hết, có nên phát hành thêm nội dung hay không là quyết định của nhóm
# (C quản lý queue/deadline). Khi tích hợp phải phân biệt hai trường hợp; chưa đổi allowlist ở đây.

# HTTP: chỉ tập mà gemini.py coi là tạm thời (có thể retry). 400/401/403 là lỗi cấu hình/yêu cầu.
_ELIGIBLE_HTTP_STATUS = frozenset({"429", "500", "502", "503", "504"})

# Cố ý KHÔNG nằm trong allowlist (ghi lại để reviewer thấy đây là quyết định, không phải sót):
#   ERR_LLM_INCOMPLETE     gemini.py ánh xạ MỌI finishReason khác STOP (MAX_TOKENS, SAFETY, RECITATION,
#                          OTHER, giá trị lạ) về cùng mã này; chỉ provider_status phân biệt chúng. Fallback
#                          chỉ nhận mã lỗi nên không phân biệt được "cắt vì hết token" (lỗi cấu hình của D)
#                          với "nhà cung cấp chặn vì an toàn" (có thể liên quan nội dung input). Tạm loại
#                          cho tới khi tích hợp truyền được provider_status hoặc tách mã.
#   ERR_LLM_CONFIG, ERR_LLM_INPUT_SCHEMA, ERR_LLM_INPUT_SIZE  lỗi cấu hình/đầu vào, phải lộ ra.
#   ERR_RETRIEVAL_*                                           thiếu bằng chứng thì không dựng brief.
#   ERR_LLM_TIMEOUT_INJECTED                                  lỗi cố ý của demo, không được che.
#   ERR_WORKER_*, ERR_QUEUE_FULL, ERR_BRIEF_*, ERR_ML_*       lỗi ngoài tầng sinh nội dung của D.
#   ERR_EVALUATION_BUDGET, ERR_PILOT_INTERRUPTED              harness đánh giá phải thấy lỗi thật.


def is_fallback_eligible(error_code: Any) -> bool:
    """True chỉ khi ``error_code`` nằm trong allowlist tường minh."""
    if not isinstance(error_code, str):
        return False
    if error_code in _ELIGIBLE_ERROR_CODES:
        return True
    match = re.fullmatch(r"ERR_LLM_HTTP_(\d{3})", error_code)
    return match is not None and match[1] in _ELIGIBLE_HTTP_STATUS


# --- Chính sách áp dụng guidance theo trạng thái ML -------------------------------------
@dataclass(frozen=True)
class StepPolicy:
    rank: int                 # thứ tự ưu tiên cố định, nhỏ hơn đứng trước
    states: frozenset[str]    # trạng thái ML mà điều kiện của bước có thể thỏa mãn
    rationale: str


# ĐỀ XUẤT, chưa được người review guidance xác nhận. ``conditions`` trong corpus là văn bản
# tự do nên không máy đọc được; bảng này là chỗ duy nhất mã hóa "bước nào áp dụng khi nào".
# Step ID không có trong bảng (guidance mới) bị loại cho tới khi có policy (default-deny).
STEP_POLICY: dict[str, StepPolicy] = {
    "retain-uncertainty": StepPolicy(
        0, frozenset({STATE_FLAGGED}),
        "Điều kiện gốc: 'mới có dấu hiệu bất thường hoặc ML gắn cờ'. Chỉ thỏa khi đã gắn cờ."),
    "deconflict-authorized-activity": StepPolicy(
        1, frozenset({STATE_FLAGGED}),
        "Đối chiếu hoạt động quản trị trước khi coi hoạt động đáng ngờ là sự cố; cần có phát hiện."),
    "validate-incident-criteria": StepPolicy(
        2, frozenset({STATE_FLAGGED}),
        "Đối chiếu 'phát hiện' với tiêu chí sự cố; cần có phát hiện từ ML."),
    "preserve-investigation-evidence": StepPolicy(
        3, frozenset({STATE_FLAGGED, STATE_UNAVAILABLE}),
        "Bước quy trình cho mọi alert đang được điều tra, kể cả khi ML không có kết quả."),
    "document-findings-timeline": StepPolicy(
        4, frozenset({STATE_FLAGGED, STATE_UNAVAILABLE}),
        "Bước quy trình; điều kiện gốc đã tự nêu cách xử lý khi thiếu mốc thời gian nguồn."),
    "authorized-record-access": StepPolicy(
        5, frozenset({STATE_FLAGGED, STATE_UNAVAILABLE}),
        "Bước quy trình về lưu hồ sơ; điều kiện gốc không phụ thuộc kết quả ML."),
}
# Không bước nào áp dụng cho STATE_NOT_FLAGGED: Not flagged không tạo checklist điều tra.


# --- Dữ liệu trả về ----------------------------------------------------------------------
@dataclass(frozen=True)
class FallbackBrief:
    """Nội dung Brief dự phòng. Chưa phải BriefResultInput (contract chưa đổi)."""
    summary: str
    checklist: tuple[str, ...]
    uncertainty: str
    source_references: tuple[str, ...]
    generator_version: str
    original_error_code: str
    state: str
    step_ids: tuple[str, ...]
    observed_fields: tuple[str, ...]
    omitted_fields: tuple[str, ...]

    def content_fields(self) -> dict[str, Any]:
        """Bốn trường nội dung dạng BriefResultInput; C/worker gắn ID, version, status sau."""
        return {"summary": self.summary, "checklist": list(self.checklist),
                "uncertainty": self.uncertainty, "source_references": list(self.source_references)}


@dataclass(frozen=True)
class FallbackDecision:
    brief: FallbackBrief | None
    refusal: str | None = None
    # Mã lỗi validator khi tự kiểm thất bại, hoặc vị trí/tên trường khi guidance hỏng cấu trúc.
    # Không chứa giá trị feature hay nội dung passage.
    detail: str | None = None

    @property
    def accepted(self) -> bool:
        return self.brief is not None


def _refuse(reason: str, detail: str | None = None) -> FallbackDecision:
    return FallbackDecision(brief=None, refusal=reason, detail=detail)


# --- Trạng thái ML -----------------------------------------------------------------------
def prediction_state(job) -> str:
    """Cùng quy tắc với ``llm.worker.summary_context``; có test parity giữ hai bên khớp."""
    binary = job.prediction.get("binary_prediction")
    if job.prediction.get("status") == "error" or job.priority == "Unscored" or binary is None:
        return STATE_UNAVAILABLE
    return STATE_FLAGGED if binary == 1 else STATE_NOT_FLAGGED


# --- Quan sát từ event -------------------------------------------------------------------
_TOKEN = re.compile(r"[a-z0-9][a-z0-9_-]{0,29}", re.IGNORECASE)

# (field, nhãn tiếng Việt dùng khi thiếu dữ kiện)
_FIELD_LABELS = (
    ("proto", "giao thức"),
    ("service", "dịch vụ"),
    ("spkts", "số gói tin phía nguồn"),
    ("dpkts", "số gói tin phía đích"),
    ("sbytes", "lượng byte phía nguồn"),
    ("dbytes", "lượng byte phía đích"),
)


def _count(features: dict, key: str) -> int | None:
    value = features.get(key)
    # Schema Event khai báo số đếm là ``number``: nhận float nguyên (534.0) và viết dạng int.
    if type(value) is float and value.is_integer():
        value = int(value)
    # bool là subclass của int; loại để True không thành "1 gói tin".
    return value if type(value) is int and value >= 0 else None


def event_observations(features: Any) -> tuple[list[str], list[str], list[str]]:
    """Trả (các câu quan sát, field đã nêu, field bị bỏ). Chỉ nêu giá trị qua kiểm kiểu.

    Không nêu ``dur`` (đơn vị chưa xác nhận), IP, thời gian, score. Mỗi số/giá trị phạm trù
    được viết đúng dạng mà ``llm.factuality`` kiểm với evidence, nên tự kiểm sẽ bắt sai lệch.
    """
    if not isinstance(features, dict):
        return [], [], [name for name, _ in _FIELD_LABELS]
    sentences: dict[str, str] = {}
    service_unknown = False
    proto = features.get("proto")
    if isinstance(proto, str) and _TOKEN.fullmatch(proto):
        sentences["proto"] = f"Giao thức là {proto}."
    if "service" in features:
        service = features["service"]
        if service is None or service == "-":
            sentences["service"] = "Dịch vụ chưa được xác định."
            service_unknown = True
        elif isinstance(service, str) and _TOKEN.fullmatch(service):
            sentences["service"] = f"Dịch vụ là {service}."
    for field, who, unit in (("spkts", "nguồn", "gói tin"), ("dpkts", "đích", "gói tin"),
                             ("sbytes", "nguồn", "byte"), ("dbytes", "đích", "byte")):
        value = _count(features, field)
        if value is not None:
            sentences[field] = f"Phía {who} gửi {value} {unit}."
    if service_unknown and set(sentences) == {"service"}:
        # "Chưa xác định dịch vụ" một mình không phải quan sát về flow; coi như không có.
        sentences = {}
    observed = [name for name, _ in _FIELD_LABELS if name in sentences]
    omitted = [name for name, _ in _FIELD_LABELS if name not in sentences]
    return [sentences[name] for name in observed], observed, omitted


# --- Chọn checklist ----------------------------------------------------------------------
def _action_key(item: str) -> str:
    """Khóa khử trùng, cùng công thức với ``llm.quality.validate_quality`` (bỏ citation cuối)."""
    return re.sub(r"\s+", " ", re.sub(r"\s*\[[^\[\]\n]+\]\s*$", "", item)).strip().casefold()


class MalformedGuidanceError(ValueError):
    """Guidance của passage không đúng cấu trúc. Thông báo chỉ nêu vị trí và tên trường, không nêu giá trị."""


# Trường chuỗi bắt buộc của một bước tự nhận ``reviewed is True``. ``checklist_candidates`` (cũng được
# ``validate_quality`` gọi) đọc ``step["source_quote"]`` rồi ``step["conditions"]``/``["instruction"]``
# mà không kiểm tra, nên thiếu hoặc sai kiểu gây KeyError/TypeError, và bước này vẫn sẽ bị coi là
# "đã review". Hợp đồng nằm ở ``corpus_build.build()`` (buộc bốn trường chuỗi không rỗng, chỉ đưa bước
# reviewed vào chunk) và checksum của ``load_build()``; ``load_build()`` KHÔNG kiểm lại cấu trúc từng
# bước, nên module độc lập này không được giả định hợp đồng đó đúng.
_REVIEWED_STEP_TEXT_FIELDS = ("step_id", "conditions", "instruction", "source_quote")


def _require_wellformed_guidance(passages: list[Any]) -> None:
    """Từ chối (bằng ngoại lệ có kiểu) trước khi bất kỳ hàm nào đọc guidance không an toàn.

    Chỉ passage có ``metadata`` (source build) mang guidance. Một bước hỏng làm hỏng cả quyết định:
    không dùng "các bước còn lại của cùng passage", vì dữ liệu review đã không đáng tin.
    Bước không tự nhận đã review nhưng thiếu trường vẫn chỉ bị bỏ qua như trước.
    """
    for p_index, passage in enumerate(passages):
        if getattr(passage, "metadata", None) is None:
            continue
        where = f"passage[{p_index}]"
        if not isinstance(passage.metadata, dict) or not isinstance(getattr(passage, "text", None), str):
            raise MalformedGuidanceError(f"{where}: metadata/text không đúng kiểu")
        guidance = getattr(passage, "guidance", None)
        if not isinstance(guidance, (tuple, list)):
            raise MalformedGuidanceError(f"{where}.guidance: không phải dãy")
        for s_index, step in enumerate(guidance):
            if not isinstance(step, dict):
                raise MalformedGuidanceError(f"{where}.guidance[{s_index}]: không phải mapping")
            if step.get("reviewed") is True:
                for field in _REVIEWED_STEP_TEXT_FIELDS:
                    if not isinstance(step.get(field), str):
                        raise MalformedGuidanceError(
                            f"{where}.guidance[{s_index}].{field}: thiếu hoặc không phải chuỗi")


@dataclass(frozen=True)
class _Candidate:
    rank: int
    passage_order: int
    source_id: str
    step_id: str
    item: str


def select_steps(state: str, passages: Iterable[Any]) -> list[_Candidate]:
    """Chọn tối đa ``MAX_STEPS`` bước đã review, áp dụng cho ``state``, không trùng hành động.

    Thứ tự: rank của policy, rồi thứ hạng retrieval của passage, rồi source_id. Khử trùng giữ
    bản đến từ passage được retrieve tốt hơn. Ném ``MalformedGuidanceError`` nếu guidance hỏng
    cấu trúc (``build_fallback_brief`` đổi nó thành quyết định từ chối).
    """
    passages = list(passages)
    _require_wellformed_guidance(passages)
    # Tập chuỗi hợp lệ do chính validator dùng; mọi item của fallback phải thuộc tập này.
    canonical = set(checklist_candidates(passages))
    seen: set[str] = set()
    found: list[_Candidate] = []
    for order, passage in enumerate(passages):
        metadata = getattr(passage, "metadata", None)
        # Passage legacy (không metadata) chỉ có bước 'development' chưa review: bỏ qua.
        if metadata is None or metadata.get("document_role") == "field-reference-only":
            continue
        for step in passage.guidance:
            if not isinstance(step, dict) or step.get("reviewed") is not True:
                continue
            policy = STEP_POLICY.get(step.get("step_id"))
            if policy is None or state not in policy.states:
                continue
            conditions, instruction = step.get("conditions"), step.get("instruction")
            if not (isinstance(conditions, str) and isinstance(instruction, str)
                    and conditions.strip() and instruction.strip()):
                continue
            item = f"{conditions} {instruction} [{passage.source_id}]"
            if item not in canonical:
                continue
            key = _action_key(item)
            if key in seen:
                continue
            seen.add(key)
            found.append(_Candidate(policy.rank, order, passage.source_id, step["step_id"], item))
    found.sort(key=lambda c: (c.rank, c.passage_order, c.source_id))
    return found[:MAX_STEPS]


# --- Tự kiểm: cùng đường kiểm tra với worker ---------------------------------------------
def _check_like_worker(job, brief: GeneratedBrief, passages: list[Any]) -> None:
    """Lặp lại đúng thứ tự kiểm tra của worker rồi gọi ``validate_quality`` nguyên bản.

    Bản sao của đoạn kiểm citation/trường rỗng trong ``BriefWorker.process``; khi tích hợp nên tách thành một
    hàm dùng chung trong ``llm.quality`` (đổi cả worker và inventory handoff D), chưa làm ở module độc lập này.
    Parity được giữ bằng test chạy output fallback qua ``BriefWorker`` thật.
    """
    sources = set(brief.source_references)
    if not sources <= {p.source_id for p in passages}:
        raise GenerationError("ERR_LLM_CITATION")
    all_text = "\n".join([brief.summary, *brief.checklist, brief.uncertainty])
    citations = set(re.findall(r"\[([^\[\]\n]+)\]", all_text))
    if citations != sources or any(
        not item.strip() or not any(f"[{source}]" in item for source in sources)
        for item in brief.checklist
    ):
        raise GenerationError("ERR_LLM_CITATION")
    if not brief.summary.strip() or not brief.uncertainty.strip():
        raise GenerationError("ERR_LLM_OUTPUT_SCHEMA")
    validate_quality(job, brief, passages)


_UNCERTAINTY = (
    "Brief dự phòng dựng tự động từ evidence của event và các bước hướng dẫn có ghi nhận review "
    "(chưa phải playbook chung được duyệt); không có nội dung do LLM tạo. "
    "Chưa có ngữ cảnh điều tra đầy đủ nên chưa thể kết luận bản chất luồng; cần đối chiếu thêm bằng chứng."
)
_SUMMARY_TAIL = "Đây chỉ là mô tả quan sát, chưa đủ để kết luận bản chất luồng."


def build_fallback_brief(job, passages: Iterable[Any], *, original_error_code: str,
                         disclaimer: str) -> FallbackDecision:
    """Dựng Brief dự phòng hoặc từ chối.

    ``job``: BriefJob. ``passages``: kết quả retrieval của chính job đó.
    ``original_error_code``: mã lỗi của lần sinh LLM thất bại (phải nằm trong allowlist).
    ``disclaimer``: câu giới hạn corpus mà worker vẫn gắn vào uncertainty (``retriever.disclaimer``).
    Bắt buộc truyền (không có mặc định) để khi tích hợp không thể quên câu giới hạn corpus.
    Không có tham số nào nhận raw output của LLM.
    """
    if not is_fallback_eligible(original_error_code):
        return _refuse(REFUSAL_ERROR_NOT_ELIGIBLE)
    try:
        checked = validate_job(job.model_dump())
    except (ValueError, TypeError, AttributeError):
        return _refuse(REFUSAL_INPUT_INVALID)
    passages = list(passages)
    if not passages:
        return _refuse(REFUSAL_NO_EVIDENCE)
    try:
        _require_wellformed_guidance(passages)
    except MalformedGuidanceError as exc:
        return _refuse(REFUSAL_MALFORMED_GUIDANCE, str(exc))

    sentences, observed, omitted = event_observations(checked.allowed_evidence.get("features"))
    if not sentences:
        return _refuse(REFUSAL_NO_EVENT_OBSERVATION)
    state = prediction_state(checked)
    steps = select_steps(state, passages)
    if not steps:
        return _refuse(REFUSAL_NO_APPLICABLE_GUIDANCE)

    labels = dict(_FIELD_LABELS)
    uncertainty = _UNCERTAINTY
    if omitted:
        uncertainty += " Chưa có dữ kiện hợp lệ về: " + ", ".join(labels[name] for name in omitted) + "."
    references = list(dict.fromkeys(step.source_id for step in steps))
    try:
        raw = GeneratedBrief(
            summary="Quan sát từ evidence: " + " ".join(sentences) + " " + _SUMMARY_TAIL,
            checklist=[step.item for step in steps],
            uncertainty=uncertainty,
            source_references=references,
        )
        _check_like_worker(checked, raw, passages)
    except GenerationError as exc:
        return _refuse(REFUSAL_SELF_CHECK_FAILED, exc.code)
    except ValidationError:
        return _refuse(REFUSAL_SELF_CHECK_FAILED, "ERR_LLM_OUTPUT_SCHEMA")

    # Lắp lõi giống worker: câu phân loại/priority do code hiện hành, không do nội dung dựng.
    # Import trễ để sau này worker có thể import module này mà không vòng lặp.
    from llm.worker import summary_context
    return FallbackDecision(brief=FallbackBrief(
        summary=summary_context(checked) + " " + raw.summary.strip(),
        checklist=tuple(raw.checklist),
        uncertainty=disclaimer + raw.uncertainty,
        source_references=tuple(raw.source_references),
        generator_version=FALLBACK_VERSION,
        original_error_code=original_error_code,
        state=state,
        step_ids=tuple(step.step_id for step in steps),
        observed_fields=tuple(observed),
        omitted_fields=tuple(omitted),
    ))
