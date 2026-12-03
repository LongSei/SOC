import hashlib
import json

EXPECTED_FEATURE_COUNT = 43
FORBIDDEN_FEATURES = {
    "srcip", "dstip", "stime", "ltime", "label", "attack_cat"
}


def validate_feature_columns(columns):
    if not isinstance(columns, list):
        raise ValueError("split_manifest.feature_columns must be a list")
    if len(columns) != EXPECTED_FEATURE_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_FEATURE_COUNT} canonical features, got {len(columns)}"
        )
    if len(columns) != len(set(columns)):
        raise ValueError("Canonical feature list contains duplicate columns")

    forbidden = sorted(set(columns) & FORBIDDEN_FEATURES)
    if forbidden:
        raise ValueError("Forbidden model features: " + ", ".join(forbidden))

    if any(not isinstance(name, str) or not name.strip() for name in columns):
        raise ValueError("Canonical feature names must be non-empty strings")

    return list(columns)


def feature_schema_version(dataset_version, feature_count=EXPECTED_FEATURE_COUNT):
    return f"unsw-nb15-v{dataset_version}-{feature_count}f"


def feature_schema_sha256(event_features, model_features):
    payload = json.dumps(
        {
            "event_features": list(event_features),
            "model_features": list(model_features),
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
