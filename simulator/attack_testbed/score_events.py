"""Chấm Event testbed bằng bundle DEC04 (adapter repo, ngưỡng t_R) rồi tính chỉ
số theo ground truth kịch bản. Chỉ test OOD; không train, không chọn ngưỡng.

Đọc replay.jsonl (Event không nhãn) + ground_truth.jsonl (nhãn kịch bản, riêng),
nối theo event_id. Score và binary tại t_R chỉ dựa trên feature trong Event; nhãn
chỉ dùng ở bước tính chỉ số (recall theo kịch bản, FPR trên nền, phân bố score).
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import pandas as pd

from ml.adapter import PredictionAdapter
from simulator.attack_testbed.features import FEATURE_COLUMNS

# t_R DEC04 (docs/decisions.yaml, status locked). Chế độ binary-review.
DEC04_T_R = 0.617296224162088


def _wilson(k, n, z=1.96):
    if n == 0:
        return [None, None]
    phat = k / n
    denom = 1 + z * z / n
    center = (phat + z * z / (2 * n)) / denom
    margin = (z * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n))) / denom
    return [max(0.0, center - margin), min(1.0, center + margin)]


def load_jsonl(path):
    rows = []
    with Path(path).open() as stream:
        for line in stream:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def score(replay_path, gt_path, bundle_dir, *, threshold=DEC04_T_R):
    events = load_jsonl(replay_path)
    truth = {row["event_id"]: row for row in load_jsonl(gt_path)}
    if set(e["event_id"] for e in events) != set(truth):
        raise ValueError("Event và ground truth không khớp event_id")

    adapter = PredictionAdapter(Path(bundle_dir), threshold_override=threshold)
    frame = pd.DataFrame([{name: e["features"][name] for name in FEATURE_COLUMNS}
                          for e in events])
    scores = adapter.predict_proba_df(frame)

    rows = []
    for event, raw in zip(events, scores):
        s = float(raw)
        gt = truth[event["event_id"]]
        rows.append({
            "event_id": event["event_id"],
            "score": s,
            "flagged": int(s >= threshold),
            "scenario": gt["scenario"],
            "is_attack": int(gt["is_attack"]),
        })
    return rows, adapter


def metrics(rows, threshold):
    scenarios = sorted({r["scenario"] for r in rows})
    per_scenario = {}
    for name in scenarios:
        subset = [r for r in rows if r["scenario"] == name]
        attack = [r for r in subset if r["is_attack"] == 1]
        flagged = sum(r["flagged"] for r in attack)
        n = len(attack)
        scores = sorted(r["score"] for r in subset)
        per_scenario[name] = {
            "flows": len(subset),
            "attack_flows": n,
            "flagged_attack": flagged,
            "recall": (flagged / n) if n else None,
            "recall_wilson_95": _wilson(flagged, n) if n else [None, None],
            "score_min": scores[0] if scores else None,
            "score_median": scores[len(scores) // 2] if scores else None,
            "score_max": scores[-1] if scores else None,
        }

    benign = [r for r in rows if r["is_attack"] == 0]
    fp = sum(r["flagged"] for r in benign)
    attack_all = [r for r in rows if r["is_attack"] == 1]
    tp = sum(r["flagged"] for r in attack_all)
    all_scores = sorted(r["score"] for r in rows)

    def q(p):
        if not all_scores:
            return None
        return all_scores[min(len(all_scores) - 1, int(p * (len(all_scores) - 1)))]

    return {
        "threshold_t_R": threshold,
        "total_flows": len(rows),
        "attack_flows": len(attack_all),
        "benign_flows": len(benign),
        "overall_recall": (tp / len(attack_all)) if attack_all else None,
        "overall_recall_wilson_95": _wilson(tp, len(attack_all)) if attack_all else [None, None],
        "fpr_background": (fp / len(benign)) if benign else None,
        "fpr_background_wilson_95": _wilson(fp, len(benign)) if benign else [None, None],
        "false_positives": fp,
        "per_scenario": per_scenario,
        "score_distribution_quantiles": {
            "p01": q(0.01), "p05": q(0.05), "p25": q(0.25), "p50": q(0.50),
            "p75": q(0.75), "p95": q(0.95), "p99": q(0.99),
        },
        "caveat": "Testbed OOD tách biệt UNSW-NB15; số chỉ mô tả khả năng phát hiện "
                  "ngoài phân phối, không dùng để chọn ngưỡng hay so sánh benchmark cuối.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Chấm Event testbed bằng bundle DEC04")
    parser.add_argument("--replay", required=True)
    parser.add_argument("--ground-truth", required=True)
    parser.add_argument("--bundle", required=True, help="Thư mục bundle DEC04")
    parser.add_argument("--threshold", type=float, default=DEC04_T_R)
    parser.add_argument("--output", required=True)
    parser.add_argument("--scores-out", default=None,
                        help="Tùy chọn: JSONL điểm từng event (event_id, score, flagged, scenario, is_attack)")
    args = parser.parse_args(argv)

    rows, adapter = score(args.replay, args.ground_truth, args.bundle,
                          threshold=args.threshold)
    report = metrics(rows, args.threshold)
    report["bundle"] = {
        "model_version": adapter.metadata.get("model_version"),
        "score_semantics": adapter.metadata.get("score_semantics"),
        "threshold_source": adapter.threshold_source,
    }
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    if args.scores_out:
        with open(args.scores_out, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({"total": report["total_flows"],
                      "overall_recall": report["overall_recall"],
                      "fpr_background": report["fpr_background"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
