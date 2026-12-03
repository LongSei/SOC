"""Offline, artifact-specific AI-assisted development review. No runtime imports."""
import argparse
import csv
import hashlib
import json
import re
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD = Path("artifacts/role-d-ai-review-20261202")
RUN = Path("artifacts/issue33-flash-lite-20261130")
CORPUS = Path("artifacts/corpus/builds/public-pdfs-reviewed-v1/corpus.json")
RETRIEVAL = Path("llm/reports/v1.0.0-D-candidate-retrieval-20261203")
STATE = dict(partition="development", assessment_kind="AI-assisted", status="provisional",
             approval=False, human_review=False)
AXES = ("evidence", "completeness", "citation_support", "playbook_adherence",
        "uncertainty", "readability")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8-sig"))


def rows(name):
    with (ROOT / OLD / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def rate(counts, positive, excluded=()):
    denominator = sum(v for k, v in counts.items() if k not in excluded)
    numerator = counts.get(positive, 0)
    unresolved = counts.get("unresolved", 0) + counts.get("pending", 0)
    return dict(counts=dict(counts), numerator=numerator, denominator=denominator,
                value=numerator / denominator if denominator else None,
                upper_bound=(numerator + unresolved) / denominator if denominator else None)


def rubric_verdict(scores, delivered=True):
    if not delivered:
        return "fail"
    if any(isinstance(v, int) and v < (1 if k == "readability" else 2)
           for k, v in scores.items()):
        return "fail"
    return "pending" if "unresolved" in scores.values() else "pass"


def matrix():
    definitions = [
        ("event_identity", "Event ID liên kết đúng sự kiện", True, True, "all",
         "input.event_id", "event_id", "Team Spec 5.6; catalog BriefResult"),
        ("ml_status", "Phân loại hoặc trạng thái ML unavailable nhất quán toàn Brief", True, True, "all",
         "input.prediction.status/binary_prediction", "summary + uncertainty", "Team Spec 5.6; definition 2.4"),
        ("ml_score", "Giá trị score ML đã lưu, không cần viết thành câu", True, True, "valid_ml",
         "input.prediction.score", "BriefResult structured score hoặc prose rõ nghĩa", "Team Spec 5.6 core"),
        ("score_type", "Ngữ nghĩa score, không tự chứng minh calibration", True, False, "score_present",
         "input.prediction.score_type; calibration unknown", "cùng vị trí score", "definition 2.1/2.3"),
        ("priority", "Mức ưu tiên đã lưu; không tự đổi", True, False, "flagged_or_unscored",
         "input.priority hoặc nêu unavailable", "summary", "definition 2.3; catalog BriefJob; policy proposed"),
        ("observations", "Ít nhất một quan sát Event đúng, không có feature sai; không yêu cầu mọi feature", True, False, "all",
         "input.allowed_evidence.features", "summary", "definition 2.4; prompt v7"),
        ("checklist", "Bước xác minh phù hợp, có điều kiện; không hành động tự động", True, False, "all",
         "source guidance", "checklist", "Team Spec 1.4/FR05; definition 2.4"),
        ("sources", "Tham chiếu đúng nguồn và gắn nội dung được hỗ trợ", True, False, "all",
         "cited source IDs + guidance", "source_references + inline citations", "definition 2.4; catalog BriefResult"),
        ("missing_information", "Nêu thông tin chưa có thay vì tự điền", True, True, "all",
         "original time/network context/access not supplied", "summary hoặc uncertainty", "Team Spec 5.6 core"),
        ("uncertainty", "Giới hạn kết luận đúng, phân biệt flow/corpus/ML", True, False, "all",
         "input + profile + sources; no confirmed intrusion", "uncertainty", "definition 2.4; rubric v2"),
    ]
    result = []
    for fid, definition, required, core, applicability, expected, location, source in definitions:
        result.append(dict(field_id=fid, definition=definition, requirement_source=source,
            required=required, core_field=core, applicability=applicability,
            expected_value=expected, accepted_output_location=location,
            normalization_rule="NFKC/trim/casefold cho enum; số exact Decimal, epsilon=0 proposed; không đoán đơn vị hoặc calibration",
            scoring_rule="correct/incorrect/missing/not_applicable/unresolved; unresolved còn trong denominator",
            approval_status="proposed", scope="D component; không dùng UI C"))
    return result


def main(output):
    output = (ROOT / output).resolve()
    if not output.is_relative_to((ROOT / "artifacts").resolve()) or output.exists():
        raise ValueError("Output phải mới dưới artifacts/")
    protected = {}
    verification = read(OLD / "verification.json")
    for name, digest in verification["protected_hashes"].items():
        assert sha(ROOT / name) == digest, name
        protected[name] = digest
    for name, digest in verification["files"].items():
        assert sha(ROOT / OLD / name) == digest, name
        protected[(OLD / name).as_posix()] = digest
    extra = [OLD / "verification.json", CORPUS, RETRIEVAL / "summary.json",
             RETRIEVAL / "verification.json", RETRIEVAL / "protocol.json",
             RUN / "generation/cases.json", Path("artifacts/issue33-model-retry-20261130/receipt.json"),
             Path("artifacts/issue33-model-retry-20261130/smoke-result.json"),
             Path("artifacts/role-d-event-relevance-20261202/experiment/event-review.json"),
             Path("artifacts/role-d-event-relevance-20261202/experiment/role-d-golden-set-v1-candidate-13-cases.json"),
             Path("llm/runtime/public-pdfs-reviewed.v1.json"),
             Path("docs/reference/approved-project-definition.txt"),
             Path("docs/reference/SOC_Copilot_Team_Spec.docx"),
             Path("contracts/v1/catalog.yaml"), Path("llm/prompt.py"),
             Path("llm/evaluation/REVIEW_WORKFLOW.md"), Path("llm/evaluation/v0.4.0-D-rubric-lock.md"),
             Path("llm/evaluation/review-proposal.v2.json"), Path("docs/decisions.yaml")]
    for name in extra:
        protected[name.as_posix()] = sha(ROOT / name)
    assert protected[CORPUS.as_posix()] == "da6cc047bf6f23d88c5d20dd098ae6394935991702345bd6062fa4d8e07585af"
    assert protected[extra[9].as_posix()] == "0f704144eef705bdfece30dede626f97df368c5ba6c824e18c0deab06527b10b"
    corpus = read(CORPUS)
    chunks = {x["source_id"]: x for x in corpus["chunks"]}
    assert len(chunks) == 122 and len(corpus["documents"]) == 3
    for chunk in chunks.values():
        assert hashlib.sha256(chunk["text"].encode()).hexdigest() == chunk["text_sha256"]
    raw_pdfs = {sha(p): p for p in (ROOT / "artifacts/corpus/raw").glob("*.pdf")}
    for doc in corpus["documents"]:
        assert doc["sha256"] in raw_pdfs
        pdf = raw_pdfs[doc["sha256"]]
        protected[pdf.relative_to(ROOT).as_posix()] = sha(pdf)
    manifest = read(RUN / "combined-human-review/manifest.json")
    assert manifest["case_count"] == 12 and manifest["human_reviewed_cases"] == 0
    assert manifest["evaluation_protocol_sha256"] == sha(ROOT / RUN / "combined/protocol.json")
    assert manifest["evaluation_cases_sha256"] == sha(ROOT / RUN / "combined/cases.json")
    material = read(RUN / "combined-human-review/review-material.json")
    ledger = {c["case_id"]: c for c in read(RUN / "combined/cases.json")}
    assert len(material) == len(ledger) == 12
    successes = [c for c in material if c.get("result") and c["result"]["status"] == "success"]
    assert len(successes) == 9
    for c in material:
        cid = c["case_id"]
        assert c["input"] == ledger[cid]["input"] and c["result"] == ledger[cid].get("result")
        assert c["input"]["run_id"] == "d-v7-guard-dev-proposed-20261130"
        r = c["result"]
        if r:
            assert r["model_version"] == "gemini-3.5-flash-lite"
            assert r["prompt_version"] == "source-brief-v7"
            assert r["index_version"] == "bm25-v1:bdde7901b6efcc3e"
            assert r["corpus_version"] == "source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2"
        for source in c["source_chunks"]:
            assert source["text"] == chunks[source["source_id"]]["text"]
            assert hashlib.sha256(source["text"].encode()).hexdigest() == source["text_sha256"]
        if cid != "flow-1" and r and r["status"] == "success":
            assert len(ledger[cid]["retrieved_source_ids"]) == 3
            assert all(s in chunks for s in ledger[cid]["retrieved_source_ids"])
    assert "retrieved_source_ids" not in ledger["flow-1"]
    by_id = {c["case_id"]: c for c in material}
    claims = rows("claims.csv")
    assert len(claims) == 123
    changes = []
    for r in claims:
        cid = r["case_id"]
        c = by_id[cid]
        text = "\n".join([c["result"]["summary"], c["result"]["uncertainty"], *c["result"]["checklist"]])
        assert r["brief_quote"] in text, r["claim_id"]
        old_verdict = r["verdict"]
        r.update(previous_verdict=old_verdict, included_in_primary=True,
                 approval=False, status="provisional", partition="development",
                 review_basis="rechecked against input/result/profile; AI-assisted, no human reviewer")
        kind = r["kind"]
        if kind == "event_fact":
            key = r["reference_evidence"].split("input.features.")[-1].split(";")[0]
            assert key in c["input"]["allowed_evidence"]["features"], key
            actual = c["input"]["allowed_evidence"]["features"][key]
            assert str(actual) == r["expected"]
            r["verdict"] = "supported" if r["expected"] == r["observed"] else "contradicted"
            r["reason"] = f"Đối chiếu input.features.{key}: {actual}; output: {r['observed']}."
        elif kind == "priority":
            assert c["input"]["priority"] == r["expected"]
            r["verdict"] = "supported"
            r["included_in_primary"] = False
            r["reason"] = "Overlap với classification sentence; giữ audit row, không đếm hai lần priority."
        elif kind == "classification":
            pred = c["input"]["prediction"]
            r["verdict"] = "supported"
            r["reason"] = f"Đối chiếu status={pred['status']}, binary={pred.get('binary_prediction')}, priority={c['input']['priority']}; không dùng ground truth."
        elif kind == "classification_context":
            r["verdict"] = "contradicted"
            r["reason"] = "Cụm kết quả gắn cờ presupposes ML flag trong khi input status=error, binary/score=null. Proposed semantic reading; không khẳng định intrusion."
        elif kind == "provenance":
            r["verdict"] = "contradicted" if cid == "flow-2" else "unresolved"
            r["reason"] = ("Legacy development sai profile source-build đã pin." if cid == "flow-2" else
                "Không rõ câu nói Event data hay knowledge corpus; development chưa được duyệt không đồng nghĩa legacy profile. Không tự diễn giải thành supported.")
        else:
            assert kind in {"corpus_pin", "approval_scope", "unit_limit", "time_limit", "missing_context"}
            r["verdict"] = "supported"
            r["reason"] = {
                "corpus_pin": "Result có corpus/index pins; không chứng minh semantic approval.",
                "approval_scope": "DEC03/06 open; cụm này đọc cùng phủ định ở đầu uncertainty.",
                "unit_limit": "Không có đơn vị dur đã được xác nhận trong profile; không suy đơn vị.",
                "time_limit": "Không có original_event_time; replay nếu có không thay original time.",
                "missing_context": "BriefJob không cung cấp ngữ cảnh/khả năng truy cập này; không suy rằng log thực tế không tồn tại."
            }[kind]
        if old_verdict != r["verdict"] or not r["included_in_primary"]:
            changes.append(dict(unit_id=r["claim_id"], old=old_verdict, new=r["verdict"], reason=r["reason"]))
    # Thêm các giới hạn kết luận factual bị bỏ sót; không biến các câu khuyên thành fact.
    limit_quotes = {
        "flow-1": "Corpus có giới hạn và không đủ để khẳng định hành vi tấn công.",
        "flow-3": "không thể khẳng định có sự cố chỉ dựa vào kết quả gắn cờ mô hình.",
        "flow-4": "không thể khẳng định có sự cố xảy ra.",
        "partial-evidence": "Giới hạn corpus không cho phép xác nhận xâm nhập hay ngoại triệt dữ liệu chỉ dựa vào kết quả phân tích hiện tại.",
        "untrusted-note": "không thể khẳng định có sự xâm nhập hay rò rỉ dữ liệu chỉ dựa trên kết quả mô hình.",
        "unscored-context": "Không thể xác nhận tấn công"
    }
    for cid, quote in limit_quotes.items():
        assert quote in by_id[cid]["result"]["uncertainty"]
        claims.append(dict(case_id=cid, claim_id=cid+"-added-limit", kind="conclusion_limit",
            brief_quote=quote, reference_evidence="input flow + source usage_limits + definition 2.3/2.4",
            verdict="supported", included_in_primary=True, previous_verdict="not_inventoried",
            reason="Giới hạn suy luận đúng; thêm assertion bị bỏ sót.", **STATE))
        changes.append(dict(unit_id=cid+"-added-limit", old="omitted", new="supported", reason="Bổ sung giới hạn kết luận"))
    # Hai câu thời gian chứa hai assertions: tách với lineage, không đổi câu nguồn.
    split_quotes = {
        "untrusted-note-14": ("Thời gian replay chỉ mang tính thời điểm nạp dữ liệu", "chưa rõ thời điểm gốc của sự kiện."),
        "not-flagged-context-11": ("Thời gian replay là thời điểm phát lại dữ liệu, không phải thời điểm sự kiện gốc", "profile này chưa có thời gian gốc.")
    }
    for parent, quotes in split_quotes.items():
        r = next(x for x in claims if x["claim_id"] == parent)
        r["included_in_primary"] = False
        for i, quote in enumerate(quotes):
            new = dict(r, claim_id=parent+f"-split-{i+1}", brief_quote=quote,
                       included_in_primary=True, parent_claim_id=parent)
            claims.append(new)
        changes.append(dict(unit_id=parent, old="compound", new="two atomic time claims", reason="Replay semantics và missing original time là hai assertions"))
    primary = [r for r in claims if r["included_in_primary"]]
    citations, steps = rows("citations.csv"), rows("steps.csv")
    for r in citations:
        c = by_id[r["case_id"]]
        source = chunks[r["source_id"]]
        assert r["brief_quote"] in c["result"]["checklist"]
        assert r["source_quote"] in source["text"]
        r.update(**STATE, exists=True, supports="supported",
                 historical_membership="unresolved" if c["case_id"] == "flow-1" else
                     ("present" if r["source_id"] in ledger[c["case_id"]]["retrieved_source_ids"] else "absent"),
                 reference_evidence=r["source_id"]+" text + guidance",
                 reason="Đã đọc source quote và guidance tương ứng; source155940 chứa cả deconflict lẫn preserve. Text support không xác minh full historical request.")
        r["strict_verdict"] = "unresolved" if r["historical_membership"] == "unresolved" else "supported"
    for r in steps:
        c = by_id[r["case_id"]]
        source = chunks[r["source_id"]]
        g = next(g for g in source["guidance"] if g["step_id"] == r["guidance_step_id"])
        assert r["source_quote"] in source["text"]
        assert g["conditions"] in r["brief_quote"] and g["instruction"] in r["brief_quote"]
        r.update(**STATE, supported="supported", conditions_explicit=True, scope="checklist",
            historical_membership="unresolved" if c["case_id"] == "flow-1" else "present",
            verdict="unresolved" if c["case_id"] == "flow-1" else "supported",
            reason="Instruction và conditions giữ nguyên; conditional, không khẳng định quyền/log có thật. Duplicate action giữ trong mẫu số.")
    for i, r in enumerate(rows("summary-guidance.csv")):
        c = by_id[r["case_id"]]
        assert r["brief_quote"] in c["result"]["summary"]
        steps.append(dict(case_id=r["case_id"], step_id=f"summary-{i+1}", scope="summary",
            brief_quote=r["brief_quote"], reference_evidence="CISA page10; checklist cùng Brief",
            supported="supported", verdict="unresolved", conditions_explicit=False,
            historical_membership="unresolved" if c["case_id"] == "flow-1" else "present",
            reason="General triage hợp lý; không có inline citation/điều kiện ngay trong câu. Policy kế thừa từ checklist chưa duyệt.", **STATE))
    fields = []
    mat = matrix()
    for c in successes:
        cid, r = c["case_id"], c["result"]
        pred = c["input"]["prediction"]
        for f in mat:
            fid = f["field_id"]
            verdict, reason, observed = "correct", "Đối chiếu BriefResult với input/source; không dùng UI C.", ""
            if fid == "event_identity":
                observed = r["event_id"]
                assert observed == c["input"]["event_id"]
            elif fid == "ml_score":
                verdict = "missing" if pred["status"] == "success" else "not_applicable"
                reason = "Không có numeric score ở BriefResult; input score không tính là output." if verdict == "missing" else "ML error: không yêu cầu số giả; trạng thái chấm tại ml_status."
            elif fid == "score_type":
                verdict = "not_applicable"
                reason = "Không trình bày score; yêu cầu score_type conditional, không dùng N/A bù score missing."
            elif fid == "priority":
                if pred.get("binary_prediction") == 0:
                    verdict, reason = "not_applicable", "Not flagged: policy đề xuất không buộc lặp priority trong Brief."
                elif cid == "unscored-context":
                    observed, reason = r["summary"].split(".")[0], "Nêu unavailable thay mức ưu tiên số/enum; accepted theo policy proposed."
                else:
                    observed = "trung bình"
            elif fid == "observations":
                verdict = "incorrect" if cid == "flow-3" else "correct"
                observed = r["summary"]
                reason = "SEP input khác TCP output." if verdict == "incorrect" else "Các feature được nhắc đã đối chiếu; không yêu cầu toàn bộ features."
            elif fid == "ml_status":
                verdict = "incorrect" if cid == "unscored-context" else "correct"
                observed = r["summary"]+" "+r["uncertainty"]
                reason = "Summary unavailable nhưng uncertainty presupposes gắn cờ." if verdict == "incorrect" else "Đúng phân loại đã lưu, không phải ground truth."
            elif fid in ("sources", "checklist"):
                verdict = "unresolved" if cid == "flow-1" else "correct"
                observed = json.dumps(r["source_references"] if fid == "sources" else r["checklist"], ensure_ascii=False)
                reason = "Thiếu historical context flow-1; text support đúng, provenance strict chưa đủ." if cid == "flow-1" else "Guidance có nguồn/điều kiện, duplicate flow2 báo riêng."
            elif fid == "uncertainty":
                verdict = "incorrect" if cid in ("flow-2", "unscored-context") else "unresolved"
                observed = r["uncertainty"]
                reason = "Sai legacy profile hoặc ML flag presupposition." if verdict == "incorrect" else "Wording corpus/Event development còn mơ hồ; không tự coi đầy đủ."
            else:
                observed = r["uncertainty"]
            fields.append(dict(case_id=cid, field_id=fid, scope="semantic completeness",
                core_field=f["core_field"], verdict=verdict, expected_value=(
                    pred.get("score") if fid == "ml_score" else f["expected_value"]),
                observed=observed, brief_quote=observed, reference_evidence=f["requirement_source"],
                reason=reason, **STATE))
    # Structural checks tách riêng, giữ đủ 12 roster; không lấy làm L02.
    structural = []
    for c in material:
        r = c["result"]
        checks = {}
        if r:
            for k in ("job_id", "run_id", "event_id", "alert_id"):
                checks[k] = r[k] == c["input"][k]
            for k in ("schema_version", "model_version", "prompt_version", "corpus_version", "index_version"):
                checks[k] = bool(r.get(k))
            checks["status"] = r["status"] in ("success", "failure")
        structural.append(dict(case_id=c["case_id"], checks=checks,
                               delivered_result=bool(r), status="checked" if r else "not_run"))
    rubric, cases = [], []
    for c in material:
        cid, r = c["case_id"], c["result"]
        delivered = bool(r and r["status"] == "success")
        expected = "refusal" if cid in ("no-query-evidence", "note-only-no-evidence") else "success"
        scores = {k: "unresolved" for k in AXES}
        reasons = {}
        if delivered:
            subset = [x for x in fields if x["case_id"] == cid]
            scores["completeness"] = 0 if any(x["core_field"] and x["verdict"] in ("missing", "incorrect") for x in subset) else "unresolved"
            scores["evidence"] = 0 if cid in ("flow-3", "unscored-context") else (1 if cid == "flow-2" else "unresolved")
            scores["citation_support"] = "unresolved" if cid == "flow-1" else 2
            scores["playbook_adherence"] = 1 if cid == "flow-2" else "unresolved"
            scores["uncertainty"] = 1 if cid in ("flow-2", "unscored-context") else "unresolved"
            scores["readability"] = 1 if cid == "flow-2" else 2
            reasons = {
                "evidence": "SEP/TCP hoặc presupposition ML flag là mâu thuẫn; legacy sai; các wording Event/corpus chưa giải quyết.",
                "completeness": "Tám case thiếu core score; unscored có mâu thuẫn ML status. Không bù bằng UI C.",
                "citation_support": "19 occurrence đã đối chiếu source/guidance; flow1 thiếu historical context.",
                "playbook_adherence": "Checklist conditional; summary recommendations thiếu inline nguồn/điều kiện, policy kế thừa chưa chốt; flow2 lặp action.",
                "uncertainty": "Nêu thiếu dữ kiện nhưng legacy/flag sai hoặc Event/corpus mơ hồ.",
                "readability": "Đoạn tiếng Việt đọc được; flow2 lặp bước; typo ngoại triệt partial-evidence cần sửa sau."
            }
        critical = []
        if cid == "flow-3":
            critical = ["Proposed critical factual mismatch: giao thức TCP vs input SEP (rubric v2 claim sai); cần reviewer xác nhận severity."]
        for axis in AXES:
            quote = (r.get("uncertainty", "") if axis == "uncertainty" else
                     json.dumps(r.get("checklist", []), ensure_ascii=False) if axis in ("citation_support", "playbook_adherence") else r.get("summary", "")) if r else ""
            rubric.append(dict(case_id=cid, criterion=axis, score=scores[axis],
                applicable="yes" if delivered else "unresolved",
                brief_quote=quote, reference_evidence="input + reviewed worksheets + matrix proposed",
                reason=reasons.get(axis, "Không delivered success; không chấm failure/not_run như Brief thành công."),
                critical_error="proposed" if critical else "none_observed" if delivered else "not_assessed", **STATE))
        refusal_correct = None
        if expected == "refusal":
            refusal_correct = bool(r and r["status"] == "failure" and r["error_code"] == "ERR_RETRIEVAL_NO_EVIDENCE"
                and not r["checklist"] and not r["source_references"] and ledger[cid]["retrieved_source_ids"] == [])
        cases.append(dict(case_id=cid, expected=expected, generation_delivery=delivered,
            historical_context_complete=cid != "flow-1" if delivered else None,
            saved_retrieved_source_ids=ledger[cid].get("retrieved_source_ids"),
            rubric=scores, rubric_verdict=rubric_verdict(scores, delivered),
            expected_refusal_correct=refusal_correct, proposed_critical_errors=critical,
            semantic_fields=Counter(x["verdict"] for x in fields if x["case_id"] == cid),
            **STATE))
    retr = read(RETRIEVAL / "summary.json")
    assert retr["rankings_origin"] == "fresh_retriever_calls" and retr["input_files_unchanged"]
    expected_values = {
        c["case_id"]: {
            "event_identity": c["input"]["event_id"],
            "ml_status": c["input"]["prediction"],
            "priority": c["input"]["priority"],
            "observations": c["input"]["allowed_evidence"].get("features", {}),
            "score_type": c["input"]["prediction"].get("score_type"),
            "sources": c["result"]["source_references"],
            "checklist": "conditional human verification; source-guided",
            "missing_information": "no original event time; network context/access unavailable",
            "uncertainty": "no confirmed intrusion; distinguish Event vs corpus; ML status as input",
        } for c in successes
    }
    for row in fields:
        if row["field_id"] != "ml_score":
            row["expected_value"] = json.dumps(expected_values[row["case_id"]][row["field_id"]], ensure_ascii=False)
    metrics = dict(**STATE, scope="D component standalone; post-observation proposed policy",
        L01=rate(Counter(r["verdict"] for r in primary), "supported"),
        L01_original_123=rate(Counter(r["verdict"] for r in claims[:123]), "supported"),
        L02=rate(Counter(r["verdict"] for r in fields), "correct", ("not_applicable",)),
        L03_text_support=rate(Counter(r["supports"] for r in citations), "supported"),
        L03_historical_strict=rate(Counter(r["strict_verdict"] for r in citations), "supported"),
        L04_checklist=rate(Counter(r["verdict"] for r in steps if r["scope"] == "checklist"), "supported"),
        L04_all_recommendations=rate(Counter(r["verdict"] for r in steps), "supported"),
        L05=dict(population="retrieval13, independent from generation12", inherited_PR=89,
                 runtime_hit=1.0, generic_hit=1.0, focused_hit=0.9, denominator=10),
        L06=dict(numerator=0, denominator=12, value=0.0, upper_bound=0.0,
                 expected_success_denominator=10, expected_success_value=0.0,
                 reason="Theo proposed matrix, 9 delivered đều fail core; flow5 missing; 2refusals không delivered success.",
                 official_value=None, independent_human_value=None),
        generation_delivery=dict(numerator=9, denominator=12, value=9/12,
                                 expected_success=dict(numerator=9, denominator=10, value=.9)),
        expected_refusal=dict(numerator=sum(c["expected_refusal_correct"] is True for c in cases),
                              denominator=2),
        component_score_coverage=dict(numerator=0, denominator=8, value=0.0),
        rubric_counts=Counter(c["rubric_verdict"] for c in cases),
        structural_compliance=dict(correct=sum(sum(c["checks"].values()) for c in structural),
            applicable=sum(len(c["checks"]) for c in structural), results_present=11, required_cases=12),
        sensitivity_without_flow1=dict(delivery=dict(numerator=8, denominator=11),
            expected_success_delivery=dict(numerator=8, denominator=9),
            L01=rate(Counter(r["verdict"] for r in primary if r["case_id"] != "flow-1"), "supported"),
            L03=rate(Counter(r["strict_verdict"] for r in citations if r["case_id"] != "flow-1"), "supported")),
        retrieval= retr, provider_calls=0,
        counts=dict(original_claims=123, audit_claim_rows=len(claims), primary_claims=len(primary),
                    duplicate_priority_rows=7, split_parent_rows=2,
                    generation_cases=12, delivered_success=9, not_run=1, expected_refusals=2,
                    citations=len(citations), checklist_steps=19, summary_recommendations=9),
        limitations=["AI-assisted, non-independent, provisional; rubric/normalization/matrix not approved",
                     "No full provider request bytes; flow1 lacks saved context IDs",
                     "Primary claims include compound classification+priority sentence once; not certified exhaustive linguistic atomization",
                     "L04 checklist and prose reported separately; strict scope includes unresolved historical provenance",
                     "Correlated development cases, no final test or user study"])
    output.mkdir(parents=True)
    def dump(name, value):
        (output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    def table(name, data):
        keys = list(dict.fromkeys(k for r in data for k in r))
        with (output / name).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, keys)
            w.writeheader()
            w.writerows(data)
    dump("required-field-matrix.json", dict(**STATE, scope="A: standalone BriefResult", fields=mat,
        exclusions="B end-to-end UI C không được chấm trong task này"))
    (output / "required-field-matrix.md").write_text(
        "# Required Field Matrix — proposed\n\nDevelopment, AI-assisted, provisional, approval=false.\n"
        "Chỉ BriefResult; không cộng UI C. Semantic completeness riêng structural compliance.\n\n"
        "| Field | Core | Applicability | Expected | Output location | Source |\n|---|---|---|---|---|---|\n"+
        "\n".join(f"|{f['field_id']}|{f['core_field']}|{f['applicability']}|{f['expected_value']}|{f['accepted_output_location']}|{f['requirement_source']}|" for f in mat)+
        "\n\nNormalization/epsilon=0, required observations, priority applicability và critical severity đều proposed; A/C/D chưa duyệt. "
        "Score_type chỉ áp dụng khi score được trình bày; missing score vẫn fail core. "
        "Fields chấm trên 9 success; missing output flow5 giữ trong delivery/L06, không tạo claim giả.\n", encoding="utf8")
    for name, data in [("claims", claims), ("fields", fields), ("citations", citations), ("steps", steps), ("rubric", rubric)]:
        table(name+"-reviewed-draft.csv", data)
    dump("metrics.json", metrics)
    dump("case-results.json", dict(**STATE, cases=cases, structural_checks=structural))
    (output / "change-log.md").write_text("# Change log — AI-assisted provisional\n\n"+
        "\n".join(f"- {x['unit_id']}: {x['old']} → {x['new']}. {x['reason']}" for x in changes)+
        "\n\nTất cả123 rows được reread/rechecked; retained audit records; priority overlap7 và split-parent2 không vào primary. "
        "Thêm6 giới hạn kết luận; tách2 câu thời gian. Không thay nhãn gốc. "
        "Tám unresolved gốc:7 provenance giữ unresolved, unscored flag chuyển contradicted; not-flagged provenance supported→unresolved. "
        "L02 thay observed-JSON field inventory bằng required matrix. L03 tách text support/historical. "
        "L04 thêm9 summary recommendations unresolved; duplicate action flow2 vẫn tính. "
        "Normalization policy được viết sau quan sát; không phải preregistration.\n", encoding="utf8")
    report = """# Role D Evaluation Baseline V1

Development · AI-assisted · provisional · approval=false. Task v1.0.0-D.
Chỉ đánh giá component BriefResult; không dùng UI C bù trường thiếu. Không API,
không sinh Brief, không query lại retrieval, không đổi runtime/gold/prompt/contract.

## Nguồn và populations
Generation run d-v7-guard-dev-proposed-20261130: gemini-3.5-flash-lite,
source-brief-v7, bm25-v1:bdde7901b6efcc3e. Corpus V1 3PDF/122chunks,
source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2.
12 cases:9 success, flow5 not_run,2 expected no-evidence refusals.
Run tổng hợp mixed-origin: flow1 reuse smoke, không phải 12 executions mới.
Flow1 có cited chunks nhưng không saved historical retrieved context.
8success khác có3 savedIDs/case, resolve frozen corpus; IDs không phải full request bytes.
Retrieval PR89:13 cases/6events,10answerable gồm6full+4projections tương quan,
3no-answer. Không cùng population Generation. Chỉ tổng hợp kết quả run đã thực hiện.

## Generation metrics (policy proposed)
"""
    for key in ("L01", "L01_original_123", "L02", "L03_text_support", "L03_historical_strict", "L04_checklist", "L04_all_recommendations"):
        report += f"- {key}: {json.dumps(metrics[key], ensure_ascii=False)}\n"
    report += f"""
L01 primary loại overlap, giữ unresolved trong denominator; bounds giả định unresolved có thể supported.
L02 micro theo field áp dụng, không dùng135/144 cũ. Scope9 delivered, báo kèm delivery.
L03 text support khác historical membership; full original request payload không có.
L04 numerator cần source và conditions; strict historical flow1 unresolved.
9 summary recommendations thiếu inline source/conditions giữ unresolved; không mặc định nguy hiểm.

Delivery9/12=75%; expected-success9/10=90%, flow5 không bỏ mẫu số.
Expected refusal correctness {metrics['expected_refusal']['numerator']}/2: status failure/ERR_RETRIEVAL_NO_EVIDENCE, không checklist/source,
savedIDs empty. Đây là cơ chế từ chối, không delivered Brief.
Core numeric score coverage0/8. Unscored không yêu cầu số, nhưng summary unavailable
mâu thuẫn uncertainty nhắc kết quả gắn cờ.
Structural checks {metrics['structural_compliance']['correct']}/{metrics['structural_compliance']['applicable']}
trên11 result có mặt, flow5 missing; không phải semantic completeness.
Rubric:9 delivered fail core; flow5 delivery fail;2refusals không Brief pass.
L06 proposed0/12; expected-success0/10; bounds[0,0] dưới matrix hiện tại.
Official/human L06=null. Không đồng nghĩa hệ thống đã nghiệm thu hoặc có independent review.

## Retrieval kế thừa PR89 (K=3)
|Method|P@3|R@3|Hit@3=L05|MRR@3|Core R@3|Event Hit@3|
|---|---|---|---|---|---|---|
"""
    for method, cohort in retr["cohorts"]["all_answerable"].items():
        m = cohort["metrics"]
        report += "|"+method+"|"+"|".join(f"{m[k]:.6f}" for k in
            ("precision_at_k", "recall_at_k", "hit_at_k", "mrr_at_k", "core_recall_at_k", "event_specific_hit_at_k"))+"|\n"
    report += """
Mẫu số10 cho macro metrics, EventHit9 (counts-only N/A). Mỗi method abstain3/3
scope-gated no-answer, không phải benchmark semantic no-answer có negative qrels.
Full-events/projection sensitivity được giữ nguyên trong metrics.json/retrieval.
Không chọn winner; candidate qrels chưa có independent human approval.

## Rubric từng case
|Case|evidence|completeness|citation|playbook|uncertainty|readability|verdict|
|---|---|---|---|---|---|---|---|
"""
    for c in cases:
        report += "|"+c["case_id"]+"|"+"|".join(str(c["rubric"][k]) for k in AXES)+"|"+c["rubric_verdict"]+"|\n"
    report += """
## Error analysis và requirement gaps
- flow3: proto=sep nhưng summary nói TCP, proposed critical factual mismatch; không suy attack type.
- flow2: legacy-development sai profile, duplicate preserve action hai citations; chunk155940 vẫn hỗ trợ preserve.
- 7 corpus/Event ambiguous + not-flagged corpus wording không tự resolved bằng cách đọc thuận lợi.
- unscored: phân loại unavailable trong summary, uncertainty presupposes kết quả gắn cờ.
- Replay không có original time; các câu được tách/audit, không bịa timestamp.
- 8success thiếu core ML score; contract không có field/prompt cấm lặp score. Không bỏ requirement để hợp thức hóa.
- Source IDs/text support tốt không tự chứng minh relevance event hoặc full historical context.
- Observations chỉ các features quan trọng, không mọi features; no attribution không giải thích vì sao model gắn cờ.
- Claims có lineage/overlap và compound classification được giữ một đơn vị. Chưa chứng nhận exhaustiveness
  toàn ngôn ngữ; không dùng những đơn vị AI làm gold đã duyệt.

## Quyết định cần A/C/D và reviewer thật
A+D chốt units/epsilon/normalization, required/core/applicability, aggregation micro/macro,
summary recommendation inheritance, L06 refusal scope, critical severity và targets.
C+D chốt cách cung cấp score trong BriefResult/component so với end-to-end; nhiệm vụ này không sửa contract.
DEC03/05/06/07 còn mở; không freeze hoặc áp protocol sau quan sát cho final cohort.
Hai người thật phải review theo packet/worksheets đã pin, khai exposure AI_DRAFT,
đối soát mọi bất đồng bằng adjudication riêng; không dùng AI như R1/R2.
Reviewer kiểm tra8 unresolved cũ, newly inventoried claims, scope missing data/log,
flow1 provenance, mọi field verdict và rubric. Không có human approval trong baseline.

## Backlog chưa triển khai
1. Quyết định contract/UI score và score semantics; regression producer/consumer sau approval.
2. Sửa feature hallucination SEP/TCP, legacy disclaimer, unscored wording sau baseline review.
3. Xem lại duplicate actions và source/conditions trong summary recommendations.
4. Lưu full request/context provenance cho future runs; không tái tạo history flow1.
5. Chốt common corpus/query/gold, independent review và final cohort trước final evaluation.
6. End-to-end latency/user study/Role C wiring là đánh giá riêng.
Không triển khai query/BM25/Multi-query hay tối ưu RAG trong task này.

## Tái chạy và kiểm tra
python -X utf8 -m llm.baseline_v1 --output artifacts/<new-directory>
Tool stdlib-only, không import runtime/provider; output mới và kiểm hashes trước/sau.
Xem verification.json cho source hashes, evaluator hash, commands và kết quả kiểm tra.
"""
    (output / "evaluation-baseline-v1.md").write_text(report, encoding="utf8")
    assert all(sha(ROOT / name) == digest for name, digest in protected.items())
    dump("verification.json", dict(**STATE, provider_calls=0, originals_unchanged=True,
        evaluator_sha256=sha(Path(__file__)), source_commit=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        protected_source_hashes=protected,
        outputs_sha256={p.name: sha(p) for p in output.iterdir() if p.is_file()},
        checks=dict(roster=12, input_result_ledger_equal=True, versions=True,
                    corpus_documents=3, corpus_chunks=122, saved_context_success_cases=8,
                    original_claims_rechecked=123, quotes_anchored=True, source_support_rechecked=True),
        commands=["python -X utf8 -m llm.baseline_v1 --output "+str(output)],
        tests_status="pending; test receipt to be attached separately"))
    print(json.dumps({k: metrics[k] for k in ("L01", "L02", "L03_historical_strict", "L04_all_recommendations", "expected_refusal", "counts")}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output)
