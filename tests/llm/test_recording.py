import json
from pathlib import Path
import uuid

import pytest

from llm.recording import RecordingGenerator


def test_recording_is_opt_in_local_and_contains_no_payload(tmp_path):
    class Fake:
        model_version="test-only"
        def generate(self, payload):return '{"candidate":"test"}'
    with pytest.raises(ValueError,match="artifacts"):
        RecordingGenerator(Fake(),tmp_path/"outside")
    path=Path("artifacts/test-runs") / ("recording-"+uuid.uuid4().hex)
    recorder=RecordingGenerator(Fake(),path)
    try:
        assert recorder.generate("private-evidence") == '{"candidate":"test"}'
        data=json.loads((path/"0001.json").read_text(encoding="utf-8"))
        assert data["model"]=="test-only" and len(data["payload_sha256"])==64
        assert "private-evidence" not in (path/"0001.json").read_text(encoding="utf-8")
        with pytest.raises(FileExistsError):RecordingGenerator(Fake(),path)
    finally:
        (path/"0001.json").unlink()
        path.rmdir()
