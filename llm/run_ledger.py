"""Kiểm ledger evaluator và resolve context đã lưu; không tái chạy truy vấn."""
from app.backend.models.contracts import BriefResultInput
from llm.input_validation import validate_job
from llm.retrieval import RetrievedPassage


def validate_ledger(protocol, records, retriever):
    """Reject hồ sơ không nhất quán trước output/provider; không sửa artifact gốc."""
    if not isinstance(protocol, dict) or not isinstance(protocol.get("prompt_version"), str) or not protocol["prompt_version"].strip():
        raise ValueError("Run protocol must pin prompt version")
    suite = protocol.get("suite")
    if not isinstance(suite, dict) or not isinstance(records, list):
        raise ValueError("Run protocol/ledger schema invalid")
    expected = {}
    for group in ("retrieval", "briefs"):
        cases = suite.get(group, [])
        if not isinstance(cases, list):
            raise ValueError("Run protocol roster invalid")
        for case in cases:
            key = case.get("case_id") if isinstance(case, dict) else None
            if not isinstance(key, str) or not key.strip() or key in expected:
                raise ValueError("Run protocol case IDs must be nonempty and unique")
            expected[key] = (group, case)
    if not any(group == "briefs" for group, _ in expected.values()):
        raise ValueError("Run has no protocol brief cases")
    seen = set()
    for record in records:
        key = record.get("case_id") if isinstance(record, dict) else None
        if not isinstance(key, str) or key not in expected or key in seen:
            raise ValueError("Run ledger case IDs duplicate or unknown")
        seen.add(key)
        if record.get("group") != expected[key][0]:
            raise ValueError("Run ledger group mismatch")
        if record.get("state") not in ("completed", "error", "not_run"):
            raise ValueError("Run ledger state invalid")
    if seen != set(expected):
        raise ValueError("Run ledger must retain full protocol roster")
    contexts, briefs = {}, []
    for record in records:
        if record["group"] != "briefs":
            continue
        key = record["case_id"]
        try:
            expected_job = validate_job(expected[key][1]["job"])
        except (ValueError, KeyError, TypeError):
            raise ValueError("Run protocol job contract invalid") from None
        if "input" in record:
            if validate_job(record["input"]) != expected_job:
                raise ValueError("Run input must match protocol job")
        elif record["state"] == "completed":
            raise ValueError("Completed run record missing input")
        result = record.get("result")
        if record["state"] == "completed" and result is None:
            raise ValueError("Completed run record missing result")
        if result is not None:
            if record["state"] != "completed":
                raise ValueError("Run result conflicts with record state")
            try:
                checked = BriefResultInput.model_validate(result)
            except ValueError:
                raise ValueError("Run result contract invalid") from None
            if not isinstance(checked.model_version, str) or not checked.model_version.strip():
                raise ValueError("Run result missing model version")
            if (checked.status == "success" and checked.error_code is not None) or (
                checked.status == "failure" and (not checked.error_code or checked.checklist or checked.source_references)
            ):
                raise ValueError("Run result status/error fields conflict")
            if any(getattr(checked, k) != getattr(expected_job, k) for k in ("job_id", "run_id", "event_id", "alert_id")):
                raise ValueError("Run result identity mismatch")
            if (checked.schema_version != "1.0.0" or checked.corpus_version != protocol.get("corpus_version")
                    or checked.index_version != protocol.get("index_version")
                    or checked.prompt_version != protocol.get("prompt_version")):
                raise ValueError("Run result version mismatch")
        ids = record.get("retrieved_source_ids")
        needs_context = result is not None and checked.status == "success"
        if ids is None and not needs_context:
            ids = []
        if (not isinstance(ids, list) or any(not isinstance(s, str) or not s for s in ids)
                or len(set(ids)) != len(ids) or len(ids) > retriever.k or (needs_context and not ids)):
            raise ValueError("Run missing or invalid saved retrieval context; reconstruction forbidden")
        passages = []
        for source_id in ids:
            try:
                source = retriever.resolve(source_id)
            except KeyError:
                raise ValueError("Saved retrieval context does not resolve in pinned corpus") from None
            meta = None
            if retriever.built:
                meta = {k: source.get(k) for k in ("document_id", "title", "url", "revision", "section", "page",
                                                   "char_start", "char_end", "source_sha256")}
                document = source.get("document", {})
                meta.update(document_role=document.get("document_role", "unspecified"),
                            usage_limits=document.get("usage_limits", retriever.disclaimer))
            passages.append(RetrievedPassage(source_id, source["text"], 0.0, meta))
        # Citation ngoài context là nội dung cần judge đánh giá, không bổ sung
        # source mới từ citation hoặc query hiện tại để hợp thức hóa brief.
        contexts[key] = passages
        briefs.append(record)
    return briefs, contexts
