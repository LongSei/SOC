import sys
import json
import pandas as pd
from pathlib import Path
from sklearn.metrics import confusion_matrix, average_precision_score

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from ml.adapter import PredictionAdapter
from data.load_dataset import load_split

def evaluate_test():
    print("=== DANH GIA CHINH THUC TREN TEST SET (UNSW-NB15 v2) ===")
    data_dir = ROOT_DIR / "data" / "processed" / "unsw-dataset-v2"
    
    # 1. Nap feature qua load_split (with_labels=False)
    X_test, _, ids_test = load_split(data_dir, "test", with_labels=False)
    
    # 2. Nap nhan ground truth danh riêng cho Evaluator
    truth_path = data_dir / "test_ground_truth.csv"
    truth = pd.read_csv(truth_path, keep_default_na=False)
    if not truth.record_id.equals(ids_test.record_id):
        raise ValueError("Target IDs align error")
    y_test = truth.label

    print(f"[Info] Test shape: {X_test.shape}, Label distribution: {dict(y_test.value_counts())}")

    # 3. Khoi tao PredictionAdapter voi Model Bundle
    adapter = PredictionAdapter()
    print(f"[Info] Loaded Adapter Version: {adapter.model_version}, Threshold: {adapter.threshold}")
    
    # 4. Thuc hien du doan
    probs = adapter.predict_proba_df(X_test)
    preds = adapter.predict_df(X_test)

    # 5. Tinh toan chi so danh gia Evaluator
    tn, fp, fn, tp = confusion_matrix(y_test, preds).ravel()
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
    f2 = (5 * precision * recall) / (4 * precision + recall) if (precision + recall) > 0 else 0.0
    ap_score = float(average_precision_score(y_test, probs))

    metrics = {
        "dataset": "unsw-dataset-v2 (Test Set - 205,942 rows)",
        "model_version": adapter.model_version,
        "selected_threshold": adapter.threshold,
        "recall": round(recall, 4),
        "f2_score": round(f2, 4),
        "precision": round(precision, 4),
        "fpr": round(fpr, 4),
        "average_precision": round(ap_score, 4),
        "confusion_matrix": {
            "TP": int(tp),
            "FP": int(fp),
            "TN": int(tn),
            "FN": int(fn)
        }
    }

    print("\n=== KET QUA TEST SET CHINH THUC ===")
    print(json.dumps(metrics, indent=2))

if __name__ == "__main__":
    evaluate_test()