"""Lần xác nhận thay thế v6 (llm/lab/confirmation.v6.json): chọn cửa sổ, 4 ô xen kẽ, giới hạn tốc độ, thử lại,
ngắt mạch 429, phân loại lỗi, chấm end-to-end.

Chỉ dùng KB tổng hợp (kb-mini), event tổng hợp, adapter giả và provider giả; không network, không bundle thật,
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
from llm.lab import confirm_v6 as v6
from llm.lab import generation as gen

KB_MINI = Path(__file__).parent / "fixtures" / "kb-mini.json"
DECL = json.loads(v6.DECLARATION.read_text(encoding="utf-8"))


# --- khai báo khớp code ----------------------------------------------------------------------------------

def test_declaration_matches_code():
    assert DECL["status"] == "declared_before_run"
    assert DECL["cohort"]["threshold"] == v6.T_R == 0.617296224162088
    assert DECL["cohort"]["model_version"] == v6.MODEL_VERSION
    assert DECL["kb"]["sha256"] == "ac76ad19ec91a3929f20584eac8275431730a4bd088e4aea91a1cce3efffcf12"
    cells = DECL["cells"]["definition"]
    assert {c: (cells[c]["variant"], cells[c]["prompt"]) for c in cells} == {
        c: (s["variant"], s["prompt"]) for c, s in v6.CELLS.items()}
    assert DECL["cells"]["order_seed"] == v6.CELL_ORDER_SEED
    w = DECL["windows"]
    assert sorted(w["excluded_windows"]) == sorted(v6.EXCLUDED_WINDOWS)
    assert w["period_boundary_stime"] == v6.PERIOD_BOUNDARY_STIME
    assert w["routed_limits"] == {"min_window": v6.ROUTED_MIN_WINDOW, "max_p2": v6.ROUTED_MAX_P2,
                                  "min_total": v6.ROUTED_MIN_TOTAL, "max_total": v6.ROUTED_MAX_TOTAL}
    assert w["fixtures"] == list(v6.FIXTURE_NAMES) and w["run_ids"] == list(v6.RUN_IDS)
    llm = DECL["llm"]
    assert llm["model"] == v6.GEMINI_MODEL and llm["budget_usd"] == v6.BUDGET_USD
    assert llm["max_retries"] == v6.MAX_RETRIES == 2
    assert sorted(llm["retryable_codes"]) == sorted(v6.RETRYABLE)
    assert llm["pacing"]["rpm"] == v6.RPM_LIMIT
    assert llm["pacing"]["retry_base_s"] == v6.RETRY_BASE_S and llm["pacing"]["retry_jitter_s"] == v6.RETRY_JITTER_S
    assert llm["circuit_breaker"]["events"] == v6.BREAKER_EVENTS
    assert llm["circuit_breaker"]["max_share_429"] == v6.BREAKER_MAX_429
    assert llm["canary"]["calls"] == v6.CANARY_CALLS and llm["canary"]["min_ok"] == v6.CANARY_MIN_OK
    rule = DECL["decision_rule"]
    for k, v in rule["axis1"]["margins"].items():
        assert cf.AXIS1[k] == v
    for k, v in rule["axis2"]["margins"].items():
        assert cf.AXIS2[k] == v
    assert rule["multiplicity"]["holm_levels"] == list(cf.HOLM_LEVELS)
    assert DECL["statistics"]["resamples"] == v6.RESAMPLES and DECL["statistics"]["seed"] == v6.SEED


def test_decision_rule_identical_to_v5():
    """Luật quyết định, chỉ số, thống kê giữ nguyên v5 (chỉ thêm phần abstain bất đồng)."""
    v5 = cf.load_declaration()
    for key in ("axis1", "axis2", "multiplicity", "outcome"):
        assert DECL["decision_rule"][key] == v5["decision_rule"][key], key
    for key in ("evidence_card_recall", "synonym_coverage", "claim_kept_rate", "misbinding", "safety_violation"):
        assert DECL["metrics"][key] == v5["metrics"][key], key
    for key in ("unit", "bootstrap", "resamples", "seed", "interval", "p_value", "cluster_sensitivity"):
        assert DECL["statistics"][key] == v5["statistics"][key], key


def test_frozen_hashes_match_files():
    for step, files in DECL["frozen_for_steps"].items():
        assert set(files) <= set(DECL["frozen_sha256"]), step
    v6.check_frozen(DECL, DECL["frozen_sha256"].keys())


# --- chọn cửa sổ -----------------------------------------------------------------------------------------

def _stat(window, period, routed, routed_fp):
    return {"window": window, "period": period, "routed": routed, "routed_FP": routed_fp}


def test_choose_windows_p2_max_fp_then_p1():
    stats = [_stat(3, "P1", 30, 1), _stat(5, "P1", 25, 1), _stat(9, "P1", 70, 3),
             _stat(150, "P2", 50, 12), _stat(160, "P2", 40, 12), _stat(170, "P2", 60, 30),
             _stat(178, "P2", 30, 40), _stat(181, "mixed", 30, 50)]
    out = v6.choose_windows(stats)
    # 170 quá trần P2, 178 đã dùng, 181 trộn giai đoạn; hòa FP 12 thì ít routed hơn (160)
    assert out["p2_window"] == 160
    # P1: 9 vượt tổng 80; 3 và 5 cùng FP 1, chọn routed nhiều hơn (3)
    assert out["chosen"] == [3, 160] and out["covers_P1_P2"] is True
    assert out["fixtures"]["3"]["fixture"] == v6.FIXTURE_NAMES[0]
    assert out["fixtures"]["160"]["run_id"] == v6.RUN_IDS[1]


def test_choose_windows_fallback_second_p2_and_infeasible():
    stats = [_stat(3, "P1", 5, 0), _stat(150, "P2", 30, 9), _stat(160, "P2", 25, 4)]
    out = v6.choose_windows(stats)
    assert out["chosen"] == [150, 160] and out["covers_P1_P2"] is False
    assert v6.choose_windows([_stat(150, "P2", 10, 9)])["status"] == "no_feasible_pair"


def test_period_and_window_stat():
    assert v6.period_of(1421927000, 1421928000) == "P1"
    assert v6.period_of(1424250000, 1424251000) == "P2"
    assert v6.period_of(1421927000, 1424251000) == "mixed"
    rows = [{"event_id": f"evt-{i:05d}", "features": {"a": i}, "label": i % 2, "stime": 1424250000 + i,
             "record_id": str(i)} for i in range(1, 7)]
    scores = [{"status": "success", "score": 0.9}, {"status": "success", "score": 0.1},
              {"status": "error", "error_code": "X"}, {"status": "success", "score": 0.7},
              {"status": "success", "score": 0.62}, {"status": "success", "score": 0.99}]
    routing = {"evt-00001": {"R9": True, "R10": True}, "evt-00004": {"R9": True, "R10": True},
               "evt-00005": {"R9": False, "R10": False}, "evt-00006": {"R9": True, "R10": False}}
    s = v6.window_stat(4, rows, scores, routing)
    assert s["flagged"] == 4 and s["scoring_errors"] == {"X": 1}
    assert s["routed"] == 3 and s["routed_FP"] == 2 and s["routed_TP"] == 1
    assert s["abstain_discordant_R9_R10"] == 1 and s["period"] == "P2"


def test_to_number_like_builder():
    assert v6.to_number("") is None and v6.to_number("3") == 3 and v6.to_number("0.5") == 0.5
    with pytest.raises(ValueError):
        v6.to_number("inf")


# --- giới hạn tốc độ, thử lại, ngắt mạch -------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def test_token_bucket_spaces_requests():
    clk = Clock()
    b = v6.TokenBucket(10, clock=clk, sleep=clk.sleep)
    assert b.acquire() == 0.0
    assert b.acquire() == pytest.approx(6.0)
    clk.t += 10.0
    assert b.acquire() == 0.0
    assert b.acquire() == pytest.approx(6.0)


def _err(code, tokens=0):
    exc = GenerationError(code)
    exc.usage = {"prompt_tokens": tokens, "completion_tokens": 0}
    return exc


class Seq:
    def __init__(self, items):
        self.items = list(items)

    def __call__(self, prompt):
        x = self.items.pop(0)
        if isinstance(x, BaseException):
            raise x
        return x


OK = {"text": "{}", "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}


def test_paced_retry_backoff_logs_and_costs():
    clk = Clock()
    ledger = v6.Ledger(None)
    p = v6.PacedProvider(Seq([_err("ERR_LLM_HTTP_503"), _err("ERR_LLM_TIMEOUT"), OK]), ledger,
                         v6.TokenBucket(10, clock=clk, sleep=clk.sleep), rng=random.Random(0), sleep=clk.sleep,
                         clock=clk, now=lambda: "2026-12-10T09:00:00Z")
    p.context = {"event_id": "e", "cell": "A0"}
    assert p({"user": "x"}) is OK
    assert [a["code"] for a in p.attempt_log] == ["ERR_LLM_HTTP_503", "ERR_LLM_TIMEOUT", None]
    assert [a["category"] for a in p.attempt_log] == ["unavailable_5xx_timeout", "unavailable_5xx_timeout", None]
    assert 10.0 <= p.attempt_log[1]["backoff_before_s"] <= 15.0
    assert 20.0 <= p.attempt_log[2]["backoff_before_s"] <= 25.0
    assert ledger.data["attempts"] == 3 and ledger.data["cost_retry_usd"] > 0 and ledger.data["cost_base_usd"] == 0
    q = v6.PacedProvider(Seq([_err("ERR_LLM_RESPONSE"), OK]), v6.Ledger(None), v6.TokenBucket(10, clock=clk,
                         sleep=clk.sleep), rng=random.Random(0), sleep=clk.sleep, clock=clk)
    with pytest.raises(GenerationError):
        q({"user": "x"})
    assert len(q.attempt_log) == 1 and q.attempt_log[0]["category"] == "output_parse_schema"


def test_error_categories():
    assert v6.error_category("ERR_LLM_HTTP_429") == "quota_429"
    assert v6.error_category("ERR_LLM_HTTP_503") == "unavailable_5xx_timeout"
    assert v6.error_category("ERR_LLM_TIMEOUT") == "unavailable_5xx_timeout"
    assert v6.error_category("malformed_json") == "output_parse_schema"
    assert v6.error_category(None) is None


def test_breaker_rolling_window():
    b = v6.Breaker(events=3, max_share=0.05)
    ok = [{"code": None}] * 4
    assert not b.record("e1", ok, 1) and not b.record("e2", ok, 2) and not b.record("e3", ok, 3)
    assert b.checks == 1
    assert b.record("e4", [{"code": "ERR_LLM_HTTP_429"}] + [{"code": None}] * 3, 4)
    assert b.tripped["routed_index"] == 4 and b.tripped["share_429"] == pytest.approx(1 / 12)


def test_cell_order_is_permutation_and_varies():
    orders = {tuple(v6.cell_order(f"w020-evt-{i:05d}")) for i in range(60)}
    assert all(sorted(o) == sorted(v6.CELLS) for o in orders)
    assert len(orders) > 6
    assert v6.cell_order("w020-evt-00001") == v6.cell_order("w020-evt-00001")


# --- end-to-end trên dữ liệu tổng hợp --------------------------------------------------------------------

def _features(i):
    return {"dur": 1e-05 * (1 + i % 4), "proto": "tcp", "service": "-", "state": "INT" if i % 2 else "FIN",
            "spkts": 2 + i % 3, "dpkts": 0 if i % 2 else 6, "sbytes": 114 + 10 * (i % 5), "dbytes": 0 if i % 2 else 320,
            "sttl": 254 if i % 3 else 31, "dttl": 0 if i % 2 else 29, "ct_srv_src": 25 + i % 7,
            "sload": 5.1e8 if i % 4 == 0 else 2.4e5, "dload": 0.0 if i % 2 else 7846.19}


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
        return {"status": "success", "score": 0.99 if i % 3 else 0.2}


def _respond(prompt):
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
            "hypotheses": [claim(f"Có thể đây là hành vi dò quét dịch vụ [{ref}].")],
            "recommended_checks": [claim(f"Đối chiếu nhật ký dịch vụ đích theo hướng dẫn [{ref}].")],
            "limitations": ["Chưa có log khác để đối chiếu."]}


class Fake:
    model_version = "fake-provider"

    def __init__(self, fail_every=0, code="ERR_LLM_HTTP_503"):
        self.n, self.fail_every, self.code = 0, fail_every, code

    def __call__(self, prompt):
        self.n += 1
        if self.fail_every and self.n % self.fail_every == 0:
            raise _err(self.code)
        return {"text": json.dumps(_respond(prompt), ensure_ascii=False),
                "usage": {"prompt_tokens": len(prompt["user"]), "completion_tokens": 200}}


@pytest.fixture
def pipeline(tmp_path):
    root = tmp_path / "repo"
    _write_fixture(root, v6.FIXTURE_NAMES[0], "w20", 24, lambda i: 1 if i % 4 else 0)
    _write_fixture(root, v6.FIXTURE_NAMES[1], "w160", 18, lambda i: 1 if i % 5 else 0)
    cohort = v6.score_cohort({20: root / v6.FIXTURE_NAMES[0], 160: root / v6.FIXTURE_NAMES[1]}, FakeAdapter())
    for w, rel in zip(cohort["windows"], v6.FIXTURE_NAMES):
        w["fixture"] = rel
    decl = {"kb": {"sha256": hashlib.sha256(KB_MINI.read_bytes()).hexdigest()}}
    cohort_path = tmp_path / "cohort.json"
    cohort_path.write_text(json.dumps(cohort))
    out = tmp_path / "ret"
    summary = v6.run_retrieval_step(KB_MINI, cohort_path, out, decl, root=root)
    return {"root": root, "cohort": cohort, "ret": out, "summary": summary, "tmp": tmp_path}


def _providers(ledger, fake_factory):
    clk = Clock()
    bucket = v6.TokenBucket(10, clock=clk, sleep=clk.sleep)
    rng = random.Random(0)
    return {c: v6.PacedProvider(fake_factory(), ledger, bucket, rng=rng, sleep=clk.sleep, clock=clk)
            for c in v6.CELLS}


def test_retrieval_step_no_labels_and_abstention(pipeline):
    gi = json.loads((pipeline["ret"] / "generation-input.json").read_text())
    assert gi["declaration"] == v6.DECL_NAME
    ids = [e["event_id"] for e in gi["events"]]
    assert ids[0].startswith("w020-") and any(i.startswith("w160-") for i in ids)
    text = (pipeline["ret"] / "generation-input.json").read_text()
    assert "attack_cat" not in text and '"label"' not in text
    s = pipeline["summary"]
    assert set(s["abstained"]) == {"R9", "R10"} and isinstance(s["abstain_discordant"], list)


def test_cohort_validation(pipeline):
    v6.validate_cohort(pipeline["cohort"], {})
    bad = dict(pipeline["cohort"], declaration="llm/lab/confirmation.v5.json")
    with pytest.raises(ValueError):
        v6.validate_cohort(bad, {})
    used = json.loads(json.dumps(pipeline["cohort"]))
    used["windows"][1]["window"] = 178
    with pytest.raises(ValueError):
        v6.validate_cohort(used, {})


def test_end_to_end_four_cells_analyze_and_audit(pipeline):
    raw = pipeline["tmp"] / "raw"
    kb = json.loads(KB_MINI.read_text())
    ledger = v6.Ledger(raw / "ledger.json")
    gi = pipeline["ret"] / "generation-input.json"
    run = v6.run_generation(gi, kb, raw, _providers(ledger, lambda: Fake(fail_every=7)), ledger)
    assert run["complete"] and run["stopped"] is None
    calls = {c: run["cells"][c]["calls"] for c in v6.CELLS}
    assert len(set(calls.values())) == 1 and calls["A0"] > 0
    timeline = [json.loads(x) for x in (raw / "timeline.jsonl").read_text().splitlines()]
    assert {t["cell"] for t in timeline} == set(v6.CELLS)
    assert any(t["code"] == "ERR_LLM_HTTP_503" for t in timeline)
    # thứ tự ô trong một event đúng cell_order
    first = timeline[0]["event_id"]
    seen = []
    for t in timeline:
        if t["event_id"] == first and t["cell"] not in seen:
            seen.append(t["cell"])
    assert seen == v6.cell_order(first)
    fin = v6.analyze(gi, pipeline["ret"] / "retrieval-events.jsonl", raw, pipeline["cohort"],
                     root=pipeline["root"], resamples=200, run_meta=run)
    assert fin["complete"] and fin["decision"]["status"] == "decided"
    assert fin["decision"]["winner_cell"] in v6.CELLS
    assert fin["axis2"]["a2_cell"] == ("A2R10" if fin["r_win"] == "R10" else "A2R9")
    assert set(fin["holm"]) == {"axis1", "axis2"}
    assert fin["cells"]["A0"]["safety_violations"] == 0 and fin["cells"]["A0"]["critical_attempts"] > 0
    tax = fin["error_taxonomy"]
    assert tax["A0|all"]["attempts"] >= calls["A0"] and "final" in tax["A0|all"]
    assert fin["abstention_sensitivity"]["axis1"]["discordant_events"] == 0
    from llm.lab import claim_audit
    _, gen_events, ids, _, labels, _ = v6.load_inputs(gi, pipeline["ret"] / "retrieval-events.jsonl",
                                                      pipeline["cohort"], pipeline["root"])
    rows = cf.event_rows(cf.load_run(raw / "A0"), gen_events, gen.load_quantiles())
    chosen = cf.audit_select(ids, rows, labels, n_tp=3, n_fp=2)
    sub = pipeline["tmp"] / "keys" / "subset"
    cf.write_subset_run(raw / "A0", chosen["TP"] + chosen["FP_benign"], sub)
    manifest = claim_audit.sample([("x", sub, None)], pipeline["tmp"] / "sheets", pipeline["tmp"] / "keys")
    assert manifest["sample_total"] > 0
    sheet = (pipeline["tmp"] / "sheets" / "sheet.csv").read_text(encoding="utf-8-sig")
    assert "w020-" not in sheet and "w160-" not in sheet


def test_circuit_breaker_stops_before_scoring(pipeline, monkeypatch):
    monkeypatch.setattr(v6, "BREAKER_EVENTS", 2)
    raw = pipeline["tmp"] / "raw-429"
    kb = json.loads(KB_MINI.read_text())
    ledger = v6.Ledger(raw / "ledger.json")
    gi = pipeline["ret"] / "generation-input.json"
    run = v6.run_generation(gi, kb, raw, _providers(ledger, lambda: Fake(fail_every=3, code="ERR_LLM_HTTP_429")),
                            ledger, breaker=v6.Breaker(events=2))
    assert not run["complete"] and run["stopped"]["reason"] == "circuit_breaker_429"
    fin = v6.analyze(gi, pipeline["ret"] / "retrieval-events.jsonl", raw, pipeline["cohort"],
                     root=pipeline["root"], resamples=50, run_meta=run)
    assert fin["decision"]["status"] == "not_run" and fin["decision"]["winner_arm"] == "A0"
    assert "axis1" not in fin


def test_budget_stop_marks_incomplete(pipeline):
    raw = pipeline["tmp"] / "raw-budget"
    kb = json.loads(KB_MINI.read_text())
    ledger = v6.Ledger(raw / "ledger.json", budget=0.0, reserve=0.01)
    run = v6.run_generation(pipeline["ret"] / "generation-input.json", kb, raw, _providers(ledger, Fake), ledger)
    assert not run["complete"] and run["stopped"]["reason"] == "BudgetStop"
    rep = json.loads((raw / "A0" / "report.json").read_text())
    assert rep["confirmation"]["complete"] is False


def test_v5_pool_only_same_config():
    assert v6.v5_pool_arm("A0") == "A0" and v6.v5_pool_arm("A1") == "A1"
    assert v6.v5_pool_arm("A2R9") == "A2" and v6.v5_pool_arm("A2R10") is None
