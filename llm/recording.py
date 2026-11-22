"""Opt-in lưu candidate local để debug; không lưu payload, key hoặc lỗi provider."""
import hashlib
import json
from pathlib import Path


class RecordingGenerator:
    def __init__(self, generator, directory):
        self.generator = generator
        self.model_version = generator.model_version
        self.directory = Path(directory).resolve()
        artifacts = (Path(__file__).resolve().parents[1] / "artifacts").resolve()
        if not self.directory.is_relative_to(artifacts):
            raise ValueError("Responses must stay in ignored local artifacts")
        self.directory.mkdir(parents=True, exist_ok=False)
        self.calls = 0

    def generate(self, payload):
        self.calls += 1
        # Reserve a file before consuming API quota. Failed calls leave empty files.
        path = self.directory / f"{self.calls:04d}.json"
        with path.open("x", encoding="utf-8") as target:
            raw = self.generator.generate(payload)
            target.write(json.dumps(dict(model=self.model_version,
                                        payload_sha256=hashlib.sha256(payload.encode()).hexdigest(),
                                        raw_response=raw), ensure_ascii=False))
        return raw
