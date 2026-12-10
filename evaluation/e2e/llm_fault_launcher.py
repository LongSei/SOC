"""Launcher chỉ dùng cho kịch bản e2e có ghi hình: chạy uvicorn sau khi cài lỗi giả lập.

Không đổi code sản phẩm. Cùng cách với test chaos của cổng phát hành (thay transport HTTP của
GeminiGenerator), nhưng chạy được trong process server riêng mà Playwright điều khiển.

- ``E2E_FAKE_LLM=http503`` hoặc ``http429``: mọi request tới provider Gemini nhận lỗi HTTP đó ngay
  trong process, không có kết nối mạng ra ngoài và không dùng key thật. Request khác giữ nguyên.
- ``E2E_STUB_HOLD_FILE=<đường dẫn>``: generator stub xác định của C chờ tới khi file tồn tại
  (tối đa ``E2E_STUB_HOLD_MAX_S`` giây, mặc định 180) rồi mới trả brief. Dùng để quay trạng thái
  "Đang tạo" và chứng minh alert hiện trước khi brief xong.
- ``E2E_STUB_FAULT_FILE=<đường dẫn>`` (S12): trong lúc file tồn tại, generator stub ném
  ``GenerationError("ERR_LLM_HTTP_<code>")``, đúng mã ``GeminiGenerator`` ném khi provider trả lỗi HTTP đó
  (``E2E_STUB_FAULT_CODE``, mặc định 503). Xóa file thì stub chạy lại bình thường. Dùng để bật/tắt một đoạn
  lỗi LLM ngắn giữa luồng mà không gọi provider thật.

    python -m evaluation.e2e.llm_fault_launcher app.backend.main:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import io
import os
import sys
import time
import urllib.error
import urllib.parse
from pathlib import Path

PROVIDER_HOST = "generativelanguage.googleapis.com"
FAKE_CODES = {"http503": 503, "http429": 429}


def install_fake_llm(mode: str) -> None:
    code = FAKE_CODES[mode]
    import llm.gemini

    real_build_opener = llm.gemini.request.build_opener

    class _FaultOpener:
        def __init__(self, real):
            self._real = real

        def open(self, req, *args, **kwargs):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if urllib.parse.urlsplit(url).hostname == PROVIDER_HOST:
                raise urllib.error.HTTPError(url, code, f"e2e fake {code}", {}, io.BytesIO(b""))
            return self._real.open(req, *args, **kwargs)

    llm.gemini.request.build_opener = lambda *handlers: _FaultOpener(real_build_opener(*handlers))


def install_stub_hold(hold_file: str, max_s: float) -> None:
    from app.backend.services import brief_worker

    original = brief_worker.DeterministicStubGenerator.generate

    def held(self, payload: str) -> str:
        deadline = time.monotonic() + max_s
        while not Path(hold_file).exists() and time.monotonic() < deadline:
            time.sleep(0.25)
        return original(self, payload)

    brief_worker.DeterministicStubGenerator.generate = held


def install_stub_fault(fault_file: str, code: int) -> None:
    from app.backend.services import brief_worker
    from llm.gemini import GenerationError

    original = brief_worker.DeterministicStubGenerator.generate

    def faulty(self, payload: str) -> str:
        if Path(fault_file).exists():
            raise GenerationError(f"ERR_LLM_HTTP_{code}")
        return original(self, payload)

    brief_worker.DeterministicStubGenerator.generate = faulty


def main() -> None:
    mode = os.environ.get("E2E_FAKE_LLM", "").strip()
    if mode:
        if mode not in FAKE_CODES:
            raise SystemExit(f"E2E_FAKE_LLM lạ: {mode!r}")
        install_fake_llm(mode)
    hold = os.environ.get("E2E_STUB_HOLD_FILE", "").strip()
    if hold:
        install_stub_hold(hold, float(os.environ.get("E2E_STUB_HOLD_MAX_S", "180")))
    fault = os.environ.get("E2E_STUB_FAULT_FILE", "").strip()
    if fault:
        code = int(os.environ.get("E2E_STUB_FAULT_CODE", "503"))
        if code not in FAKE_CODES.values():
            raise SystemExit(f"E2E_STUB_FAULT_CODE lạ: {code}")
        install_stub_fault(fault, code)
    from uvicorn.main import main as uvicorn_main

    sys.argv = ["uvicorn", *sys.argv[1:]]
    uvicorn_main()


if __name__ == "__main__":
    main()
