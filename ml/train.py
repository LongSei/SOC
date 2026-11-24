import argparse
import os
import sys
import json
import joblib
import numpy as np
import pandas as pd
from pathlib import Path
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import (
    roc_auc_score, precision_score, recall_score,
    confusion_matrix, average_precision_score
)

# Thêm gốc repo vào sys.path
ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from ml.preprocess import Preprocessor
from ml.features import transform_for_model
from data.load_dataset import load_split

def calculate_f2(precision, recall):
    if precision == 0 and recall == 0:
        return 0.0
    return (5 * precision * recall) / (4 * precision + recall)

def train_baseline():
    print("=== BAT DAU HUAN LUYEN MO HINH SOC (Toi uu F2-score) ===")

    data_dir = ROOT_DIR / "data" / "processed" / "unsw-dataset-v2"

    # 1. KIỂM TRA BẮT BUỘC: KHÔNG DÙNG FIXTURE
    if not data_dir.exists():
        raise FileNotFoundError(
            f"[FATAL] Khong tim thay du lieu that tai {data_dir}. "
            "Quy dinh SOC: Khong duoc phep su dung du lieu synthetic de bao cao!"
        )

    print(f"[Info] Nap du lieu Train & Validation that tu {data_dir}...")
    X_train, y_train, _ = load_split(data_dir, "train", with_labels=True)
    X_val, y_val, _ = load_split(data_dir, "validation", with_labels=True)
    drop_cols = ['sjit', 'djit', 'sintpkt', 'dintpkt']
    X_train = X_train.drop(columns=drop_cols, errors='ignore')
    X_val = X_val.drop(columns=drop_cols, errors='ignore')

    print(f"[Info] Train label distribution : {dict(y_train.value_counts())}")
    print(f"[Info] Val label distribution   : {dict(y_val.value_counts())}")

    # 2. Tien xu ly du lieu (Fit CHI TRÊN TRAIN)
    print("[Info] Chay Preprocessor fit-transform tren tap Train...")
    preprocessor = Preprocessor()
    preprocessor.fit(X_train)
    X_train_clean = transform_for_model(preprocessor, X_train)
    X_val_clean = transform_for_model(preprocessor, X_val, X_train_clean.columns)

    # 3. Huan luyen (Sử dụng class_weight='balanced' do mat can bang label)
    print("[Info] Huan luyen HistGradientBoostingClassifier (Baseline)...")
    model = HistGradientBoostingClassifier(
        max_iter=100,
        random_state=42,
        class_weight='balanced'
    )
    model.fit(X_train_clean, y_train)

    # 4. Danh gia & Chon Threshold tren tap Validation
    print("[Info] Quet threshold de toi uu F2-score...")
    val_probs = model.predict_proba(X_val_clean)[:, 1]

    # Tinh Average Precision (PR-AUC) khong phu thuoc threshold
    ap_score = float(average_precision_score(y_val, val_probs))

    best_threshold = 0.5
    best_f2 = 0.0
    best_metrics = {}

    # Quet tu 0.1 den 0.9 voi buoc nhay 0.05
    for threshold in np.arange(0.1, 0.9, 0.05):
        preds = (val_probs >= threshold).astype(int)
        tn, fp, fn, tp = confusion_matrix(y_val, preds).ravel()

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
        f2 = calculate_f2(precision, recall)

        if not best_metrics or f2 > best_f2:
            best_f2 = f2
            best_threshold = float(threshold)
            best_metrics = {
                "threshold": round(best_threshold, 2),
                "recall": round(recall, 4),
                "f2_score": round(best_f2, 4),
                "precision": round(precision, 4),
                "fpr": round(fpr, 4),
                "average_precision": round(ap_score, 4),
                "confusion_matrix": {"TP": int(tp), "FP": int(fp), "TN": int(tn), "FN": int(fn)}
            }

    print(f"\n[Ket qua toi uu tren Validation] Nguong chon: {best_threshold:.2f}")
    print(json.dumps(best_metrics, indent=2))

    # 5. Dong goi Model Bundle
    bundle_dir = ROOT_DIR / "ml" / "bundle"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, bundle_dir / "model.joblib")
    joblib.dump(preprocessor, bundle_dir / "preprocessor.joblib")

    with open(bundle_dir / "metadata.json", "w", encoding="utf-8") as f:
        json.dump({
            "model_version": "v0.2.0_f2_optimized",
            "algorithm": "HistGradientBoostingClassifier",
            "threshold": best_threshold,
            "metrics": best_metrics
        }, f, indent=2)
    print(f"[Success] Da xuat Model Bundle tai: {bundle_dir}")
     # Giả định: Đã train xong, lưu model.joblib, preprocessor.joblib và metadata.json vào bundle_dir
    from ml.provenance import generate_training_receipt, calculate_file_hash

    # 1. Thu thập thông tin Dataset
    dataset_info = {
        "dataset_name": "UNSW-NB15 v2",
        "train_split_size": len(X_train),
        "features_count": X_train.shape[1],
        "positive_class": "Attack (Label 1)",
        "dataset_hash": calculate_file_hash(str(data_dir / "split_manifest.json")),
        "dataset_hash_scope": "split_manifest.json; the training receipt does not claim a raw dataset hash",
    }

    # 2. Thu thập cấu hình
    config_info = {
        "model_type": type(model).__name__,
        "random_seed": 42, # Ghi nhận seed thật sự được dùng trong script
        "hyperparameters": model.get_params() if hasattr(model, "get_params") else {},
        "class_weighting": "balanced"
    }

    # 3. Thu thập Evaluation
    eval_info = {
        "validation_split": "validation",
        "threshold_method": "f2_optimization",
        "selected_threshold": best_threshold,
        "metrics": best_metrics,
        "threshold_selection_status": "legacy_f2_selection; not DEC04-approved",
    }

    # 4. Sinh Training Receipt
    receipt = generate_training_receipt(
        model_version="v0.2.0_f2_optimized",
        output_dir=bundle_dir,
        dataset_info=dataset_info,
        config_info=config_info,
        eval_info=eval_info
    )
    print("[INFO] Đã tạo Training Receipt tại ml/bundle/training_receipt.json")
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Legacy single-baseline trainer (disabled for v0.2.0-B)."
    )
    parser.parse_args()
    parser.error(
        "This legacy entrypoint is disabled because it overwrites ml/bundle and uses an unapproved F2 rule. "
        "Use `python -m ml.train_compare` for paired v0.2.0-B experiments."
    )
