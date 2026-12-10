"""Tích hợp nhỏ: monitor_follow đọc traffic của backend thật chạy trong process qua HTTP (uvicorn, khóa tạm).

Backend dùng DB bộ nhớ và adapter ML mock của tests/app; chỉ kiểm đường đọc (auth, phân trang, con trỏ, file
trạng thái), không kiểm số liệu drift (đã có ở tests/evaluation/test_monitor_follow.py).
"""
import contextlib
import io
import json
import socket
import threading
import time

import uvicorn

from evaluation import monitor_follow as mf
from evaluation import monitor_status as ms

READER = "reader-follow-it-token-123"
INGEST = "ingest-follow-it-token-123"
RUN = "run-follow-it"


@contextlib.contextmanager
def serve(app):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(500):
            if server.started:
                break
            time.sleep(0.01)
        assert server.started
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)
        sock.close()


def ingest(client, sample_event, n, start=0):
    for i in range(start, start + n):
        body = {**sample_event, "run_id": RUN, "event_id": f"evt-it-{i:03d}"}
        r = client.post("/api/v1/events", json=body, headers={"Authorization": f"Bearer {INGEST}"})
        assert r.status_code in (200, 201), r.text


def follow(base, token_file, output):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = mf.main(["--base-url", base, "--run-id", RUN, "--token-file", str(token_file), "--every", "5",
                        "--output", str(output), "--once", "--commit", "it"])
    return code, out.getvalue(), err.getvalue()


def test_follow_reads_live_backend_with_reader_token(client, sample_event, override_settings, tmp_path):
    override_settings(auth_mode="keys", api_key="", ingest_api_key="", worker_api_key="",
                      auth_tokens=f"reader:r:{READER},ingest:i:{INGEST}")
    output = tmp_path / "monitor-status.json"
    token_file = tmp_path / "reader.token"
    token_file.write_text(READER + "\n", encoding="utf-8")
    ingest(client, sample_event, 5)
    with serve(client.app) as base:
        code, out, err = follow(base, token_file, output)
        assert code == 0, err
        doc = json.loads(output.read_text(encoding="utf-8"))
        ms.validate_status(doc)
        assert (doc["run_id"], doc["events_seen"], doc["reference_ready"], doc["degraded"]) == (RUN, 5, False, None)
        assert all(not c["available"] for c in doc["channels"].values())

        ingest(client, sample_event, 3, start=5)
        ingest(client, sample_event, 1, start=0)  # gửi lại trùng: backend không tạo dòng mới
        code, out, err = follow(base, token_file, output)
        assert code == 0, err
        assert json.loads(out.strip())["fed"] == 3
        assert json.loads(output.read_text(encoding="utf-8"))["events_seen"] == 8

        before = output.read_bytes()
        for token, expected in (("wrong-token-not-registered-1", "401"), (INGEST, "403")):
            token_file.write_text(token + "\n", encoding="utf-8")
            code, out, err = follow(base, token_file, output)
            assert code == 2 and expected in err
            assert token not in out + err
        assert output.read_bytes() == before


def test_follow_dev_open_backend(client, sample_event, override_settings, tmp_path):
    override_settings(auth_mode="dev-open")
    output = tmp_path / "monitor-status.json"
    token_file = tmp_path / "reader.token"
    token_file.write_text("dev-open-placeholder-token\n", encoding="utf-8")
    for i in range(4):
        r = client.post("/api/v1/events", json={**sample_event, "run_id": RUN, "event_id": f"evt-dev-{i}"})
        assert r.status_code in (200, 201), r.text
    with serve(client.app) as base:
        code, _, err = follow(base, token_file, output)
    assert code == 0, err
    assert json.loads(output.read_text(encoding="utf-8"))["events_seen"] == 4
