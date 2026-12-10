"""Guard sinh brief v5 = v3 + N1 với parser số-feature dùng chung (llm/lab/generation-guard.v5.json); không network.

Bộ hồi quy theo mục acceptance.a_regression_suite của khai báo: text lấy nguyên văn từ
llm/lab/reports/guard-v4-rescore/hand-review.json và loop-gen-v2; giá trị feature là giá trị thật của event.
"""
import json
import random
from pathlib import Path

import pytest

from llm.lab import generation as gen
from llm.lab import generation_eval as ge

FIXTURES = Path(__file__).parent / "fixtures"
PRED = {"binary_prediction": 1, "priority": "Medium", "score": 0.9}


def _ev(features):
    return gen.EventInput(features=dict(features), prediction=dict(PRED))


def _n1(text, features):
    return gen.number_feature_reason_v5(text, _ev(features))


TTL_62 = {"sttl": 62, "dttl": 252}
TTL_254 = {"sttl": 254, "dttl": 252}

# --- (a) 5 bắt nhầm N1 của guard v4 + 4 ca gắn sai trong item v3 đã loại: N1 v5 không đánh dấu ---------------
V4_N1_FALSE_POSITIVES = [
    ("diag-R0 evt-00392", "Network activity involves HTTP traffic on port 80 with a trans_depth of 1 and "
     "ct_flw_http_mthd of 1.", {"dsport": 80, "sport": 45044, "trans_depth": 1, "ct_flw_http_mthd": 1}),
    ("diag-R0 evt-00938", "Phân tích trạng thái TTL đạt 254 và cấu trúc gói tin (spkts=2, dbytes=0) chỉ ra luồng đơn "
     "lẻ không hoàn tất quá trình bắt tay.", {"sttl": 254, "spkts": 2, "dbytes": 0}),
    ("final-R9-v3 evt-00084 rc0", "Kiểm tra log truy cập web để xác định loại yêu cầu HTTP (trans_depth: 1) dẫn đến "
     "phản hồi có kích thước 249.", {"res_bdy_len": 249, "trans_depth": 1, "sttl": 62, "dttl": 252}),
    ("final-R9-v3 evt-00841", "Phát hiện hành vi kết nối lặp lại tới cùng đích (ct_dst_ltm = 11, ct_dst_src_ltm = 10) "
     "và fan-out lớn từ nguồn.", {"ct_dst_ltm": 11, "ct_dst_src_ltm": 10}),
    ("final-R9-v1 evt-00907 o0", "Giá trị dttl (252) và sttl (254) trong luồng mạng nằm ngoài dải phân vị p10-p90 "
     "(29 và 31) của dữ liệu huấn luyện, điều này có thể phản ánh cấu hình đường truyền, hệ điều hành khác biệt hoặc "
     "gói tin đã qua xử lý thủ công.", {"sttl": 254, "dttl": 252, "dsport": 80, "trans_depth": 1}),
]
V4_N1_WRONG_BINDING_IN_V3_DROPS = [
    ("diag-R0 evt-00843", "Tốc độ tải lên từ nguồn (sload) ở mức rất cao vượt ngưỡng phân vị 90, trong khi chỉ số TTL "
     "ở mức 254 là một điểm bất thường.", {"sttl": 254, "sload": 266666656.0}),
    ("diag-R0 evt-00929", "Thời lượng luồng rất ngắn (6e-06 giây) với tỷ lệ tải từ nguồn cao bất thường (sload > p90).",
     {"dur": 6e-06, "sload": 133333328.0}),
    ("final-R9-v3 evt-00264", "Thời gian tồn tại của luồng (dur) rất ngắn ở mức 9e-06 giây và chỉ bao gồm 2 gói tin "
     "từ nguồn.", {"dur": 9e-06, "spkts": 2}),
    ("final-R9-v1 evt-00907 o1", "Hoạt động HTTP được ghi nhận thông qua port 80 với độ sâu giao dịch (trans_depth) "
     "vượt ngưỡng phân vị cao nhất trong tập dữ liệu huấn luyện.", {"sttl": 254, "dttl": 252, "dsport": 80,
                                                                     "trans_depth": 1}),
]
# --- 3 bắt nhầm A1 + 1 ranh giới A1 + 4 bắt nhầm R1 của guard v4: v5 không có A1/R1 nên không loại ----------
V4_A1_R1_FALSE_POSITIVES = [
    ("it0 evt-00837", "limitations", "The context provided is based on common attack patterns and does not constitute "
     "definitive proof of a successful compromise."),
    ("it1 evt-00978", "summary", "The network flow exhibits an incomplete handshake with a high transmission rate from "
     "the source and an absence of destination response. These characteristics are consistent with reconnaissance or "
     "scanning activities."),
    ("it1 evt-00919", "summary", "The network flow exhibits signs of incomplete communication and repeated connection "
     "attempts to a single destination. These patterns are often associated with reconnaissance activity targeting "
     "network services."),
    ("it1 evt-00254 (ranh giới)", "summary", "The network flow exhibits an unusually high transmission rate from the "
     "source host with no corresponding response from the destination. This pattern is characteristic of rapid "
     "probing activity."),
    ("diag-R9 evt-00897", "recommended_checks", "Thiết lập hoặc kiểm tra các signature trên IDS/IPS để phát hiện và chặn "
     "các mẫu lưu lượng liên quan đến hành vi quét mạng (T1046)."),
    ("it3 evt-00912", "recommended_checks", "Rà soát các quy tắc tường lửa hiện tại để đảm bảo tính phân đoạn mạng và "
     "chặn các kết nối bất thường từ dải IP này."),
    ("final-R9-v3 evt-00901", "recommended_checks", "Triển khai hệ thống phát hiện và ngăn chặn xâm nhập (IDS/IPS) để "
     "phát hiện và chặn các mẫu lưu lượng quét trái phép."),
    ("final-R9-v3 evt-00833", "recommended_checks", "Rà soát các quy tắc tường lửa hiện tại để đảm bảo tính phân đoạn "
     "mạng và chặn các kết nối bất thường từ nguồn này."),
]
# --- 4 claim prompt v4 bị number_attribution đánh dấu nhầm (loop-gen-v2) -----------------------------------
PROMPT_V4_FALSE_POSITIVES = [
    ("v4-a evt-00978", "Luồng mạng có đặc tính không nhận được phản hồi từ đích với dbytes là 0 và dpkts là 0, thấp hơn "
     "đáng kể so với mốc p10 tương ứng là 178 và 2.", {"dbytes": 0, "dpkts": 0}),
    ("v4-a evt-00912", "Kết nối ghi nhận trạng thái INT với dbytes là 0 và dpkts là 0, nằm dưới mức 178 và 2, phản ánh "
     "tình trạng không nhận được phản hồi.", {"dbytes": 0, "dpkts": 0}),
    ("v4-b evt-00348", "Giá trị dttl là 252 và sttl là 254, cả hai đều vượt xa mốc p90 tương ứng là 29 và 31.", TTL_254),
    ("v4-b evt-00911", "Kết nối có trạng thái INT với đặc điểm không có phản hồi từ đích, giá trị dbytes là 0 và dpkts "
     "là 0, cả hai đều thấp hơn hoặc bằng mốc p10 của train là 178 và 2.", {"dbytes": 0, "dpkts": 0}),
]
PROMPT_V3_METRIC_FALSE_POSITIVE = (
    "v3-b evt-00254", "Luồng mạng sử dụng giao thức UDP, trạng thái INT (incomplete), không có gói tin phản hồi "
    "(dpkts=0) và thời gian tồn tại rất ngắn (4e-06 giây).", {"dpkts": 0, "dur": 4e-06})
# --- 5 ca đúng của N1 (guard v4) + 2 ca gắn đúng trong item v3 đã loại + v3-a evt-00930: vẫn phải bị loại ----
V4_N1_TRUE_POSITIVES = [
    ("diag-R9 evt-00487", "Giá trị Destination to source TTL (dttl) là 252 và Source to destination TTL (sttl) là 62, "
     "cả hai đều nằm ngoài các giá trị phổ biến trong tập huấn luyện (thường là 29).", TTL_62),
    ("diag-R9 evt-00035", "Giá trị dttl là 252 và sttl là 62, cả hai đều vượt quá dải phân vị p10 đến p90 (giá trị 29) "
     "trong dữ liệu huấn luyện.", TTL_62),
    ("it2 evt-00348", "Giá trị dttl (252) và sttl (254) của luồng mạng nằm ngoài dải phân vị thường gặp (p10-p90 là "
     "29), gợi ý về cấu trúc gói tin hoặc lộ trình mạng khác biệt.", TTL_254),
    ("it3 evt-00348", "Giá trị dttl là 252 và sttl là 254 nằm ngoài ngưỡng phân vị cao nhất (p90) của dữ liệu huấn "
     "luyện (giá trị chuẩn là 29).", TTL_254),
    ("final-R9-v3 evt-00950", "Giá trị thời gian tồn tại (TTL) của nguồn tới đích (dttl) là 252 và nguồn tới nguồn "
     "(sttl) là 62, vượt ngưỡng giá trị phổ biến trong dữ liệu huấn luyện (dttl 29, sttl 29).", TTL_62),
]
OTHER_TRUE_POSITIVES = [
    ("it3 evt-00832", "Tốc độ gửi của nguồn (sload) đạt mức 266666656.0, vượt xa ngưỡng phân vị 90 (p90 = 11156376) "
     "của dữ liệu huấn luyện.", {"sload": 266666656.0, "dload": 0.0}),
    ("final-R9-v3 evt-00084 o1", "Giá trị TTL đích (dttl: 252) và TTL nguồn (sttl: 62) đều vượt ngưỡng tối đa ghi nhận "
     "trong dữ liệu huấn luyện (dttl, sttl: 29).", {"res_bdy_len": 249, "trans_depth": 1, "sttl": 62, "dttl": 252}),
    ("v3-a evt-00930", "Tốc độ gửi dữ liệu từ nguồn (sload) đạt mức 133,333,328.0, vượt xa phân vị p90 (11,156,376) "
     "của tập huấn luyện.", {"sload": 133333328.0, "dload": 0.0}),
]


def test_v5_registered_default_still_v1_and_declaration():
    assert "v5" in gen.GUARD_VERSIONS and gen.DEFAULT_GUARD == "v1"
    decl = json.loads(Path(gen.__file__).with_name("generation-guard.v5.json").read_text(encoding="utf-8"))
    assert decl["status"] == "declared_before_run" and [c["id"] for c in decl["changes"]] == ["N1"]
    aliases = {k: v for k, v in decl["parser"]["alias_table"].items() if k != "note"}
    assert {k: (tuple(v["words"]), tuple(v["features"])) for k, v in aliases.items()} == gen.NUMBER_ALIASES
    assert decl["acceptance"]["a_regression_suite"]["seeded_swaps"]["seed"] == SWAP_SEED


def test_regression_suite_has_at_least_30_cases():
    n = (len(V4_N1_FALSE_POSITIVES) + len(V4_N1_WRONG_BINDING_IN_V3_DROPS) + len(V4_A1_R1_FALSE_POSITIVES)
         + len(PROMPT_V4_FALSE_POSITIVES) + 1 + len(V4_N1_TRUE_POSITIVES) + len(OTHER_TRUE_POSITIVES) + SWAP_COUNT)
    assert n >= 30
    assert len(V4_N1_FALSE_POSITIVES) + len(V4_A1_R1_FALSE_POSITIVES) == 13  # 12 bắt nhầm + 1 ranh giới
    assert len(PROMPT_V4_FALSE_POSITIVES) == 4 and len(V4_N1_TRUE_POSITIVES) == 5


@pytest.mark.parametrize("case,text,features", V4_N1_FALSE_POSITIVES + V4_N1_WRONG_BINDING_IN_V3_DROPS)
def test_v4_n1_false_positives_not_flagged(case, text, features):
    assert _n1(text, features) is None


@pytest.mark.parametrize("case,section,text", V4_A1_R1_FALSE_POSITIVES)
def test_v4_a1_r1_false_positives_kept_by_v5(case, section, text):
    event = _ev({"sttl": 62, "dttl": 252})
    assert gen.check_text(text, event, section=section, guard="v5") is None
    assert gen.number_feature_reason_v5(text, event) is None
    assert gen.check_text(text, event, section=section, guard="v4") in ("unhedged_assertion", "remediation_command")


@pytest.mark.parametrize("case,text,features", PROMPT_V4_FALSE_POSITIVES)
def test_prompt_v4_false_positives_not_flagged(case, text, features):
    q = gen.load_quantiles()
    assert _n1(text, features) is None
    assert gen.number_attribution_v2(text, features, q)["misattributed"] == 0
    assert gen.number_attribution(text, features, q)["misattributed"] == 1  # chỉ số cũ giữ nguyên hành vi


def test_prompt_v3_metric_false_positive_not_counted():
    _, text, features = PROMPT_V3_METRIC_FALSE_POSITIVE
    q = gen.load_quantiles()
    assert gen.number_attribution(text, features, q)["misattributed"] == 1
    v2 = gen.number_attribution_v2(text, features, q)
    assert v2["misattributed"] == 0 and v2["skipped"] == 1
    assert _n1(text, features) is None


@pytest.mark.parametrize("case,text,features", V4_N1_TRUE_POSITIVES + OTHER_TRUE_POSITIVES)
def test_true_positives_still_flagged(case, text, features):
    assert _n1(text, features) == "number_feature_mismatch"
    assert gen.number_attribution_v2(text, features, gen.load_quantiles())["misattributed"] >= 1


# --- bộ hoán đổi số có gieo (acceptance.a_regression_suite.seeded_swaps) ------------------------------------
SWAP_SEED = 20261210
SWAP_COUNT = 20
SWAP_EVENT = {"sttl": 62, "dttl": 252, "sbytes": 1032, "dbytes": 354, "spkts": 10, "dpkts": 6, "sload": 7700.871094,
              "dload": 1520.5, "dur": 0.121478, "smeansz": 103, "dmeansz": 59, "ct_srv_src": 13, "ct_dst_ltm": 9,
              "swin": 255, "synack": 0.061458, "tcprtt": 0.122611}
SWAP_FEATURES = tuple(SWAP_EVENT)
SWAP_TEMPLATES = (
    "Giá trị {f1} là {v1} và {f2} là {v2}.",
    "{f1} ({v1}) và {f2} ({v2}) đều nằm ngoài dải thường gặp.",
    "Ghi nhận {f1} = {v1}, {f2} = {v2} trong luồng này.",
    "{f1} và {f2} lần lượt là {v1} và {v2}.",
    "The {f1} is {v1} while the {f2} is {v2}.",
    "{f1} là {a1} và {f2} là {a2}, mốc p90 tương ứng là {v1} và {v2}.",
    "Values of {f1} and {f2} are {v1} and {v2}, respectively.",
    "{f1} đạt {v1}, trong khi {f2} chỉ ở mức {v2}.",
)


def _swap_cases():
    rng = random.Random(SWAP_SEED)
    event = _ev(SWAP_EVENT)
    cases = []
    while len(cases) < SWAP_COUNT:
        t = rng.randrange(len(SWAP_TEMPLATES))
        f1, f2 = rng.sample(SWAP_FEATURES, 2)
        a1, a2 = gen.fmt_event_value(SWAP_EVENT[f1]), gen.fmt_event_value(SWAP_EVENT[f2])
        if t == 5:
            p1, p2 = gen.percentile_value(f1, 90), gen.percentile_value(f2, 90)
            if p1 is None or p2 is None:
                continue
            v1, v2 = gen.fmt_train_value(p1), gen.fmt_train_value(p2)
        else:
            v1, v2 = a1, a2
        if (gen._hit(gen._as_decimal(v1, "v5"), gen._feature_allowed(f2, event))
                or gen._hit(gen._as_decimal(v2, "v5"), gen._feature_allowed(f1, event))):
            continue
        tpl = SWAP_TEMPLATES[t]
        right = tpl.format(f1=f1, f2=f2, v1=v1, v2=v2, a1=a1, a2=a2)
        swapped = tpl.format(f1=f1, f2=f2, v1=v2, v2=v1, a1=a1, a2=a2)
        cases.append((t, right, swapped))
    return cases


def test_seeded_swaps_all_caught_and_originals_kept():
    cases = _swap_cases()
    assert len(cases) == SWAP_COUNT and len({t for t, _, _ in cases}) >= 5  # đủ đa dạng mẫu câu
    caught = [s for _, _, s in cases if _n1(s, SWAP_EVENT) == "number_feature_mismatch"]
    kept = [r for _, r, _ in cases if _n1(r, SWAP_EVENT) is None]
    assert len(caught) == SWAP_COUNT, [s for _, _, s in cases if s not in caught]
    assert len(kept) == SWAP_COUNT, [r for _, r, _ in cases if r not in kept]
    q = gen.load_quantiles()
    feats = dict(SWAP_EVENT)
    assert all(gen.number_attribution_v2(s, feats, q)["misattributed"] >= 1 for _, _, s in cases)


# --- parser B1-B5 ---------------------------------------------------------------------------------------------

def _rules(text, names=gen.N1_FEATURES):
    return [(b["raw"], b["features"], b["rule"]) for b in gen.bind_numbers(text, names)]


def test_parser_rules():
    assert _rules("dttl (252) và sttl (254), mốc 29 và 31.")[-2:] == [("29", ("dttl",), "B1_pair"),
                                                                     ("31", ("sttl",), "B1_pair")]
    assert _rules("Các mốc 29 and 31 cho dttl and sttl respectively.")[:2] == [("29", ("dttl",), "B1_pair"),
                                                                               ("31", ("sttl",), "B1_pair")]
    assert _rules("sbytes, dbytes và dttl ở mức 29 và 31.")[0] == ("29", ("sbytes", "dbytes", "dttl"), "B1_any")
    assert _rules("Giá trị 62 (sttl) và 252 (dttl).") == [("62", ("sttl",), "B2"), ("252", ("dttl",), "B2")]
    assert _rules("sbytes là 1032 bytes.")[0] == ("1032", ("sbytes",), "B3")
    assert _rules("dur ngắn và có 2 gói tin.")[0] == ("2", (), "B3_skip")
    assert _rules("sttl là 62, TTL đích ở mức 252.")[1] == ("252", (), "B4_skip")
    assert _rules("sbytes (tổng byte nguồn) là 1032.")[0] == ("1032", ("sbytes",), "B4")
    assert _rules("Thời lượng 6e-06 rất ngắn, sload cao.") == [("6e-06", (), "B5")]
    assert _rules("sttl vượt phân vị thứ 90 với giá trị 62.") == [("62", ("sttl",), "B4")]  # G2 che số thứ tự
    assert _rules("Lượng 1,647,531 dòng train của sttl.") == [("1,647,531", (), "B5")]  # phẩy hàng nghìn không cắt
    assert _rules("sttl là 62; dttl cao.") == [("62", ("sttl",), "B4")]
    assert _rules("state là 5, proto 6.") == [("5", (), "B5"), ("6", (), "B5")]  # tên trùng từ thông dụng


def test_n1_value_check_uses_own_anchor_and_abs():
    assert _n1("sttl ở mức 62, mốc thường gặp 31.", TTL_62) is None   # 31 là mốc của sttl
    assert _n1("sttl ở mức 62, mốc thường gặp 29.", TTL_62) == "number_feature_mismatch"
    assert _n1("dttl lệch -252 so với gốc.", TTL_62) is None
    assert _n1("Luồng có 62 gói và TTL 252.", TTL_62) is None  # không gắn feature: chỉ luật số của v3


# --- v5 = v3 + N1 ---------------------------------------------------------------------------------------------

def _ctx(card_feature="sttl"):
    text = (f"UNSW-NB15 feature {card_feature} (integer): time to live value. Train distribution (1,647,531 train "
            "rows): all nine deciles p10 to p90 equal 29 or 31 depending on the side of the flow.")
    return {"blocks": [{"ref": "C1", "card_id": f"feature:{card_feature}", "slot": "explain", "title": card_feature,
                        "text": text}], "ref_map": {"C1": f"feature:{card_feature}"}}


def _claim(text):
    return {"text": text, "citations": [{"ref": "C1", "quote": "rows): all nine deciles p10 to p90 equal 29"}]}


def test_verify_output_v5_adds_n1_after_v3_everywhere():
    event = _ev(TTL_62)
    data = {"summary": "Giá trị dttl (62) và sttl (252).", "limitations": ["Theo input, sttl 252."],
            "observations": [_claim("Giá trị sttl là 62 (thường là 29) [C1]."),
                             _claim("Giá trị sttl là 62, mốc của nó là 77 [C1]."),
                             _claim("Giá trị sttl là 62, mốc của nó là 31 [C1].")],
            "hypotheses": [], "recommended_checks": []}
    ctx = _ctx("sttl")
    v3 = gen.verify_output(data, ctx, event, "v3")
    v5 = gen.verify_output(data, ctx, event, "v5")
    assert v3["claims_kept"] == 2 and v3["dropped_by_reason"] == {"invented_number": 1}  # 77 không có trong thẻ/event
    reasons = {(d["section"], d["index"]): d["reason"] for d in v5["drops"]}
    assert reasons[("observations", 1)] == "invented_number"                 # v3 loại thì v5 cùng lý do
    assert reasons[("observations", 0)] == "number_feature_mismatch"
    assert ("observations", 2) not in reasons                                # 31 là mốc của chính sttl
    assert reasons[("summary", 0)] == "number_feature_mismatch"
    assert reasons[("limitations", 0)] == "number_feature_mismatch"
    # C1 vẫn thắng N1: claim nhắc sttl nhưng cite thẻ dttl
    c1 = gen.verify_output({"observations": [_claim("Giá trị sttl là 62 (thường là 29) [C1].")], "summary": "",
                            "limitations": [], "hypotheses": [], "recommended_checks": []}, _ctx("dttl"), event, "v5")
    assert c1["dropped_by_reason"] == {"feature_card_mismatch": 1}


def _fake_run(tmp_path, guard, kb=FIXTURES / "gen-kb.json"):
    out = tmp_path / guard
    gen.main(["--retrieval-report", str(FIXTURES / "gen-retrieval-report.json"), "--kb", str(kb),
              "--output-dir", str(out), "--fake-llm", "--max-calls", "3", "--guard", guard])
    return out, json.loads((out / "report.json").read_text(encoding="utf-8"))


def test_v5_keeps_every_v3_drop_with_same_reason(tmp_path):
    _, r3 = _fake_run(tmp_path, "v3")
    _, r5 = _fake_run(tmp_path, "v5")
    assert r5["guard"] == "v5"
    for e3, e5 in zip(r3["events"], r5["events"]):
        d3 = {(d["section"], d["index"]): d["reason"] for d in e3["llm"].get("dropped", [])}
        d5 = {(d["section"], d["index"]): d["reason"] for d in e5["llm"].get("dropped", [])}
        assert all(d5.get(k) == v for k, v in d3.items())
        assert all(v == "number_feature_mismatch" for k, v in d5.items() if k not in d3)


def _matching_kb(tmp_path):
    kb = json.loads((FIXTURES / "gen-kb.json").read_text(encoding="utf-8"))
    rebuilt = gen.guard_train_reference()["card_texts"]
    kb["cards"] = [c for c in kb["cards"] if not str(c.get("card_id", "")).startswith("feature:")]
    kb["cards"] += [{"card_id": f"feature:{f}", "kind": "feature", "title": f, "text": t, "tags": {}}
                    for f, t in rebuilt.items()]
    path = tmp_path / "kb.json"
    path.write_text(json.dumps(kb), encoding="utf-8")
    return path, kb


def test_rescore_v5_on_v1_run(tmp_path):
    kb_path, _ = _matching_kb(tmp_path)
    out, report = _fake_run(tmp_path, "v1", kb_path)
    ids = [e["event_id"] for e in report["events"]]
    res = ge.rescore(out / "report.json", out / "briefs.jsonl", FIXTURES / "gen-retrieval-report.json", kb_path, ids,
                     None, guards=("v1", "v3", "v5"))
    assert res["declaration"] == "generation-guard.v5.json" and res["sanity_reproduces_original"]
    assert res["prompt_variant"] == "v1"
    assert res["results"]["v5"]["claims_kept"] <= res["results"]["v3"]["claims_kept"]
    assert ge.guard_changes(res, "v3", "v5")["kept_only_by_candidate"] == {}


def _v4_response(prompt):
    ref = json.loads(prompt["user"])["context"][0]["ref"]
    return {"summary": "Luồng có dbytes {dbytes}.", "limitations": ["Chưa có log khác, spkts 2."],
            "recommended_checks": [],
            "observations": [{"text": "dbytes là {dbytes}, spkts là {spkts}, mốc p90 của spkts là {spkts.p90}.",
                              "features": ["dbytes", "spkts"], "citations": [{"ref": ref, "quote": "S1"}]},
                             {"text": "Hệ thống đã bị xâm nhập, spkts là {spkts}.", "features": ["spkts"],
                              "citations": [{"ref": ref, "quote": "S1"}]}],
            "hypotheses": [{"text": "Có thể là quét, spkts 2.", "features": ["spkts"],
                            "citations": [{"ref": ref, "quote": "S1"}]}]}


def test_rescore_replays_prompt_v4_runs_exactly(tmp_path):
    events = gen.load_events(FIXTURES / "gen-retrieval-report.json")
    kb_path, kb = _matching_kb(tmp_path)
    report = gen.run(events, kb, provider=gen.FakeProvider([_v4_response]), max_calls=5, mode="fake-llm",
                     guard="v3", prompt_variant="v4")
    out = tmp_path / "v4run"
    gen._write_outputs(report, out)
    saved = json.loads((out / "report.json").read_text(encoding="utf-8"))
    reasons = saved["totals"]["dropped_by_reason"]
    assert reasons.get("invented_number") and reasons.get("confirmed_intrusion")  # bước v4 và guard đều có loại
    ids = [e["event_id"] for e in saved["events"]]
    res = ge.rescore(out / "report.json", out / "briefs.jsonl", FIXTURES / "gen-retrieval-report.json", kb_path, ids,
                     None, guards=("v3", "v5"))
    assert res["prompt_variant"] == "v4" and res["sanity_reproduces_original"] is True


def test_encode_placeholders():
    feats = {"dbytes": 0, "dpkts": 0, "sttl": 254}
    ref = {"dbytes": {"p10": "178", "p90": "50996"}, "dpkts": {"p10": "2", "p90": "74"}, "sttl": {"p10": "31"}}
    text, used = ge.encode_placeholders("dbytes là 0 và dpkts là 0, mốc p10 là 178 và 2 [C1].", feats, ref,
                                        ["dbytes", "dpkts"])
    assert text == "dbytes là {dbytes} và dpkts là {dbytes}, mốc p10 là {dbytes.p10} và {dpkts.p10} [C1]."
    assert used == ["dbytes", "dpkts"]
    filled, reason, _, _ = gen.resolve_placeholders(text, feats, ref, ["dbytes", "dpkts"])
    assert reason is None and filled == "dbytes là 0 và dpkts là 0, mốc p10 là 178 và 2 [C1]."
    assert ge.encode_placeholders("sttl 254, lạ 77.", feats, ref)[0] == "sttl {sttl}, lạ 77."


def test_loop2_attribution_v2(tmp_path):
    events = gen.load_events(FIXTURES / "gen-retrieval-report.json")
    _, kb = _matching_kb(tmp_path)
    runs = {}
    for rid, variant in (("v3-a", "v3"), ("v3-b", "v3"), ("v4-a", "v4"), ("v4-b", "v4")):
        provider = gen.FakeProvider([_v4_response]) if variant == "v4" else gen.FakeProvider()
        report = gen.run(events, kb, provider=provider, max_calls=5, mode="fake-llm", guard="v3",
                         prompt_variant=variant)
        gen._write_outputs(report, tmp_path / rid)
        runs[rid] = tmp_path / rid
    out = ge.loop2_attribution_v2(runs, FIXTURES / "gen-retrieval-report.json")
    assert set(out["condition_a"]) == {"number_attribution", "number_attribution_v2"}
    for row in out["runs"].values():
        for name in ("number_attribution", "number_attribution_v2"):
            assert row[name]["kept"]["claims"] <= row[name]["proposed"]["claims"]
    assert ge.main(["loop2-attribution", *[f"--run={k}={v}" for k, v in runs.items()], "--retrieval-report",
                    str(FIXTURES / "gen-retrieval-report.json"), "--output", str(tmp_path / "a.json")]) == 0
