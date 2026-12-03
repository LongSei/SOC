"""Opt-in lưu candidate local để debug; không lưu payload, key hoặc lỗi provider."""
import hashlib
import json
import threading
from pathlib import Path

from llm.generation import ContextWrapper, generate_with_context


class RecordingGenerator(ContextWrapper):
    def __init__(self, generator, directory):
        self.generator = generator
        self.model_version = generator.model_version
        self.directory = Path(directory).resolve()
        artifacts = (Path(__file__).resolve().parents[1] / "artifacts").resolve()
        if not self.directory.is_relative_to(artifacts):
            raise ValueError("Responses must stay in ignored local artifacts")
        self.directory.mkdir(parents=True, exist_ok=False)
        self.calls = 0
        self._local = threading.local()

    def generate(self, payload):
        return self.generate_with_context(payload)

    def generate_with_context(self, payload, *, budget_tracker=None, remaining_seconds=None):
        self._reset_metrics()
        self.calls += 1
        # Reserve a file before consuming API quota. Failed calls leave empty files.
        path = self.directory / f"{self.calls:04d}.json"
        with path.open("x", encoding="utf-8") as target:
            try:
                raw = generate_with_context(self.generator, payload, budget_tracker=budget_tracker,
                                            remaining_seconds=remaining_seconds)
            finally:
                self._copy_metrics()
            target.write(json.dumps(dict(model=self.model_version,
                                        payload_sha256=hashlib.sha256(payload.encode()).hexdigest(),
                                        raw_response=raw), ensure_ascii=False))
        return raw
