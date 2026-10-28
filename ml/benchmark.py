"""Microbenchmark serving trên fixture development; lỗi không được tính thành công."""
import argparse
import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path
import platform
import time

import numpy as np

from ml.adapter import PredictionAdapter

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPLAY = ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl"


def measure_inference(adapter, events, repeats=100):
    if not events or isinstance(repeats, bool) or not isinstance(repeats, int) or repeats < 1:
        raise ValueError("Expected events and a positive integer repeat count")

    def predict(event):
        result = adapter.predict(event)
        score, label = result.get("score"), result.get("binary_prediction")
        if (result.get("status") != "success" or result.get("error_code") is not None
                or label not in {0, 1} or score is None or not math.isfinite(score) or not 0 <= score <= 1
                or any(result.get(k) != event[k] for k in ["run_id", "event_id"])):
            raise RuntimeError("Serving failed; no successful latency report is produced")
        return result

    predict(events[0])  # warmup cũng phải thành công
    latencies = []
    for index in range(repeats):
        event = events[index % len(events)]
        started = time.perf_counter()
        predict(event)
        latencies.append((time.perf_counter() - started) * 1000)
    return {"measured_events": repeats, "successful_events": repeats, "failed_events": 0,
            "distinct_fixture_events": min(repeats, len(events)), "warmup_events": 1,
            "mean_ms": float(np.mean(latencies)), "p50_ms": float(np.percentile(latencies, 50)),
            "p95_ms": float(np.percentile(latencies, 95)), "max_ms": max(latencies),
            "method": "sequential wall-clock adapter.predict; excludes HTTP/store/LLM",
            "latency_target_ms": None, "target_status": "not_assessed",
            "machine": platform.machine(), "platform": platform.platform()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, default=DEFAULT_REPLAY)
    parser.add_argument("--repeats", type=int, default=100)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output exists; choose a new path")
    events = [json.loads(line) for line in args.replay.read_text().splitlines()]
    adapter = PredictionAdapter()
    result = measure_inference(adapter, events, args.repeats)
    result.update(model_version=adapter.model_version, preprocessing_version=adapter.preprocessing_version,
                  threshold=adapter.threshold, replay_sha256=hashlib.sha256(args.replay.read_bytes()).hexdigest(),
                  bundle_sha256={name: hashlib.sha256((adapter.bundle_dir / name).read_bytes()).hexdigest()
                                 for name in ["model.joblib", "preprocessor.joblib", "metadata.json"]},
                  environment={"python": platform.python_version(), **{p: version(p) for p in
                               ["numpy", "pandas", "scikit-learn", "joblib", "scipy"]}})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
