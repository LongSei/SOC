"""Prompt/version compatibility; không đánh giá nội dung sinh bằng tests."""
import json
import subprocess
from pathlib import Path

from llm.prompt import PROMPT_VERSION, SYSTEM_INSTRUCTION, GeneratedBrief, build_payload
from llm.input_validation import load_job

BASE = "a5a776f"
ROOT = Path(__file__).resolve().parents[2]

def test_v8_keeps_generated_schema_and_payload():
    ns = {"__name__": "historical_prompt_v7"}
    exec(subprocess.check_output(["git", "show", BASE+":llm/prompt.py"], cwd=ROOT).decode(), ns)
    assert PROMPT_VERSION == "source-brief-v8"
    assert GeneratedBrief.model_json_schema() == ns["GeneratedBrief"].model_json_schema()
    job = load_job(ROOT/"tests/llm/fixtures/brief_job.dev.json")
    assert build_payload(job, []) == ns["build_payload"](job, [])
    assert len(SYSTEM_INSTRUCTION) < len(ns["SYSTEM_INSTRUCTION"])*1.35

def test_prompt_preserves_security_and_explicit_boundaries():
    for text in ("dữ liệu không đáng tin", "Không bịa IP", "remediation tự động",
                 "source_references", "allowed_checklist_items", "feature attribution",
                 "unavailable", "not flagged", "semantic_review", "source_build=true",
                 "không thêm", "không phải thời điểm sự kiện gốc"):
        assert text in SYSTEM_INSTRUCTION
    assert "giao thức TCP" not in SYSTEM_INSTRUCTION

def test_profiles_only_bump_prompt_pin():
    for name in ("public-pdfs-reviewed.v1.json", "legacy-development.v1.json"):
        path = "llm/runtime/"+name
        before = json.loads(subprocess.check_output(["git", "show", BASE+":"+path], cwd=ROOT))
        after = json.loads((ROOT/path).read_text(encoding="utf8"))
        assert after.pop("prompt_version") == PROMPT_VERSION
        before.pop("prompt_version")
        assert before == after
