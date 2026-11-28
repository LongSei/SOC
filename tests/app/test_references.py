"""Trang tài liệu tham chiếu cho source_references của BriefResult."""
from llm.retrieval import Retriever


def test_every_retrieval_source_id_resolves_to_anchor(client):
    for passage in Retriever().passages:
        name, anchor = passage.source_id.split("#", 1)
        res = client.get(f"/api/v1/references/{name}")
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/html")
        assert f'<section id="{anchor}">' in res.text


def test_unknown_reference_returns_404_page(client):
    res = client.get("/api/v1/references/playbooks/network_anomaly_triage.md")
    assert res.status_code == 404
    assert "Không tìm thấy tài liệu" in res.text


def test_reference_rejects_path_traversal(client):
    for name in ("../README.md", "..%2F..%2FAGENTS.md", "%2Fetc%2Fpasswd", "development.md/../../prompt.py"):
        res = client.get(f"/api/v1/references/{name}")
        assert res.status_code == 404
        assert "SOC Copilot shared agent" not in res.text


def test_reference_content_is_escaped(client):
    res = client.get("/api/v1/references/development.md")
    assert "<script" not in res.text.lower()
