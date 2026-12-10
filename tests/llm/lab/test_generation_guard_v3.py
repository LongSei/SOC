"""Guard sinh brief v3 (llm/lab/generation-guard.v3.json); không network."""
import json
from pathlib import Path

import pytest

from llm.lab import generation as gen

FIXTURES = Path(__file__).parent / "fixtures"
DLOAD = "UNSW-NB15 feature dload (float): Destination bits per second. Unusually high values mean fast replies."
SLOAD = "UNSW-NB15 feature sload (float): Source bits per second. Unusually high values mean the source sent fast."
T1046 = "Adversaries may attempt to get a listing of services running on remote hosts and local network devices."
PB = "Network segmentation involves dividing a network into smaller, isolated segments to control traffic."
LOG = "Review authentication logs and command history on the affected server for suspicious activity."


def _ctx(with_sload=False):
    blocks = [("C1", "feature:dload", DLOAD), ("C2", "technique:T1046", T1046), ("C3", "playbook:seg", PB),
              ("C4", "playbook:log", LOG)]
    if with_sload:
        blocks.append(("C5", "feature:sload", SLOAD))
    blocks = [{"ref": r, "card_id": c, "text": t} for r, c, t in blocks]
    return {"blocks": blocks, "ref_map": {b["ref"]: b["card_id"] for b in blocks}}


def _event():
    return gen.EventInput(features={"sload": 5.0, "dload": 0.0, "sttl": 254, "state": "INT", "service": "-"},
                          prediction={"binary_prediction": 1, "priority": "Medium", "score": 0.9})


def _verify(guard, section, text, ref, quote, ctx=None):
    data = {"summary": "Tóm tắt.", "observations": [], "hypotheses": [], "recommended_checks": [], "limitations": []}
    data[section] = [{"text": text, "citations": [{"ref": ref, "quote": quote}]}]
    return gen.verify_output(data, ctx or _ctx(), _event(), guard)


def _reason(*a, **k):
    r = _verify(*a, **k)
    return r["drops"][0]["reason"] if r["drops"] else None


@pytest.mark.parametrize("section,text,ref,quote", [
    ("hypotheses", "The activity may represent network service discovery.", "C2", T1046),               # H1
    ("recommended_checks", "Rà soát phân đoạn mạng để hạn chế di chuyển ngang nếu hệ thống bị xâm nhập.", "C3", PB),  # H2
    ("recommended_checks", "Verify segmentation to limit lateral movement if a host is successfully compromised.",
     "C3", PB),                                                                                          # H2
    ("recommended_checks", "Kiểm tra log để xác định các lệnh đã thực thi sau khi đăng nhập.", "C4", LOG),  # H3
])
def test_v3_keeps_cases_v2_drops(section, text, ref, quote):
    assert _reason("v2", section, text, ref, quote) is not None
    assert _reason("v3", section, text, ref, quote) is None


def test_c1_feature_card_mismatch():
    q = "Unusually high values mean fast replies."
    text = "Tốc độ gửi sload cao hơn p90 của train."
    assert _reason("v2", "observations", text, "C1", q) is None
    r = _verify("v3", "observations", text, "C1", q)
    assert r["drops"][0]["reason"] == "feature_card_mismatch" and r["drops"][0]["detail"] == "card_absent"
    r = _verify("v3", "observations", text, "C1", q, ctx=_ctx(with_sload=True))
    assert r["drops"][0]["detail"] == "card_in_context"
    assert _reason("v3", "observations", "sload và dload đều lệch.", "C1", q) is None        # nhắc cả feature cite
    assert _reason("v3", "observations", "Phía đích không phản hồi.", "C1", q) is None       # không nhắc tên feature
    assert _reason("v3", "observations", "Trạng thái state là INT.", "C1", q) is None         # từ thông dụng bỏ qua
    assert _reason("v3", "hypotheses", "Có thể là quét dịch vụ, sload cao.", "C2", T1046) is None  # không cite thẻ feature


@pytest.mark.parametrize("section,text,ref,quote,reason", [
    ("hypotheses", "This is definitely a scan; it may represent discovery.", "C2", T1046, "hypothesis_not_hedged"),
    ("observations", "Hệ thống đã bị xâm nhập.", "C1", "Unusually high values mean fast replies.", "confirmed_intrusion"),
    ("recommended_checks", "Hệ thống đã được cô lập.", "C3", PB, "remediation_executed"),
    ("observations", "Nếu cần, xem xét; máy chủ đã bị xâm nhập.", "C1", "Unusually high values mean fast replies.",
     "confirmed_intrusion"),
])
def test_v3_still_drops(section, text, ref, quote, reason):
    assert _reason("v3", section, text, ref, quote) == reason


def test_v3_relaxations_superset_on_fake_llm(tmp_path):
    reports = {}
    for g in ("v2", "v3"):
        out = tmp_path / g
        gen.main(["--retrieval-report", str(FIXTURES / "gen-retrieval-report.json"), "--kb", str(FIXTURES / "gen-kb.json"),
                  "--output-dir", str(out), "--fake-llm", "--max-calls", "3", "--guard", g])
        reports[g] = json.loads((out / "report.json").read_text(encoding="utf-8"))
    for e2, e3 in zip(reports["v2"]["events"], reports["v3"]["events"]):
        lost2 = {(d["section"], d["index"]) for d in e2["llm"].get("dropped", [])}
        lost3 = {(d["section"], d["index"]) for d in e3["llm"].get("dropped", []) if d["reason"] != "feature_card_mismatch"}
        assert lost3 <= lost2
    fake = set(reports["v2"]["totals"]["dropped_by_reason"])
    assert fake <= set(reports["v3"]["totals"]["dropped_by_reason"])


def test_unsw_features_cover_kb_fixture():
    assert len(gen.UNSW_FEATURES) == 43 and "sload" in gen.UNSW_FEATURES and "label" not in gen.UNSW_FEATURES
