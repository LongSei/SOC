import os
import sys
import json
import hashlib
import platform
import subprocess
from datetime import datetime, timezone

import sklearn
import pandas as pd
import numpy as np
import joblib

def get_git_commit() -> str:
    """Lấy Git commit SHA hiện tại. Trả về 'unknown' nếu không dùng Git."""
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], stderr=subprocess.DEVNULL).decode('utf-8').strip()
    except Exception:
        return "unknown"

def get_tree_status() -> str:
    """Kiểm tra working tree có bị sửa đổi (dirty) hay không."""
    try:
        status = subprocess.check_output(['git', 'status', '--porcelain'], stderr=subprocess.DEVNULL).decode('utf-8')
        return "dirty" if status.strip() else "clean"
    except Exception:
        return "unknown"

def calculate_file_hash(filepath: str) -> str:
    """Tính SHA-256 của một file. Trả về 'not_found' nếu file không tồn tại."""
    if not os.path.exists(filepath):
        return "not_found"
    sha256_hash = hashlib.sha256()
    with open(filepath, "rb") as f:
        for byte_block in iter(lambda: f.read(4096), b""):
            sha256_hash.update(byte_block)
    return sha256_hash.hexdigest()

def generate_training_receipt(
    model_version: str, 
    output_dir: str, 
    dataset_info: dict, 
    config_info: dict, 
    eval_info: dict
) -> dict:
    """Tạo và lưu Training Receipt."""
    
    receipt = {
        "model_identification": {
            "model_name": "SOC_Prediction_Component_B",
            "model_version": model_version,
            "training_timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "model_type": config_info.get("model_type", "unknown"),
            "artifacts": {}
        },
        "dataset_provenance": dataset_info,
        "environment": {
            "python_version": sys.version.split(" ")[0],
            "os_platform": platform.platform(),
            "scikit_learn_version": sklearn.__version__,
            "pandas_version": pd.__version__,
            "numpy_version": np.__version__,
            "joblib_version": joblib.__version__
        },
        "training_configuration": {
            "git_commit": get_git_commit(),
            "working_tree_status": get_tree_status(),
            "random_seed": config_info.get("random_seed", "not_recorded"),
            "hyperparameters": config_info.get("hyperparameters", {}),
            "class_weighting": config_info.get("class_weighting", "none")
        },
        "evaluation_provenance": eval_info
    }

    # Quét hash của các artifact sau khi đã lưu xuống đĩa
    artifact_files = ["model.joblib", "preprocessor.joblib", "metadata.json"]
    for filename in artifact_files:
        filepath = os.path.join(output_dir, filename)
        receipt["model_identification"]["artifacts"][filename] = {
            "sha256": calculate_file_hash(filepath)
        }

    receipt_path = os.path.join(output_dir, "training_receipt.json")
    with open(receipt_path, "w", encoding="utf-8") as f:
        json.dump(receipt, f, indent=2)
        
    return receipt