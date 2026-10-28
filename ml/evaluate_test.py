import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import json
import joblib
import pandas as pd
from sklearn.metrics import recall_score, precision_score, fbeta_score, confusion_matrix, average_precision_score
from data.load_dataset import load_split

def evaluate_soc_metrics():
    bundle_dir = ROOT_DIR / 'ml' / 'bundle'
    model = joblib.load(bundle_dir / 'model.joblib')
    prep = joblib.load(bundle_dir / 'preprocessor.joblib')
    with open(bundle_dir / 'metadata.json', encoding='utf-8') as f:
        meta = json.load(f)
    
    threshold = meta.get('threshold', 0.85)
    
    # 1. Load Validation set (Cho phép lấy nhãn hợp lệ để đánh giá và chọn threshold)
    X_val, y_val, _ = load_split('data/processed/unsw-dataset-v2', 'validation', with_labels=True)
    
    # Drop 4 features không có ở runtime
    drop_cols = ['sjit', 'djit', 'sintpkt', 'dintpkt']
    X_val = X_val.drop(columns=drop_cols, errors='ignore')
    
    X_clean = prep.transform(X_val)
    for col in X_clean.select_dtypes(include=['object', 'category']).columns:
        X_clean[col] = X_clean[col].astype('category')
        
    probs = model.predict_proba(X_clean)[:, 1]
    preds = (probs >= threshold).astype(int)
    
    # TÍNH METRICS CHUẨN SOC
    cm = confusion_matrix(y_val, preds)
    tn, fp, fn, tp = cm.ravel()
    
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0
    f2 = fbeta_score(y_val, preds, beta=2)
    pr_auc = average_precision_score(y_val, probs)
    
    report = {
        'Model Version': meta.get('model_version'),
        'Dataset': 'UNSW-NB15 v2 (Validation Split)',
        'Positive Class': 'Attack (Label 1)',
        'Threshold': threshold,
        'SOC Metrics': {
            'Recall (Tối đa hóa)': round(recall, 4),
            'FPR (Phải < 5%)': round(fpr, 4),
            'F2-Score (Tổng hợp chính)': round(f2, 4),
            'Precision (Cảnh báo nhầm)': round(precision, 4),
            'PR-AUC (Độ ổn định)': round(pr_auc, 4)
        },
        'Confusion Matrix': {'TP': int(tp), 'TN': int(tn), 'FP': int(fp), 'FN': int(fn)}
    }
    
    print("\n=== KẾT QUẢ ĐÁNH GIÁ CHUẨN SOC TRÊN VALIDATION SET ===")
    print(json.dumps(report, indent=2))

if __name__ == '__main__':
    evaluate_soc_metrics()
