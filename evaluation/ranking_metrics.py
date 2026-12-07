"""Chỉ số xếp hạng còn phân biệt được model khi Recall@50 đã chạm trần (#110).

Recall@K của P01 trên UNSW test đã bão hòa: mọi batch có attack chứa nhiều hơn K attack, nên
top-50 sạch 100% với cả baseline lẫn đối chứng (evaluation/reports/v0.5.0-A-final-ml/).
Công cụ này bổ sung, theo từng batch thời gian (cùng luật batch của P01):

- FP tại t_R và t_H: số alert sai analyst phải xem (tải công việc), kèm phân bố theo batch;
- AP (average precision) của thứ tự xếp toàn batch, mẫu số là mọi attack trong batch;
- độ sâu cần xem: số alert phải mở theo thứ tự score đến khi bắt được 90% attack của batch,
  và đến attack cuối cùng đã bị gắn cờ; phần vượt số attack là số FP xen giữa;
- recall theo loại tấn công tại t_R/t_H (tái dùng evaluation/final_ml.py).

Không chọn ngưỡng, không đổi luật batch. Chạy trên validation để so model; chạy trên test chỉ
là phân tích bổ sung (post-hoc) cho bundle đã đánh giá, phải bật cờ riêng và không dùng để chọn
model/ngưỡng. Output là thư mục mới, từ chối ghi đè. Chỉ dùng standard library.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from evaluation import final_ml

PROTOCOL_VERSION = "soc-ranking-metrics-v1"
SPLITS = ("validation", "test")
RECALL_TARGET = 0.9   # khai báo trước: độ sâu cần xem để đạt 90% attack của batch


def split_files(root: Path, split: str) -> dict:
    return {kind: Path(root) / f"{split}_{kind}.csv" for kind in ("ids", "ground_truth", "metadata")}


def average_precision(order, truth, attacks):
    """AP trên thứ tự đã xếp; attack không có trong thứ tự (thiếu score) vẫn nằm trong mẫu số."""
    if attacks == 0:
        return None
    hits, total = 0, 0.0
    for rank, rid in enumerate(order, 1):
        if truth[rid][0]:
            hits += 1
            total += hits / rank
    return total / attacks


def depth_to(order, truth, need):
    """Số event phải xem theo thứ tự đến khi đủ `need` attack; None nếu không đạt được."""
    if need <= 0:
        return 0
    hits = 0
    for rank, rid in enumerate(order, 1):
        hits += truth[rid][0]
        if hits >= need:
            return rank
    return None


def batch_row(b, batch, truth, scores, t_r, t_h):
    attacks = sum(truth[i][0] for i in batch)
    need = math.ceil(RECALL_TARGET * attacks - 1e-9)
    full = final_ml.ranked(batch, scores, None)
    row = {
        "batch": b, "n": len(batch), "attacks": attacks, "prevalence": attacks / len(batch),
        "undetermined": sum(1 for i in batch if scores.get(i) is None),
        "ap_full_batch": average_precision(full, truth, attacks),
    }
    d = depth_to(full, truth, need) if attacks else None
    row["depth_90_full_batch"] = d
    row["excess_90_full_batch"] = None if d is None else d - need
    if t_r is not None:
        gated = final_ml.ranked(batch, scores, t_r)
        tp = sum(truth[i][0] for i in gated)
        d = depth_to(gated, truth, need) if attacks else None
        last = depth_to(gated, truth, tp) if tp else 0
        row.update({
            "alerts_t_R": len(gated), "tp_t_R": tp, "fp_t_R": len(gated) - tp,
            "depth_90_t_R": d, "excess_90_t_R": None if d is None else d - need,
            "unreachable_90_t_R": bool(attacks) and d is None,
            "depth_last_detected_t_R": last, "excess_last_detected_t_R": last - tp,
        })
    if t_h is not None:
        high = [i for i in batch if scores.get(i) is not None and scores[i] >= t_h]
        tp_h = sum(truth[i][0] for i in high)
        row.update({"alerts_t_H": len(high), "tp_t_H": tp_h, "fp_t_H": len(high) - tp_h})
    return row


def distribution(values):
    """Phân bố theo batch: tổng, trung bình, trung vị, p90 (nearest-rank), max."""
    if not values:
        return None
    v = sorted(values)
    n = len(v)
    median = v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2
    return {"batches": n, "total": sum(v), "mean": sum(v) / n, "median": median,
            "p90": v[math.ceil(0.9 * n) - 1], "max": v[-1]}


def pooled(rows):
    with_attack = [r for r in rows if r["attacks"] > 0]
    aps = [r["ap_full_batch"] for r in with_attack]
    out = {
        "batches": len(rows), "batches_with_attack": len(with_attack),
        "attacks": sum(r["attacks"] for r in rows),
        "undetermined": sum(r["undetermined"] for r in rows),
        "ap_full_batch": {"macro_mean_over_batches_with_attack": sum(aps) / len(aps) if aps else None,
                          "min": min(aps) if aps else None},
        "excess_90_full_batch": distribution([r["excess_90_full_batch"] for r in with_attack
                                              if r["excess_90_full_batch"] is not None]),
    }
    if rows and "fp_t_R" in rows[0]:
        reachable = [r for r in with_attack if not r["unreachable_90_t_R"]]
        out.update({
            "fp_t_R_per_batch": distribution([r["fp_t_R"] for r in rows]),
            "fp_t_R_per_batch_without_attack": distribution([r["fp_t_R"] for r in rows if r["attacks"] == 0]),
            "excess_90_t_R": distribution([r["excess_90_t_R"] for r in reachable]),
            "batches_unreachable_90_t_R": len(with_attack) - len(reachable),
            "excess_last_detected_t_R": distribution([r["excess_last_detected_t_R"] for r in with_attack]),
        })
    if rows and "fp_t_H" in rows[0]:
        out["fp_t_H_per_batch"] = distribution([r["fp_t_H"] for r in rows])
    return out


def paired(base_rows, comp_rows):
    """So từng batch có attack trên chỉ số không cần ngưỡng; mô tả, không kiểm định."""
    def count(key, higher_is_better):
        wins = ties = losses = 0
        for a, b in zip(base_rows, comp_rows):
            if a["attacks"] == 0 or a[key] is None or b[key] is None:
                continue
            d = (a[key] - b[key]) * (1 if higher_is_better else -1)
            wins += d > 1e-12
            losses += d < -1e-12
            ties += abs(d) <= 1e-12
        return {"baseline_wins": wins, "ties": ties, "baseline_losses": losses}
    return {"ap_full_batch": count("ap_full_batch", True),
            "excess_90_full_batch": count("excess_90_full_batch", False)}


def evaluate(ids, truth, batches, scores, t_r, t_h, rare):
    rows = [batch_row(b, batch, truth, scores, t_r, t_h) for b, batch in enumerate(batches)]
    result = {"pooled": pooled(rows), "per_batch": rows}
    if t_r is not None and t_h is not None:
        seed = final_ml.evaluate_seed(ids, truth, scores, {"t_R": t_r, "t_H": t_h, "rare_attack_categories": rare})
        result["at_t_R"] = {k: seed["at_t_R"][k] for k in ("TP", "FP", "recall", "fpr", "alerts")}
        result["at_t_H"] = {k: seed["at_t_H"][k] for k in ("TP", "FP", "recall", "fpr", "alerts")}
        result["per_attack_category"] = seed["per_attack_category"]
    return result


def run(dataset_root, split, score_paths: dict, output_dir, *, t_r=None, t_h=None, batch_size=10_000,
        rare=(), comparator_paths: dict | None = None, protocol_path=None, allow_test_post_hoc=False):
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Output đã tồn tại; không ghi đè")
    if split not in SPLITS:
        raise ValueError(f"split phải là một trong {SPLITS}")
    if split == "test" and not allow_test_post_hoc:
        raise ValueError("Test chỉ được chạy như phân tích post-hoc của bundle đã đánh giá; "
                         "bật --allow-test-post-hoc và không dùng kết quả để chọn model/ngưỡng")
    if t_h is not None and t_r is None:
        raise ValueError("Có t_H thì phải có t_R")
    if t_r is not None and not (0 <= t_r <= 1 and (t_h is None or t_r < t_h <= 1)):
        raise ValueError("Cần 0 <= t_R < t_H <= 1")
    if type(batch_size) is not int or batch_size <= 0:
        raise ValueError("batch_size phải là số nguyên dương")
    comparator_paths = comparator_paths or {}
    if not score_paths:
        raise ValueError("Cần ít nhất một file score")
    if comparator_paths and set(comparator_paths) != set(score_paths):
        raise ValueError("Score đối chứng phải có đúng các seed của baseline")
    files = split_files(dataset_root, split)
    observed = {kind: final_ml.text_sha256(p) for kind, p in files.items()}
    hash_check = None
    if protocol_path is not None and split == "test":
        protocol = json.loads(Path(protocol_path).read_text(encoding="utf-8-sig"))
        expected = {"ids": protocol.get("test_ids_sha256"), "ground_truth": protocol.get("test_ground_truth_sha256"),
                    "metadata": protocol.get("test_metadata_sha256")}
        bad = [k for k in expected if expected[k] != observed[k]]
        if bad:
            raise ValueError(f"Hash test không khớp protocol: {bad}")
        hash_check = "matches_protocol"
    ids = final_ml.read_ids(files["ids"])
    truth = final_ml.read_truth(files["ground_truth"], ids)
    batches = final_ml.make_batches(ids, final_ml.read_stime(files["metadata"], ids), batch_size)
    per_seed, inputs = {}, {}
    for seed in sorted(score_paths):
        path = Path(score_paths[seed])
        scores, counts = final_ml.read_scores(path, ids)
        result = evaluate(ids, truth, batches, scores, t_r, t_h, list(rare))
        result["score_file_counts"] = counts
        inputs[f"scores_seed_{seed}"] = {"name": path.name, "sha256": final_ml.text_sha256(path)}
        if comparator_paths:
            cpath = Path(comparator_paths[seed])
            comp, ccounts = final_ml.read_scores(cpath, ids)
            comp_result = evaluate(ids, truth, batches, comp, None, None, [])
            result["comparator"] = {"pooled": comp_result["pooled"], "score_file_counts": ccounts,
                                    "per_batch": comp_result["per_batch"]}
            result["comparison"] = paired(result["per_batch"], comp_result["per_batch"])
            inputs[f"comparator_scores_seed_{seed}"] = {"name": cpath.name, "sha256": final_ml.text_sha256(cpath)}
        per_seed[seed] = result
    report = {
        "protocol_version": PROTOCOL_VERSION,
        "run_at_utc": datetime.now(timezone.utc).isoformat(),
        "tool_sha256": final_ml.text_sha256(Path(__file__)),
        "split": split,
        "post_hoc": split == "test",
        "dataset_hashes": observed,
        "protocol_hash_check": hash_check,
        "inputs": inputs,
        "thresholds": {"t_R": t_r, "t_H": t_h},
        "recall_target_for_depth": RECALL_TARGET,
        "batches": {"size": batch_size, "count": len(batches), "sizes": sorted({len(b) for b in batches}, reverse=True)},
        "per_seed": per_seed,
        "notes": [
            "Batch theo (stime, record_id) như P01; stime chỉ dùng để chia batch, không phải feature.",
            "Thiếu score: không bao giờ là alert, attack thiếu score vẫn trong mẫu số AP và độ sâu.",
            "AP lấy trung bình macro trên các batch có attack; độ sâu/FP báo phân bố theo batch, không thay Recall@K của P01.",
            "Độ sâu 90%: số event phải xem theo thứ tự score đến khi đủ ceil(0,9 × attack của batch); "
            "phần vượt là số FP xen giữa. Batch không đạt 90% tại t_R được đếm riêng, không bị loại khỏi báo cáo.",
            "So với đối chứng chỉ dùng chỉ số không cần ngưỡng (xếp toàn batch); batch liền thời gian tương quan nên chỉ mô tả.",
            "Trên test: phân tích post-hoc của bundle đã đánh giá một lần; không chọn lại ngưỡng, model hay K từ kết quả này.",
        ],
    }
    output_dir.mkdir(parents=True)
    (output_dir / "ranking-metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                     encoding="utf-8", newline="\n")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8", newline="\n")
    return report


def num(v, digits=1):
    return "n/a" if v is None else (f"{v:.{digits}f}" if isinstance(v, float) else str(v))


def dist(d):
    return "n/a" if d is None else f"{num(d['total'])} / {num(d['median'])} / {num(d['p90'])} / {num(d['max'])}"


def summary_markdown(r):
    t = r["thresholds"]
    lines = ["# Chỉ số xếp hạng bổ sung (#110)", "",
             f"- Split: `{r['split']}`{' (post-hoc, không dùng để chọn model/ngưỡng)' if r['post_hoc'] else ''}; "
             f"batch {r['batches']['size']:,} event theo stime, {r['batches']['count']} batch.",
             f"- t_R = `{t['t_R']}`, t_H = `{t['t_H']}`; độ sâu tính đến {int(100 * r['recall_target_for_depth'])}% attack của batch.",
             "", "## Tải FP và độ sâu cần xem (tổng / trung vị / p90 / max theo batch)", "",
             "| Seed | Batch có attack | FP@t_R mỗi batch | FP@t_H mỗi batch | FP xen giữa đến 90% (t_R) | Batch không đạt 90% | "
             "FP xen giữa đến attack cuối đã gắn cờ | AP macro (min) |",
             "|---:|---:|---|---|---|---:|---|---|"]
    for seed, s in r["per_seed"].items():
        p = s["pooled"]
        ap = p["ap_full_batch"]
        lines.append(f"| {seed} | {p['batches_with_attack']} / {p['batches']} | {dist(p.get('fp_t_R_per_batch'))} | "
                     f"{dist(p.get('fp_t_H_per_batch'))} | {dist(p.get('excess_90_t_R'))} | "
                     f"{num(p.get('batches_unreachable_90_t_R'))} | {dist(p.get('excess_last_detected_t_R'))} | "
                     f"{num(ap['macro_mean_over_batches_with_attack'], 5)} ({num(ap['min'], 5)}) |")
    if any("per_attack_category" in s for s in r["per_seed"].values()):
        lines += ["", "## Recall theo loại tấn công", "", "| Seed | Loại | Support | Recall@t_R | Recall@t_H | Hiếm |",
                  "|---:|---|---:|---:|---:|---|"]
        for seed, s in r["per_seed"].items():
            for cat, c in s.get("per_attack_category", {}).items():
                lines.append(f"| {seed} | {cat} | {c['support']} | {final_ml.pct(c['recall_at_t_R'])} | "
                             f"{final_ml.pct(c['recall_at_t_H'])} | {'có' if c['rare'] else ''} |")
    lines += ["", "## Theo batch (seed đầu)", ""]
    first = next(iter(r["per_seed"].values()))
    gated = "fp_t_R" in first["per_batch"][0]
    head = "| Batch | n | Attack | AP | FP xen giữa đến 90% (xếp toàn batch) |"
    sep = "|---:|---:|---:|---:|---:|"
    if gated:
        head += " Alert@t_R | FP@t_R | FP xen giữa đến 90% (t_R) | FP@t_H |"
        sep += "---:|---:|---:|---:|"
    lines += [head, sep]
    for row in first["per_batch"]:
        line = (f"| {row['batch']} | {row['n']} | {row['attacks']} | {num(row['ap_full_batch'], 5)} | "
                f"{num(row['excess_90_full_batch'])} |")
        if gated:
            line += (f" {row['alerts_t_R']} | {row['fp_t_R']} | "
                     f"{'không đạt' if row['unreachable_90_t_R'] else num(row['excess_90_t_R'])} | {num(row.get('fp_t_H'))} |")
        lines.append(line)
    for seed, s in r["per_seed"].items():
        if s.get("comparison"):
            c = s["comparison"]
            lines.append(f"\nSeed {seed}, baseline so với đối chứng (batch có attack): AP thắng/hòa/thua "
                         f"{c['ap_full_batch']['baseline_wins']}/{c['ap_full_batch']['ties']}/{c['ap_full_batch']['baseline_losses']}; "
                         f"FP xen giữa đến 90% thắng/hòa/thua {c['excess_90_full_batch']['baseline_wins']}/"
                         f"{c['excess_90_full_batch']['ties']}/{c['excess_90_full_batch']['baseline_losses']}.")
    lines += ["", *[f"- {n}" for n in r["notes"]], ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True,
                        help="thư mục có <split>_ids.csv, <split>_ground_truth.csv, <split>_metadata.csv")
    parser.add_argument("--split", choices=SPLITS, required=True)
    parser.add_argument("--scores", nargs="+", required=True, metavar="SEED=PATH")
    parser.add_argument("--comparator-scores", nargs="+", default=[], metavar="SEED=PATH")
    parser.add_argument("--t-r", type=float)
    parser.add_argument("--t-h", type=float)
    parser.add_argument("--batch-size", type=int, default=10_000)
    parser.add_argument("--rare", nargs="*", default=["Worms", "Shellcode", "Backdoor", "Analysis", "Fuzzers"])
    parser.add_argument("--protocol", type=Path, help="protocol final ML để kiểm hash test (tùy chọn)")
    parser.add_argument("--allow-test-post-hoc", action="store_true")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    def pairs(items, flag):
        out = {}
        for item in items:
            seed, sep, path = item.partition("=")
            if not sep or not seed or not path or seed in out:
                parser.error(f"{flag} phải có dạng SEED=PATH, không trùng seed")
            out[seed] = path
        return out

    report = run(args.dataset_root, args.split, pairs(args.scores, "--scores"), args.output_dir,
                 t_r=args.t_r, t_h=args.t_h, batch_size=args.batch_size, rare=args.rare,
                 comparator_paths=pairs(args.comparator_scores, "--comparator-scores"),
                 protocol_path=args.protocol, allow_test_post_hoc=args.allow_test_post_hoc)
    print(json.dumps({seed: {k: s["pooled"].get(k) for k in ("batches_with_attack", "batches_unreachable_90_t_R")}
                      for seed, s in report["per_seed"].items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
