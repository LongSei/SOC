from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import numpy as np

from ml.adapter import PredictionAdapter
from ml.schema import feature_schema_sha256

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPLAY = ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl"


def measure_inference(adapter, events, repeats=100):
    if not events or isinstance(repeats, bool) or not isinstance(repeats, int) or repeats < 1:
        raise ValueError("Expected events and a positive integer repeat count")

    def predict(event):
        result = adapter.predict(event)
        score = result.get("score")
        label = result.get("binary_prediction")

        valid_score = (
            isinstance(score, (int, float))
            and not isinstance(score, bool)
            and math.isfinite(score)
            and 0 <= score <= 1
        )
        if (
            result.get("status") != "success"
            or result.get("error_code") is not None
            or label not in {0, 1}
            or not valid_score
            or any(result.get(k) != event[k] for k in ("run_id", "event_id"))
        ):
            raise RuntimeError("Serving failed; no successful latency report is produced")

        return result

    predict(events[0])  # Warmup phải thành công.
    latencies = []

    for index in range(repeats):
        event = events[index % len(events)]
        started = time.perf_counter()
        predict(event)
        latencies.append((time.perf_counter() - started) * 1000)

    return {
        "measured_events": repeats,
        "successful_events": repeats,
        "failed_events": 0,
        "distinct_fixture_events": min(repeats, len(events)),
        "warmup_events": 1,
        "mean_ms": float(np.mean(latencies)),
        "p50_ms": float(np.percentile(latencies, 50)),
        "p95_ms": float(np.percentile(latencies, 95)),
        "max_ms": float(max(latencies)),
        "method": "sequential wall-clock adapter.predict",
        "measurement_scope": "Python model adapter only; excludes HTTP, storage and LLM",
        "latency_target_ms": None,
        "target_status": "not_assessed",
        "machine": platform.machine(),
        "platform": platform.platform(),
    }


def package_version(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return "not-installed"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, default=DEFAULT_REPLAY)
    parser.add_argument("--bundle-dir", type=Path, default=None)
    parser.add_argument("--threshold-override", type=float, default=None)
    parser.add_argument("--require-43-features", action="store_true")
    parser.add_argument("--repeats", type=int, default=100)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.output.exists():
        parser.error("Output exists; choose a new path")
    if not args.replay.is_file():
        parser.error(f"Replay file not found: {args.replay}")
    if args.bundle_dir is not None and not args.bundle_dir.is_dir():
        parser.error(f"Bundle directory not found: {args.bundle_dir}")

    try:
        events = [
            json.loads(line)
            for line in args.replay.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if not events:
            raise ValueError("Replay file contains no events")

        adapter = PredictionAdapter(
            bundle_dir=args.bundle_dir,
            threshold_override=args.threshold_override,
        )

        event_count = len(adapter.event_feature_columns)
        model_count = len(adapter.model_feature_columns)

        if args.require_43_features and (event_count != 43 or model_count != 43):
            raise ValueError(
                f"Expected 43 event/model features, got {event_count}/{model_count}"
            )

        for index, event in enumerate(events):
            if not isinstance(event, dict):
                raise ValueError(f"Replay event {index} is not a JSON object")

        report = measure_inference(adapter, events, repeats=args.repeats)

        manifest_path = adapter.bundle_dir / "manifest.json"
        manifest_hash = (
            hashlib.sha256(manifest_path.read_bytes()).hexdigest()
            if manifest_path.is_file() else None
        )

        artifact_hashes = {}
        for name in (
            "model.joblib", "preprocessor.joblib",
            "metadata.json", "manifest.json",
        ):
            artifact = adapter.bundle_dir / name
            if artifact.is_file():
                artifact_hashes[name] = hashlib.sha256(
                    artifact.read_bytes()
                ).hexdigest()

        report.update({
            "milestone": "v0.3.0-B",
            "measurement_type": "development_serving_microbenchmark",
            "model_version": adapter.model_version,
            "preprocessing_version": adapter.preprocessing_version,
            "event_schema_version": adapter.event_schema_version,
            "feature_schema_version": adapter.feature_schema_version,
            "event_feature_count": event_count,
            "model_feature_count": model_count,
            "feature_schema_sha256": feature_schema_sha256(
                adapter.event_feature_columns,
                adapter.model_feature_columns,
            ),
            "score_type": adapter.score_type,
            "threshold": adapter.threshold,
            "threshold_source": adapter.threshold_source,
            "replay_path": str(args.replay),
            "replay_sha256": hashlib.sha256(args.replay.read_bytes()).hexdigest(),
            "bundle_path": str(adapter.bundle_dir),
            "bundle_manifest_sha256": manifest_hash,
            "bundle_artifact_sha256": artifact_hashes,
            "environment": {
                "python": platform.python_version(),
                "numpy": package_version("numpy"),
                "pandas": package_version("pandas"),
                "scikit-learn": package_version("scikit-learn"),
                "joblib": package_version("joblib"),
            },
        })

        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))

    except Exception as exc:
        parser.exit(1, f"[ERROR] {type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    main()
