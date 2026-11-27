"""Harness và bằng chứng v0.1.0-D; chỉ mock, không gọi nhà cung cấp LLM."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]
MODEL_VERSION = "mock-v0.1.0-d"


def create_mock_worker():
    from llm.gemini import GenerationError
    from llm.retrieval import Retriever
    from llm.worker import BriefWorker

    class MockGenerator:
        model_version = MODEL_VERSION

        def __init__(self, fail):
            self.fail = fail

        def generate(self, payload):
            if self.fail:
                raise GenerationError("ERR_LLM_TIMEOUT_INJECTED")
            step = json.loads(payload)["allowed_checklist_items"][0]
            return json.dumps({
                "summary": "Brief mock dùng để kiểm tích hợp, chưa gọi LLM thật.",
                "checklist": [step],
                "uncertainty": "Dữ liệu và corpus development; chưa có kết luận điều tra.",
                "source_references": [step.rsplit("[", 1)[1].rstrip("]")],
            }, ensure_ascii=False)

    class MockWorker:
        def process(self, job):
            # Chọn lỗi ở adapter bằng ID, không đưa fault flag vào features/prompt.
            return BriefWorker(Retriever(), MockGenerator(
                job.event_id.endswith("-failure")
            )).process(job)

    return MockWorker()


def stored_rows(database, table, run_id, event_id):
    if table not in {"predictions", "brief_jobs"}:
        raise ValueError("Bảng không được phép đọc.")
    with sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(
            f"SELECT * FROM {table} WHERE run_id=? AND event_id=?", (run_id, event_id)
        )]


def verify(url, database, output_dir):
    import httpx

    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=False)
    run_id = "v010-d-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    report = {
        "task_id": "v0.1.0-D", "run_id": run_id,
        "code_commit_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "working_tree": subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip(),
        "python": platform.python_version(), "modes": {"ml": "mock C", "generator": "mock", "retrieval": "development"},
        "dependencies": {name: version(name) for name in ("fastapi", "httpx", "pydantic", "uvicorn", "PyYAML")},
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in (
            "llm/mock_acceptance.py", "llm/demo.py", "llm/worker.py", "llm/retrieval.py",
            "app/ui/brief/IncidentBrief.tsx", "app/backend/models/contracts.py",
            "app/backend/repositories/db.py",
        )},
        "cases": [], "independent_review": "pending", "release_acceptance": False,
    }
    with httpx.Client(base_url=url, trust_env=False, timeout=20) as client:
        for mode in ("success", "failure"):
            # Canonical no-label Event fixture; valid under the integrated C schema.
            source = ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl"
            fixture = next(json.loads(line) for line in source.read_text().splitlines()
                           if json.loads(line)["event_id"] == "evt-0013")
            event = {**fixture, "run_id": run_id, "event_id": "mock-brief-" + mode}
            response = client.post("/api/v1/events", json=event)
            response.raise_for_status()
            before = response.json()
            jobs = stored_rows(database, "brief_jobs", run_id, event["event_id"])
            if len(jobs) != 1:
                raise RuntimeError("Cần đúng một job đã lưu bởi C.")
            job = jobs[0]
            prediction_before = stored_rows(database, "predictions", run_id, event["event_id"])
            pending_brief = client.get(f"/api/v1/alerts/{before['alert_id']}/brief")
            processed = client.post(f"/demo/jobs/{job['job_id']}/process")
            processed.raise_for_status()
            after_response = client.get(f"/api/v1/alerts/{before['alert_id']}")
            after_response.raise_for_status()
            after = after_response.json()
            brief_response = client.get(f"/api/v1/alerts/{before['alert_id']}/brief")
            brief_response.raise_for_status()
            brief = brief_response.json()
            prediction_after = stored_rows(database, "predictions", run_id, event["event_id"])
            expected_ids = {"job_id": job["job_id"], "run_id": run_id,
                            "event_id": event["event_id"], "alert_id": before["alert_id"]}
            checks = {
                "all_four_ids_match": all(job[k] == brief[k] == v for k, v in expected_ids.items()),
                "alert_saved_before_brief": before["brief_status"] == "pending" and pending_brief.status_code == 404,
                "prediction_unchanged": len(prediction_before) == 1 and prediction_before == prediction_after,
                "job_prediction_matches_store": len(prediction_before) == 1 and all(
                    prediction_before[0][k] == value for k, value in json.loads(job["prediction_json"]).items()),
                "job_priority_matches_alert": job["priority"] == before["priority"] == after["priority"],
                "score_priority_case_unchanged": all(before[k] == after[k] for k in ("score", "priority", "case_status", "policy_version")),
                "alert_still_readable": after["alert_id"] == before["alert_id"],
                "expected_brief_status": brief["status"] == mode and after["brief_status"] == ("ready" if mode == "success" else "failed"),
                "mock_provenance": brief["model_version"] == MODEL_VERSION,
                "callback_accepted": processed.json()["callback_status"] == 200,
                "expected_error": brief["error_code"] == ("ERR_LLM_TIMEOUT_INJECTED" if mode == "failure" else None),
                "failed_brief_has_no_checklist": mode != "failure" or brief["checklist"] == [],
            }
            report["cases"].append({"case": mode, "ids": expected_ids, "checks": checks,
                                    "alert_before": before, "alert_after": after,
                                    "prediction_before": prediction_before, "prediction_after": prediction_after,
                                    "brief": brief, "fault_injection": mode == "failure"})
    report["all_checks_passed"] = all(all(case["checks"].values()) for case in report["cases"])
    (target / "api-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"run_id": run_id, "all_checks_passed": report["all_checks_passed"], "output": str(target)}, ensure_ascii=False))
    if not report["all_checks_passed"]:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--database", required=True, type=Path)
    serve.add_argument("--port", type=int, default=30120)
    check = sub.add_parser("verify")
    check.add_argument("--database", required=True, type=Path)
    check.add_argument("--url", default="http://127.0.0.1:30120")
    check.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "verify":
        verify(args.url, args.database, args.output_dir)
        return
    database = args.database.resolve()
    if (ROOT / "artifacts").resolve() not in database.parents or database.exists():
        parser.error("Dùng database MỚI trong artifacts/; không ghi đè lần kiểm cũ.")
    # Chỉ cấu hình tiến trình harness loopback riêng, không sửa config/source C.
    os.environ["DATABASE_URL"] = "sqlite:///" + database.as_posix()
    os.environ["SOC_AUTH_MODE"] = "dev-open"  # loopback-only deterministic acceptance harness
    os.environ["SOC_ML_ADAPTER"] = "mock"
    os.environ["SOC_POLICY_MODE"] = "mock-score-bands"
    os.environ["SOC_BRIEF_WORKER"] = "mock"
    os.environ["D_RETRIEVAL_CONFIG"] = str(ROOT / "llm/runtime/legacy-development.v1.json")
    os.environ["SOC_AUTO_DISPATCH_BRIEF"] = "true"
    os.environ["SOC_MODEL_VERSION"] = "v0.1.0-baseline-mock"
    os.environ["SOC_INGEST_API_KEY"] = ""
    os.environ["SOC_API_KEY"] = ""
    from llm.demo import create_demo_app
    import uvicorn
    uvicorn.run(create_demo_app(create_mock_worker()), host="127.0.0.1", port=args.port, workers=1)


if __name__ == "__main__":
    main()
