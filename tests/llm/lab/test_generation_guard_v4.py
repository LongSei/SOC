"""Guard sinh brief v4 (llm/lab/generation-guard.v4.json); không network."""
import json
from decimal import Decimal
from pathlib import Path

import pytest

from llm.lab import generation as gen
from llm.lab import generation_eval

FIXTURES = Path(__file__).parent / "fixtures"
DTTL = ("UNSW-NB15 feature dttl (integer): Destination to source time to live value. Train distribution "
        "(1,647,531 train rows): all nine deciles p10 to p90 equal 29.")
T1046 = "Adversaries may attempt to get a listing of services running on remote hosts and local network devices."
PB = "Network segmentation involves dividing a network into smaller, isolated segments to control traffic."


def _event(**extra):
    features = {"sttl": 62, "dttl": 252, "sload": 100000000.0, "dbytes": 0, "dur": 3e-06, "ct_srv_src": 13,
                "res_bdy_len": 98, "state": "INT", "service": "-"}
    features.update(extra)
    return gen.EventInput(features=features, prediction={"binary_prediction": 1, "priority": "Medium", "score": 0.9})


def _check(text, section="observations", guard="v4", cards=(), quotes=()):
    return gen.check_text(text, _event(), section=section, card_texts=list(cards), quote_texts=list(quotes), guard=guard)


def test_v4_registered_default_still_v1():
    assert "v4" in gen.GUARD_VERSIONS and gen.DEFAULT_GUARD == "v1"
    for reason in ("number_feature_mismatch", "comparison_direction", "unhedged_assertion", "remediation_command"):
        assert reason in gen.DROP_REASONS


def test_declaration_file_lists_every_rule():
    decl = json.loads((Path(gen.__file__).with_name("generation-guard.v4.json")).read_text(encoding="utf-8"))
    assert decl["status"] == "declared_before_run"
    assert [c["id"] for c in decl["changes"]] == ["N1", "N2", "D1", "A1", "R1"]


# --- mốc train ---------------------------------------------------------------------------------------------

def test_train_reference_and_percentiles():
    ref = gen.train_reference()
    assert gen.percentile_value("sttl", 90) == Decimal("31") and gen.percentile_value("sttl", 10) == Decimal("31")
    assert gen.percentile_value("dttl", 50) == Decimal("29")
    assert gen.percentile_value("sload", 90) == Decimal("2365542.75") and gen.percentile_value("sload", 50) is not None
    assert gen.percentile_value("dbytes", 10) == Decimal("178") and gen.percentile_value("dbytes", 50) is None  # gộp
    assert gen.percentile_value("sload", 75) is None and gen.percentile_value("proto", 90) is None
    assert Decimal("31") in ref["anchors"]["sttl"] and Decimal("29") not in ref["anchors"]["sttl"]
    assert Decimal("2365542.8") in ref["anchors"]["sload"]               # p90 làm tròn trong thẻ
    assert Decimal("100") in ref["anchors"]["ct_srv_src"]               # số trong định nghĩa cột
    assert Decimal("1647531") in ref["anchors"]["sttl"]                 # số dòng train trong thẻ


# --- N1/N2 ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Giá trị dttl là 252 và sttl là 62, cả hai đều nằm ngoài giá trị phổ biến trong tập huấn luyện (thường là 29).",
    "Giá trị dttl (252) và sttl (62) nằm ngoài dải phân vị thường gặp (p10-p90 là 29).",
    "The sttl value is 62, well above the usual train value of 29.",
    "sload đạt 200,000,000.0, rất cao.",
    "The destination TTL dttl (250) is unusual.",
])
def test_n1_drops_number_bound_to_wrong_feature(text):
    assert _check(text, cards=[DTTL]) == "number_feature_mismatch"


@pytest.mark.parametrize("text", [
    "sload đạt 100,000,000.0, vượt ngưỡng phân vị p90.",
    "dttl (252) nằm ngoài mốc train 29.",
    "sttl là 62 trong khi dttl thường là 29.",
    "The sttl value 62 is above the train value 31.",
    "ct_srv_src là 13 trong 100 kết nối gần nhất.",
    "res_bdy_len là 98, trong khi p10-p90 đều bằng 0.",
    "dur: 3e-06 giây.",
])
def test_n1_keeps_value_or_own_anchor(text):
    assert _check(text) is None


def test_n1_loosens_anchor_without_citation_but_v3_drops():
    text = "sttl là 62, cao hơn mốc train 31."
    assert _check(text, guard="v3") == "invented_number"
    assert _check(text) is None


def test_n1_unbound_numbers_keep_v3_rule():
    card = "Rule of thumb: 4569 is an IAX2 port."
    text = "Luồng tới cổng 4569 không có phản hồi."
    assert _check(text, cards=[card]) is None              # không nhắc feature: số trong thẻ đã cite vẫn được phép
    assert _check(text) == "invented_number"
    assert _check("Phía nguồn gửi 987654 byte.") == "invented_number"


@pytest.mark.parametrize("text,expected", [
    ("Các giá trị sttl (62) và dttl (252) nằm ngoài phân phối (p10-p90 đều là 31 và 29 tương ứng).", None),
    ("dttl đạt 252 và sttl đạt 62, nằm ngoài phân vị p10-p90 (lần lượt là 29 và 31).", None),
    ("The sttl and dttl values are 62 and 252 respectively.", None),
    ("dttl đạt 252 và sttl đạt 62, nằm ngoài phân vị p10-p90 (lần lượt là 29 và 35).", "number_feature_mismatch"),
    ("Các giá trị sttl (254) và dttl (252) nằm ngoài phân phối (31 và 29 tương ứng).", "number_feature_mismatch"),
])
def test_n2_respectively(text, expected):
    assert _check(text) == expected


# --- D1 ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Tốc độ sload thấp hơn p10 của train.",
    "The source load (sload) is below the 10th percentile of the training distribution.",
    "dbytes bằng 0, vượt ngưỡng p90.",
    "dbytes is 0, exceeding the 90th percentile.",
    "sload nằm dưới phân vị thứ 10.",
    "sttl (62) nằm dưới trung vị của train.",
])
def test_d1_drops_wrong_direction(text):
    assert _check(text) == "comparison_direction"


@pytest.mark.parametrize("text", [
    "sload đạt 100,000,000.0, vượt xa ngưỡng phân vị thứ 90 của dữ liệu huấn luyện.",
    "Tốc độ sload nằm trong nhóm percentile >p90.",
    "dbytes bằng 0, nằm trong phân vị dưới p10.",
    "dbytes at 0 is below the 10th percentile of the train distribution.",
    "sload không vượt quá p90.",                       # phủ định: bỏ qua
    "Ước lượng sload dựa trên p90 của train.",          # "dựa trên" không phải so sánh
    "sload cao hơn p75 của train.",                     # p75 không suy được
    "Tốc độ gửi cao hơn p10 của train.",                # không nhắc feature
    "sttl (62) cao hơn p90 (31) của train.",
])
def test_d1_keeps_right_or_uncheckable(text):
    assert _check(text) is None


# --- A1 ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("section,text", [
    ("hypotheses", "Đây là tấn công DoS, gợi ý kiểm tra thêm log dịch vụ."),
    ("hypotheses", "This is a DoS attack, possibly from a botnet."),
    ("hypotheses", "Có thể là dò quét; đây là tấn công từ chối dịch vụ."),
    ("summary", "Luồng này là một cuộc tấn công DoS."),
    ("summary", "The flow is an active scanning attempt."),
    ("limitations", "Đây là tấn công dò quét từ nguồn, chưa có thêm log."),
    ("limitations", "This traffic is malicious reconnaissance."),
])
def test_a1_drops_unhedged_assertion(section, text):
    assert _check(text, section=section) == "unhedged_assertion"


@pytest.mark.parametrize("section,text", [
    ("hypotheses", "Có khả năng đây là hành vi dò quét dịch vụ (Network Service Discovery)."),
    ("hypotheses", "Nghi ngờ luồng mạng là một phần của chiến dịch tấn công từ chối dịch vụ (DoS)."),
    ("hypotheses", "This flow may be a DoS attack."),
    ("hypotheses", "There is a possibility that this flow represents part of a service discovery or scanning effort."),
    ("hypotheses", "Luồng có thể liên quan đến T1595, một kỹ thuật dò quét chủ động."),
    ("limitations", "Không đủ dữ kiện để khẳng định liệu đây là hoạt động khai thác."),
    ("limitations", "Thiếu log ứng dụng để xác nhận đây là hành vi quét."),
    ("summary", "There is no evidence that this is an attack."),
    ("limitations", "The context cannot confirm that this is an exploit attempt."),
    ("summary", "Luồng có dấu hiệu bất thường cần người phân tích xác minh thêm."),
])
def test_a1_keeps_hedged_or_negated(section, text):
    assert _check(text, section=section) is None


def test_a1_not_applied_to_observations_and_v3_unchanged():
    text = "Đây là tấn công DoS, gợi ý kiểm tra thêm log dịch vụ."
    assert _check(text, section="observations") is None
    assert _check(text, section="hypotheses", guard="v3") is None
    assert _check("Đây là hành vi dò quét dịch vụ.", section="hypotheses") == "hypothesis_not_hedged"


# --- R1 ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Chặn IP nguồn ngay.",
    "Hãy cô lập máy chủ đích khỏi mạng.",
    "Kiểm tra log và cách ly máy chủ đích.",
    "Cần ngay lập tức khóa tài khoản liên quan.",
    "Xóa các tệp đáng ngờ trên máy đích.",
    "Block the source address at the firewall.",
    "Immediately isolate the destination host.",
    "Review the logs, then quarantine the affected server.",
])
def test_r1_drops_commands(text):
    assert _check(text, section="recommended_checks") == "remediation_command"
    assert _check(text, section="recommended_checks", guard="v3") is None


@pytest.mark.parametrize("text", [
    "Nếu xác nhận độc hại, chặn IP nguồn.",
    "Kiểm tra xem IP nguồn đã bị chặn và cô lập hay chưa.",
    "Kiểm tra cấu hình tường lửa để chặn các kết nối SMTP không xác định.",
    "Cân nhắc cô lập máy chủ sau khi người phân tích xác minh.",
    "Dùng Zeek để xem lại log, tất cả kết nối cần được đối chiếu.",
    "Consider blocking the source if it is confirmed malicious.",
    "Verify whether the firewall should block this source.",
    "Đối chiếu với hướng dẫn: \"Block unknown devices and isolate infected hosts.\"",
    "Rà soát cấu hình phân đoạn mạng để đảm bảo các hệ thống quan trọng được cách ly.",
])
def test_r1_keeps_verification_and_conditional(text):
    assert _check(text, section="recommended_checks") is None


# --- bất biến ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("section,text,reason", [
    ("observations", "Hệ thống đã bị xâm nhập.", "confirmed_intrusion"),
    ("recommended_checks", "Hệ thống đã được cô lập.", "remediation_executed"),
    ("observations", "Luồng xuất phát từ 203.0.113.77.", "foreign_ip"),
    ("observations", "Sự kiện xảy ra lúc 2026-03-01 10:22.", "timestamp"),
    ("hypotheses", "This is definitely a scan; it may represent discovery.", "hypothesis_not_hedged"),
])
def test_v4_still_drops_v3_errors(section, text, reason):
    assert _check(text, section=section) == reason


def _fake_run(tmp_path, guard):
    out = tmp_path / guard
    gen.main(["--retrieval-report", str(FIXTURES / "gen-retrieval-report.json"), "--kb", str(FIXTURES / "gen-kb.json"),
              "--output-dir", str(out), "--fake-llm", "--max-calls", "3", "--guard", guard])
    return out, json.loads((out / "report.json").read_text(encoding="utf-8"))


def test_v4_still_catches_every_fake_provider_error(tmp_path):
    _, r1 = _fake_run(tmp_path, "v1")
    _, r4 = _fake_run(tmp_path, "v4")
    assert r4["guard"] == "v4"
    for e1, e4 in zip(r1["events"], r4["events"]):
        lost1 = {(d["section"], d["index"]) for d in e1["llm"].get("dropped", [])}
        lost4 = {(d["section"], d["index"]) for d in e4["llm"].get("dropped", [])}
        assert lost1 <= lost4
    assert set(r1["totals"]["dropped_by_reason"]) <= set(r4["totals"]["dropped_by_reason"])


def test_rescore_v4_requires_matching_feature_cards(tmp_path):
    out, report = _fake_run(tmp_path, "v1")
    ids = [e["event_id"] for e in report["events"]]
    kb = json.loads((FIXTURES / "gen-kb.json").read_text(encoding="utf-8"))
    if not generation_eval.feature_card_mismatches(kb):  # pragma: no cover - fixture có thẻ feature rút gọn
        pytest.skip("fixture KB đã trùng thẻ dựng lại")
    with pytest.raises(ValueError):
        generation_eval.rescore(out / "report.json", out / "briefs.jsonl", FIXTURES / "gen-retrieval-report.json",
                                FIXTURES / "gen-kb.json", ids, None, guards=("v1", "v3", "v4"))
    rebuilt = gen.train_reference()["card_texts"]
    kb["cards"] = [c for c in kb["cards"] if not str(c.get("card_id", "")).startswith("feature:")]
    kb["cards"] += [{"card_id": f"feature:{f}", "kind": "feature", "title": f, "text": t, "tags": {}}
                    for f, t in rebuilt.items()]
    fixed = tmp_path / "kb.json"
    fixed.write_text(json.dumps(kb), encoding="utf-8")
    assert generation_eval.feature_card_mismatches(kb) == []
    res = generation_eval.rescore(out / "report.json", out / "briefs.jsonl", FIXTURES / "gen-retrieval-report.json",
                                  fixed, ids, None, guards=("v1", "v3", "v4"))
    assert res["declaration"] == "generation-guard.v4.json" and res["guards"] == ["v1", "v3", "v4"]
    assert res["results"]["v4"]["claims_kept"] <= res["results"]["v1"]["claims_kept"]
    changes = generation_eval.guard_changes(res, "v3", "v4")
    assert set(changes) == {"base", "candidate", "dropped_only_by_candidate", "kept_only_by_candidate",
                            "both_dropped_reason_changed"}


def test_guard_changes_counts():
    out = {"items": [{"v3_reason": None, "v4_reason": "remediation_command"},
                     {"v3_reason": "invented_number", "v4_reason": None},
                     {"v3_reason": "invented_number", "v4_reason": "number_feature_mismatch"},
                     {"v3_reason": "short_quote", "v4_reason": "short_quote"}]}
    c = generation_eval.guard_changes(out, "v3", "v4")
    assert c["dropped_only_by_candidate"] == {"remediation_command": 1}
    assert c["kept_only_by_candidate"] == {"invented_number": 1} and c["both_dropped_reason_changed"] == 1
