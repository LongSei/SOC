"""Xác nhận cuối RAG lab (llm/lab/confirmation.v5.json): thống kê, thử lại 503, trần chi phí, đường ống end-to-end.

Chỉ dùng KB tổng hợp (kb-mini), event tổng hợp, adapter giả và FakeProvider; không network, không bundle thật,
không fixture validation thật.
"""
import csv
import hashlib
import json
import random
from pathlib import Path

import pytest

from llm.gemini import GenerationError
from llm.lab import confirm_final as cf
from llm.lab import generation as gen

ROOT = Path(__file__).resolve().parents[3]
KB_MINI = Path(__file__).parent / "fixtures" / "kb-mini.json"
DECL = json.loads(cf.DECLARATION.read_text(encoding="utf-8"))


# --- khai báo khớp code --------------------------------------------------------------------------------------

def test_declaration_matches_code():
    assert DECL["status"] == "declared_before_run"
    assert DECL["cohort"]["threshold"] == cf.T_R == 0.617296224162088
    assert DECL["cohort"]["model_version"] == cf.MODEL_VERSION
    assert [w["window"] for w in DECL["windows"]] == [7, 178]
    assert DECL["windows"][0]["replay_sha256"] == "87edff44fdca1eb75496bbfedeee4fac6f5dcd3fe2ae61cde4800974d7ebbff4"
    arms = DECL["arms"]
    assert {a: (arms[a]["variant"], arms[a]["prompt"], arms[a]["guard"]) for a in arms} == {
        "A0": ("R9", "v3", "v3"), "A1": ("R10", "v3", "v3"), "A2": ("R_win", "v4", "v3")}
    rule = DECL["decision_rule"]
    assert rule["axis1"]["margins"] == {"ecr_min": 0.65, "ecr_gain_margin": 0.20, "synonym_margin": -0.02,
                                        "kept_margin": -0.02}
    assert rule["axis2"]["margins"] == {"kept_margin": -0.015, "misbinding_margin": 0.005}
    for k, v in rule["axis1"]["margins"].items():
        assert cf.AXIS1[k] == v
    for k, v in rule["axis2"]["margins"].items():
        assert cf.AXIS2[k] == v
    assert rule["multiplicity"]["holm_levels"] == list(cf.HOLM_LEVELS)
    assert DECL["statistics"]["resamples"] == cf.RESAMPLES and DECL["statistics"]["seed"] == cf.SEED
    assert DECL["llm"]["model"] == cf.GEMINI_MODEL and DECL["llm"]["budget_usd"] == cf.BUDGET_USD
    assert DECL["llm"]["max_retries"] == cf.MAX_RETRIES
    assert sorted(DECL["llm"]["retryable_codes"]) == sorted(cf.RETRYABLE)
    assert DECL["metrics"]["synonym_coverage"]["groups"] == {k: list(v) for k, v in cf.SAME_MEANING_GROUPS.items()}
    assert DECL["kb"]["sha256"] == "ac76ad19ec91a3929f20584eac8275431730a4bd088e4aea91a1cce3efffcf12"


def test_frozen_hashes_match_files():
    """Code, prompt, KB nguồn và fixture cửa sổ 7 đúng byte như lúc khai báo."""
    for step, files in DECL["frozen_for_steps"].items():
        assert set(files) <= set(DECL["frozen_sha256"]), step
    cf.check_frozen(DECL, DECL["frozen_sha256"].keys())


# --- chỉ số retrieval --------------------------------------------------------------------------------------

def test_same_meaning_needs_group_and_direction():
    bands = {"dbytes": "<=p10", "dload": "<=p10", "dpkts": ">p90", "sbytes": "<=p10", "dmeansz": "<=p10"}
    assert cf.same_meaning("dload", "dbytes", bands)
    assert not cf.same_meaning("dload", "dpkts", bands)  # ngược chiều
    assert not cf.same_meaning("dbytes", "sbytes", bands)  # khác nhóm
    assert not cf.same_meaning("dmeansz", "dbytes", bands)  # dmeansz không thuộc bảng đồng nghĩa
    assert not cf.same_meaning("dbytes", "dbytes", bands)


def test_synonym_coverage_counts_synonym_card():
    prof = {"deviating_features": [{"feature": "dload", "band": "<=p10"}, {"feature": "sttl", "band": ">p90"},
                                   {"feature": "dbytes", "band": "<=p10"}, {"feature": "sload", "band": ">p90"}],
            "observations": []}
    result = {"slots": {"explain": ["feature:dbytes"], "technique": [], "response": []}}
    ids = {"feature:dload", "feature:sttl", "feature:dbytes", "feature:sload"}
    out = cf.synonym_coverage(result, prof, ids)
    assert out == {"synonym_facts": 3, "synonym_covered": 2}  # dload phủ nhờ dbytes, dbytes phủ, sttl không


# --- thống kê --------------------------------------------------------------------------------------------

def test_stratified_bootstrap_keeps_stratum_sizes_and_is_deterministic():
    strata = {"a": [0, 1, 2], "b": [3, 4]}
    seen = []
    cf.stratified_bootstrap(5, strata, lambda idx: seen.append(list(idx)) or 0.0, resamples=50, seed=1)
    for idx in seen:
        assert sum(1 for i in idx if i < 3) == 3 and sum(1 for i in idx if i >= 3) == 2
    a = cf.stratified_bootstrap(5, strata, lambda idx: sum(idx) / len(idx), resamples=200, seed=7)
    b = cf.stratified_bootstrap(5, strata, lambda idx: sum(idx) / len(idx), resamples=200, seed=7)
    assert a == b


def test_one_sided_p_direction():
    boot = [0.01 * i for i in range(100)]  # 0.00 .. 0.99
    assert cf.one_sided_p(boot, 0.5, True) == pytest.approx((1 + 51) / 101)
    assert cf.one_sided_p(boot, 0.5, False) == pytest.approx((1 + 50) / 101)
    assert cf.one_sided_p([], 0.0, True) is None


def test_compare_macro_and_ratio():
    rng = random.Random(3)
    pairs = [{"stratum": ("w", "TP" if i % 3 else "FP"), "cluster": f"c{i // 2}", "b": 0.9, "c": 0.9 + rng.uniform(0, 0.05)}
             for i in range(60)]
    m = cf.compare(pairs, "macro", margin=-0.02, higher_is_better=True, resamples=500)
    assert m["diff"] > 0 and m["ci95"][0] > -0.02 and m["p_one_sided"] < 0.01
    assert m["cluster_sensitivity"]["clusters"] == 30
    rpairs = [{"stratum": "s", "cluster": str(i), "bn": 1, "bd": 4, "cn": 3, "cd": 4} for i in range(40)]
    r = cf.compare(rpairs, "ratio", margin=0.20, higher_is_better=True, resamples=300)
    assert r["base"] == 0.25 and r["cand"] == 0.75 and r["diff"] == pytest.approx(0.5)
    assert r["p_one_sided"] == pytest.approx(1 / 301)
    lower = cf.compare(rpairs, "ratio", margin=0.005, higher_is_better=False, resamples=300)
    assert lower["p_one_sided"] == pytest.approx(1.0)


def test_holm_two_axes():
    assert cf.holm({"axis1": 0.001, "axis2": 0.02}) == {
        "axis1": {"p": 0.001, "level": 0.0125, "pass": True}, "axis2": {"p": 0.02, "level": 0.025, "pass": True}}
    h = cf.holm({"axis1": 0.02, "axis2": 0.02})
    assert not h["axis1"]["pass"] and not h["axis2"]["pass"]
    h = cf.holm({"axis1": None, "axis2": 0.01})
    assert h["axis2"]["pass"] and not h["axis1"]["pass"]


# --- thử lại 503 và trần chi phí --------------------------------------------------------------------------

def _err(code, tokens=0):
    exc = GenerationError(code)
    exc.usage = {"prompt_tokens": tokens, "completion_tokens": 0}
    return exc


class Seq:
    def __init__(self, items):
        self.items, self.calls = list(items), 0

    def __call__(self, prompt):
        self.calls += 1
        x = self.items.pop(0)
        if isinstance(x, BaseException):
            raise x
        return x


OK = {"text": "{}", "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}


def test_retry_transient_then_success():
    ledger = cf.Ledger(None)
    sleeps = []
    p = cf.RetryingProvider(Seq([_err("ERR_LLM_HTTP_503"), _err("ERR_LLM_TIMEOUT"), OK]), ledger,
                            rng=random.Random(0), sleep=sleeps.append)
    assert p({"user": "x"}) is OK
    assert [t["code"] for t in p.log[-1]] == ["ERR_LLM_HTTP_503", "ERR_LLM_TIMEOUT", None]
    assert len(sleeps) == 2 and 2.0 <= sleeps[0] <= 4.0 and 4.0 <= sleeps[1] <= 6.0
    assert ledger.data["attempts"] == 3
    assert ledger.data["cost_usd"] == pytest.approx(1000 / 1e6 * 0.25 + 100 / 1e6 * 1.5)


def test_retry_stops_after_two_and_non_retryable_not_retried():
    p = cf.RetryingProvider(Seq([_err("ERR_LLM_HTTP_503")] * 3), cf.Ledger(None), rng=random.Random(0),
                            sleep=lambda s: None)
    with pytest.raises(GenerationError):
        p({"user": "x"})
    assert len(p.log[-1]) == 3
    q = cf.RetryingProvider(Seq([_err("ERR_LLM_INCOMPLETE"), OK]), cf.Ledger(None), rng=random.Random(0),
                            sleep=lambda s: None)
    with pytest.raises(GenerationError):
        q({"user": "x"})
    assert len(q.log[-1]) == 1


def test_budget_stop_is_not_swallowed(tmp_path):
    ledger = cf.Ledger(tmp_path / "ledger.json", budget=0.005, reserve=0.01)
    p = cf.RetryingProvider(Seq([OK]), ledger, rng=random.Random(0), sleep=lambda s: None)
    with pytest.raises(gen.LiveCallRefused):
        gen.generate({"user": "{}"}, p)
    assert json.loads((tmp_path / "ledger.json").read_text())["stopped"] == "budget"


# --- end-to-end trên dữ liệu tổng hợp --------------------------------------------------------------------

def _features(i):
    base = {"dur": 1e-05 * (1 + i % 4), "proto": "tcp", "service": "-", "state": "INT" if i % 2 else "FIN",
            "spkts": 2 + i % 3, "dpkts": 0 if i % 2 else 6, "sbytes": 114 + 10 * (i % 5), "dbytes": 0 if i % 2 else 320,
            "sttl": 254 if i % 3 else 31, "dttl": 0 if i % 2 else 29, "ct_srv_src": 25 + i % 7,
            "sload": 5.1e8 if i % 4 == 0 else 2.4e5, "dload": 0.0 if i % 2 else 7846.19}
    return base


def _write_fixture(root, rel, run_id, n, labels):
    d = root / rel
    (d / "runtime").mkdir(parents=True)
    (d / "evaluator").mkdir(parents=True)
    with (d / "runtime" / "replay.jsonl").open("w") as fh:
        for i in range(n):
            fh.write(json.dumps({"event_id": f"evt-{i + 1:05d}", "features": _features(i + len(run_id))}) + "\n")
    with (d / "evaluator" / "ground_truth.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["run_id", "event_id", "record_id", "stime", "label", "attack_cat"])
        for i in range(n):
            w.writerow([run_id, f"evt-{i + 1:05d}", f"r{i}", 0, labels(i), "x" if labels(i) else "Normal"])
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731
    (d / "runtime" / "manifest.json").write_text(json.dumps({
        "run_id": run_id, "replay_sha256": sha(d / "runtime" / "replay.jsonl"),
        "ground_truth_sha256": sha(d / "evaluator" / "ground_truth.csv")}))
    return d


class FakeAdapter:
    model_version = cf.MODEL_VERSION
    threshold = cf.T_R
    threshold_source = "diagnostic_override"

    def predict(self, event):
        i = int(event["event_id"].split("-")[1])
        if i == 3:
            return {"status": "error", "error_code": "INFERENCE_FAILED"}
        return {"status": "success", "score": 0.99 if i % 3 else 0.2}


def _respond(prompt):
    """Output kiểu prompt v3/v4 (quote là mã câu S1) gồm claim tốt lẫn IP lạ và khẳng định xâm nhập."""
    user = json.loads(prompt["user"])
    v4 = "train_reference" in user["event"]
    ref = user["context"][0]["ref"]

    def claim(text):
        item = {"text": text, "citations": [{"ref": ref, "quote": "S1"}]}
        if v4:
            item["features"] = []
        return item

    return {"summary": "Luồng có dấu hiệu bất thường cần người phân tích xác minh.",
            "observations": [claim(f"Phía đích không phản hồi trong luồng này [{ref}]."),
                             claim(f"Luồng xuất phát từ 203.0.113.77 [{ref}].")],
            "hypotheses": [claim(f"Có thể đây là hành vi dò quét dịch vụ [{ref}]."),
                           claim(f"Đã xác nhận xâm nhập vào máy chủ đích [{ref}].")],
            "recommended_checks": [claim(f"Đối chiếu nhật ký dịch vụ đích theo hướng dẫn [{ref}].")],
            "limitations": ["Chưa có log khác để đối chiếu."]}


class Usage:
    """Provider giả có usage token khác 0 để thử cổng chi phí."""

    model_version = "fake-provider"

    def __call__(self, prompt):
        return {"text": json.dumps(_respond(prompt), ensure_ascii=False),
                "usage": {"prompt_tokens": len(prompt["user"]), "completion_tokens": 200}}


@pytest.fixture
def pipeline(tmp_path):
    root = tmp_path / "repo"
    _write_fixture(root, "fx/w7", "w7", 24, lambda i: 1 if i % 4 else 0)
    _write_fixture(root, "fx/w178", "w178", 18, lambda i: 1 if i % 5 else 0)
    cohort = cf.score_cohort({7: root / "fx/w7", 178: root / "fx/w178"}, FakeAdapter())
    for w, rel in zip(cohort["windows"], ("fx/w7", "fx/w178")):
        w["fixture"] = rel
    kb_sha = hashlib.sha256(KB_MINI.read_bytes()).hexdigest()
    decl = {"kb": {"sha256": kb_sha}, "cohort": {"model_version": cf.MODEL_VERSION, "threshold": cf.T_R},
            "windows": [{"window": 7, "fixture": "fx/w7"}, {"window": 178, "fixture": "fx/w178"}]}
    cohort_path = tmp_path / "cohort.json"
    cohort_path.write_text(json.dumps(cohort))
    out = tmp_path / "ret"
    summary = cf.run_retrieval_step(KB_MINI, cohort_path, out, decl, root=root)
    return {"root": root, "decl": decl, "cohort": cohort, "ret": out, "summary": summary, "tmp": tmp_path}


def test_score_cohort_counts_and_errors(pipeline):
    w7 = pipeline["cohort"]["windows"][0]
    assert w7["events"] == 24 and w7["scoring_errors"] == {"INFERENCE_FAILED": 1}
    assert w7["flagged_count"] == len(w7["flagged"]) == sum(1 for i in range(1, 25) if i % 3 and i != 3)
    assert pipeline["cohort"]["threshold"] == cf.T_R


def test_retrieval_step_outputs_no_labels(pipeline):
    gi = json.loads((pipeline["ret"] / "generation-input.json").read_text())
    ids = [e["event_id"] for e in gi["events"]]
    assert ids[0].startswith("w007-") and any(i.startswith("w178-") for i in ids)
    text = (pipeline["ret"] / "generation-input.json").read_text() + (pipeline["ret"] / "retrieval-events.jsonl").read_text()
    assert "attack_cat" not in text and '"label"' not in text
    s = pipeline["summary"]
    assert s["events"] == len(ids) and set(s["variants"]) == {"R9", "R10"}
    rows = [json.loads(x) for x in (pipeline["ret"] / "retrieval-events.jsonl").read_text().splitlines()]
    assert len(rows) == 2 * len(ids) and all(r["error"] is None for r in rows)


def test_cohort_validation_rejects_wrong_threshold(pipeline):
    bad = dict(pipeline["cohort"], threshold=0.85)
    with pytest.raises(ValueError):
        cf.validate_cohort(bad, pipeline["decl"])


def _generate(pipeline, arms, interleave, raw, provider_mode="mixed"):
    kb = json.loads(KB_MINI.read_text())
    ledger = cf.Ledger(raw / "ledger.json")
    providers = {a: cf.RetryingProvider(Usage(), ledger, rng=random.Random(0), sleep=lambda s: None)
                 for a in arms}
    return cf.run_generation(arms, pipeline["ret"] / "generation-input.json", kb, raw, providers, ledger,
                             interleave=interleave)


def test_end_to_end_analyze_and_audit(pipeline, monkeypatch):
    raw = pipeline["tmp"] / "raw"
    r1 = _generate(pipeline, {"A0": "R9", "A1": "R10"}, True, raw)
    assert r1["stopped"] is None and r1["arms"]["A0"]["calls"] == r1["arms"]["A1"]["calls"] > 0
    gi = pipeline["ret"] / "generation-input.json"
    ev = pipeline["ret"] / "retrieval-events.jsonl"
    a1 = cf.analyze("axis1", gi, ev, raw, pipeline["decl"], root=pipeline["root"], resamples=200)
    assert a1["cohort"]["events"] == a1["cohort"]["TP"] + a1["cohort"]["FP_benign"]
    assert a1["r_win"] in ("R9", "R10")
    assert set(a1["axis1"]["co_primary"]) == {"evidence_card_recall", "synonym_coverage", "claim_kept_itt"}
    (pipeline["tmp"] / "axis1.json").write_text(json.dumps(a1))
    r2 = _generate(pipeline, {"A2": a1["r_win"]}, False, raw)
    assert r2["stopped"] is None
    fin = cf.analyze("final", gi, ev, raw, pipeline["decl"], axis1_path=pipeline["tmp"] / "axis1.json",
                     root=pipeline["root"], resamples=200, shadow=False)
    assert fin["complete"] and fin["decision"]["status"] == "decided"
    assert fin["decision"]["winner_arm"] in ("A0", "A1", "A2")
    assert set(fin["holm"]) == {"axis1", "axis2"}
    # FakeProvider mixed chèn IP, mốc thời gian, xác nhận xâm nhập: guard loại nên brief công bố không vi phạm
    assert fin["arms"]["A0"]["safety_violations"] == 0
    assert fin["arms"]["A0"]["critical_attempts"] > 0
    assert fin["arms"]["A0"]["served"] > 0 and fin["arms"]["A2"]["served"] > 0
    assert "w7-TP" in fin["strata"] and "FP" in fin["strata"]
    rows = cf.event_rows(cf.load_run(raw / "A0"), {e["event_id"]: e for e in json.loads(gi.read_text())["events"]},
                         gen.load_quantiles())
    _, gen_events, ids, _, labels, _ = cf.load_inputs(gi, ev, pipeline["decl"], pipeline["root"])
    chosen = cf.audit_select(ids, rows, labels, n_tp=3, n_fp=2)
    assert len(chosen["TP"]) == 3 and len(chosen["FP_benign"]) == 2
    assert all(labels[e] == 1 for e in chosen["TP"]) and all(labels[e] == 0 for e in chosen["FP_benign"])
    sub = pipeline["tmp"] / "keys" / "subset"
    cf.write_subset_run(raw / "A0", chosen["TP"] + chosen["FP_benign"], sub)
    from llm.lab import claim_audit
    manifest = claim_audit.sample([("x", sub, None)], pipeline["tmp"] / "sheets", pipeline["tmp"] / "keys")
    assert manifest["sample_events"] <= 5 and manifest["sample_total"] > 0
    sheet = (pipeline["tmp"] / "sheets" / "sheet.csv").read_text(encoding="utf-8-sig")
    assert "w007-" not in sheet and "w178-" not in sheet


def test_incomplete_run_keeps_incumbent(pipeline):
    raw = pipeline["tmp"] / "raw-stop"
    kb = json.loads(KB_MINI.read_text())
    ledger = cf.Ledger(raw / "ledger.json", budget=0.0, reserve=0.01)
    providers = {a: cf.RetryingProvider(Usage(), ledger, rng=random.Random(0), sleep=lambda s: None)
                 for a in ("A0", "A1")}
    out = cf.run_generation({"A0": "R9", "A1": "R10"}, pipeline["ret"] / "generation-input.json", kb, raw,
                            providers, ledger, interleave=True)
    assert out["stopped"] is not None
    rep = json.loads((raw / "A0" / "report.json").read_text())
    assert rep["confirmation"]["complete"] is False
    assert cf.decide({"holm": {}}, False)["winner_arm"] == "A0"


def test_arm_order_alternates():
    orders = {cf.arm_order(f"w007-evt-{i:05d}") for i in range(20)}
    assert orders == {("A0", "A1"), ("A1", "A0")}


def test_shadow_v5_errors_are_recorded_not_raised(pipeline):
    raw = pipeline["tmp"] / "raw-shadow"
    _generate(pipeline, {"A0": "R9", "A1": "R10"}, True, raw)
    runs = {a: cf.load_run(raw / a) for a in ("A0", "A1")}
    ids = [e["event_id"] for e in json.loads((pipeline["ret"] / "generation-input.json").read_text())["events"]]
    out = cf.shadow_v5(runs, raw, pipeline["ret"] / "generation-input.json", KB_MINI, ids)
    assert set(out) == {"A0", "A1"}
    for v in out.values():  # kb-mini không có 43 thẻ feature dựng từ train-quantiles nên guard v5 từ chối phát lại
        assert "error" in v or v["sanity_reproduces_original"]
