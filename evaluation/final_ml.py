"""Đánh giá ML cuối cho chính sách hai tầng (t_R, t_H) trên test, chạy đúng một lần.

Đầu vào:
- protocol JSON đã chốt (ngưỡng, seeds, targets, luật xếp hạng, hash dataset gốc);
- thư mục dataset của A có test_ids.csv, test_ground_truth.csv, test_metadata.csv,
  split_manifest.json;
- score CSV của B cho từng seed (record_id,score), sinh từ bundle baseline đã freeze;
- tùy chọn: score CSV của mô hình đối chứng (candidate) cho cùng các seed.

Báo recall/FPR tại t_R và t_H (guardrail) và Recall@K/Precision@K theo batch thời gian
(kết quả chính P01), so với mô hình đối chứng và thứ tự ngẫu nhiên.
Không chọn lại ngưỡng, không đổi target sau khi thấy kết quả. Output là thư mục mới;
công cụ từ chối ghi đè. Chỉ dùng standard library.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

PROTOCOL_VERSION = "soc-final-ml-tiered-v2"
HASHED_FILES = {
    "split_manifest_sha256": "split_manifest.json",
    "test_ids_sha256": "test_ids.csv",
    "test_ground_truth_sha256": "test_ground_truth.csv",
    "test_metadata_sha256": "test_metadata.csv",
}
TIERS = ("high", "review", "none", "missing")


def text_sha256(path: Path) -> str:
    """SHA-256 sau khi chuẩn hóa CRLF→LF, để bản checkout Windows vẫn khớp hash gốc."""
    digest = hashlib.sha256()
    carry = b""
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 22), b""):
            data = carry + chunk
            carry = b"\r" if data.endswith(b"\r") else b""
            if carry:
                data = data[:-1]
            digest.update(data.replace(b"\r\n", b"\n"))
    digest.update(carry)
    return digest.hexdigest()


def wilson(k: int, n: int, z: float = 1.959963984540054):
    if n == 0:
        return [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [max(0.0, c - h), min(1.0, c + h)]


def ratio(k, n):
    return None if n == 0 else k / n


def load_protocol(path: Path) -> dict:
    p = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if p.get("protocol_version") != PROTOCOL_VERSION:
        raise ValueError("Sai protocol_version")
    t_r, t_h = p.get("t_R"), p.get("t_H")
    if not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in (t_r, t_h)) or not t_r < t_h:
        raise ValueError("Cần 0 <= t_R < t_H <= 1")
    seeds = p.get("seeds")
    if not isinstance(seeds, list) or not seeds or len(set(map(str, seeds))) != len(seeds):
        raise ValueError("seeds phải là danh sách không trùng")
    if p.get("status") != "frozen":
        raise ValueError("Protocol chưa frozen; không chạy final test")
    for key in HASHED_FILES:
        if not isinstance(p.get(key), str) or len(p[key]) != 64:
            raise ValueError(f"Thiếu {key}")
    budget, ranking = p.get("review_budget"), p.get("ranking")
    if not isinstance(budget, dict) or not isinstance(ranking, dict):
        raise ValueError("Thiếu review_budget/ranking")
    ks = [budget.get("K"), *budget.get("sensitivity", [])]
    if not all(type(k) is int and k > 0 for k in ks) or len(set(ks)) != len(ks):
        raise ValueError("K và sensitivity phải là số nguyên dương, không trùng")
    if type(ranking.get("batch_size_N")) is not int or ranking["batch_size_N"] <= 0:
        raise ValueError("batch_size_N phải là số nguyên dương")
    return p


def read_ids(path: Path):
    with Path(path).open(newline="", encoding="utf-8") as f:
        rows = [r["record_id"] for r in csv.DictReader(f)]
    if len(rows) != len(set(rows)) or not rows:
        raise ValueError("test_ids rỗng hoặc trùng record_id")
    return rows


def read_truth(path: Path, ids):
    truth = {}
    with Path(path).open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rid = r["record_id"]
            if rid in truth:
                raise ValueError("Ground truth trùng record_id")
            if r["label"] not in ("0", "1"):
                raise ValueError(f"Nhãn không hợp lệ: {rid}")
            truth[rid] = (int(r["label"]), r.get("attack_cat") or "")
    if set(truth) != set(ids):
        raise ValueError("Ground truth và test_ids khác tập record_id")
    return truth


def read_stime(path: Path, ids):
    """record_id -> stime (số). Chỉ dùng để chia batch theo thời gian, không phải feature."""
    stime = {}
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not {"record_id", "stime"} <= set(reader.fieldnames or []):
            raise ValueError("test_metadata cần cột record_id,stime")
        for r in reader:
            rid = r["record_id"]
            if rid in stime:
                raise ValueError("test_metadata trùng record_id")
            try:
                value = float(r["stime"])
            except ValueError:
                raise ValueError(f"stime không phải số ({rid})") from None
            if not math.isfinite(value):
                raise ValueError(f"stime không hữu hạn ({rid})")
            stime[rid] = value
    if set(stime) != set(ids):
        raise ValueError("test_metadata và test_ids khác tập record_id")
    return stime


def make_batches(ids, stime, size):
    """Batch liên tiếp theo (stime, record_id); giữ batch cuối không đủ N."""
    ordered = sorted(ids, key=lambda i: (stime[i], i))
    return [ordered[i:i + size] for i in range(0, len(ordered), size)]


def ranked(batch, scores, gate):
    """Thứ tự analyst xem: score giảm dần rồi record_id; gate=None là xếp toàn batch."""
    pool = [i for i in batch if scores.get(i) is not None and (gate is None or scores[i] >= gate)]
    return sorted(pool, key=lambda i: (-scores[i], i))


def top_k(batches, truth, scores, k, gate):
    """Recall@K/Precision@K theo P01; trả (pooled, per_batch, hits theo batch)."""
    rows, hits_list = [], []
    for b, batch in enumerate(batches):
        order = ranked(batch, scores, gate)
        shown = order[:k]
        hits = sum(truth[i][0] for i in shown)
        attacks = sum(truth[i][0] for i in batch)
        hits_list.append(hits)
        rows.append({
            "batch": b, "n": len(batch), "complete": len(batch) == len(batches[0]),
            "attacks": attacks, "alerts": len(order), "shown": len(shown), "attacks_in_top_k": hits,
            "undetermined": sum(1 for i in batch if scores.get(i) is None),
            "recall_at_k": ratio(hits, attacks), "precision_at_k": hits / k,
            "precision_on_shown": ratio(hits, len(shown)),
        })
    total_hits = sum(hits_list)
    total_attacks = sum(r["attacks"] for r in rows)
    total_shown = sum(r["shown"] for r in rows)
    pooled = {
        "K": k, "batches": len(rows), "batches_with_attack": sum(r["attacks"] > 0 for r in rows),
        "batches_below_K_alerts": sum(r["alerts"] < k for r in rows),
        "attacks": total_attacks, "attacks_in_top_k": total_hits,
        "recall_at_k": ratio(total_hits, total_attacks), "recall_at_k_wilson_95": wilson(total_hits, total_attacks),
        "precision_at_k": total_hits / (k * len(rows)) if rows else None,
        "shown": total_shown, "precision_on_shown": ratio(total_hits, total_shown),
        "undetermined": sum(r["undetermined"] for r in rows),
    }
    return pooled, rows, hits_list


def random_control(batches, truth, k):
    """Kỳ vọng nếu analyst xem K event ngẫu nhiên trong batch."""
    expected = sum(min(k, len(b)) * sum(truth[i][0] for i in b) / len(b) for b in batches)
    attacks = sum(truth[i][0] for b in batches for i in b)
    return {"K": k, "expected_attacks_in_top_k": expected, "recall_at_k": ratio(expected, attacks),
            "precision_at_k": expected / (k * len(batches)) if batches else None}


def paired(base_hits, comp_hits, batches, truth):
    """So từng batch có attack; mô tả, không kiểm định (batch liền thời gian tương quan)."""
    wins = ties = losses = 0
    for b, batch in enumerate(batches):
        if not any(truth[i][0] for i in batch):
            continue
        d = base_hits[b] - comp_hits[b]
        wins += d > 0
        ties += d == 0
        losses += d < 0
    return {"baseline_wins": wins, "ties": ties, "baseline_losses": losses,
            "attacks_in_top_k_difference": sum(base_hits) - sum(comp_hits)}


def evaluate_ranking(batches, truth, scores, comparator, protocol):
    t_r = protocol["t_R"]
    k_main = protocol["review_budget"]["K"]
    ks = [k_main, *protocol["review_budget"].get("sensitivity", [])]
    system, rows, sys_hits = top_k(batches, truth, scores, k_main, t_r)
    ranking_only, _, base_hits = top_k(batches, truth, scores, k_main, None)
    out = {
        "system_at_t_R": system,
        "system_per_batch": rows,
        "system_sensitivity": {str(k): top_k(batches, truth, scores, k, t_r)[0] for k in ks[1:]},
        "baseline_ranking_only": ranking_only,
        "batches_where_gate_changed_top_k": sum(a != b for a, b in zip(sys_hits, base_hits)),
        "random_order_control": {str(k): random_control(batches, truth, k) for k in ks},
    }
    if comparator is None:
        out["comparator_ranking_only"] = None
        out["comparison"] = None
    else:
        comp, _, comp_hits = top_k(batches, truth, comparator, k_main, None)
        out["comparator_ranking_only"] = comp
        out["comparison"] = paired(base_hits, comp_hits, batches, truth)
    return out


def read_scores(path: Path, ids):
    """Trả (scores, counts). Trùng khác giá trị → lỗi; orphan/invalid được đếm, không vào N."""
    known = set(ids)
    scores, counts = {}, {"rows": 0, "exact_duplicates": 0, "orphans": 0}
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not {"record_id", "score"} <= set(reader.fieldnames or []):
            raise ValueError(f"{path}: cần cột record_id,score")
        for r in reader:
            counts["rows"] += 1
            rid = r["record_id"]
            try:
                s = float(r["score"])
            except ValueError:
                raise ValueError(f"{path}: score không phải số ({rid})") from None
            if not math.isfinite(s) or not 0 <= s <= 1:
                raise ValueError(f"{path}: score ngoài [0,1] ({rid})")
            if rid not in known:
                counts["orphans"] += 1
                continue
            if rid in scores:
                if scores[rid] != s:
                    raise ValueError(f"{path}: record_id trùng với score khác ({rid})")
                counts["exact_duplicates"] += 1
                continue
            scores[rid] = s
    counts["missing"] = len(known) - len(scores)
    return scores, counts


def tier(score, t_r, t_h):
    if score is None:
        return "missing"
    if score >= t_h:
        return "high"
    if score >= t_r:
        return "review"
    return "none"


def evaluate_seed(ids, truth, scores, protocol):
    t_r, t_h = protocol["t_R"], protocol["t_H"]
    rare = protocol.get("rare_attack_categories", [])
    attack = sum(1 for i in ids if truth[i][0] == 1)
    benign = len(ids) - attack
    tiers = {t: {"attack": 0, "benign": 0} for t in TIERS}
    cats = {}
    for i in ids:
        label, cat = truth[i]
        t = tier(scores.get(i), t_r, t_h)
        tiers[t]["attack" if label else "benign"] += 1
        if label:
            c = cats.setdefault(cat or "unknown", {"support": 0, "high": 0, "review": 0, "none": 0, "missing": 0})
            c["support"] += 1
            c[t] += 1

    def at(levels):
        tp = sum(tiers[t]["attack"] for t in levels)
        fp = sum(tiers[t]["benign"] for t in levels)
        return {
            "TP": tp, "FN": attack - tp, "FP": fp, "TN": benign - fp,
            "recall": ratio(tp, attack), "recall_wilson_95": wilson(tp, attack),
            "fpr": ratio(fp, benign), "fpr_wilson_95": wilson(fp, benign),
            "precision": ratio(tp, tp + fp), "alerts": tp + fp,
        }

    review_level = at(("high", "review"))   # mọi alert >= t_R
    high_level = at(("high",))
    per_cat = {}
    for cat, c in sorted(cats.items()):
        hr = c["high"] + c["review"]
        per_cat[cat] = {
            "support": c["support"], "missing": c["missing"],
            "recall_at_t_R": ratio(hr, c["support"]), "recall_at_t_R_wilson_95": wilson(hr, c["support"]),
            "recall_at_t_H": ratio(c["high"], c["support"]), "recall_at_t_H_wilson_95": wilson(c["high"], c["support"]),
            "rare": cat in rare,
        }
    return {
        "N": len(ids), "attack_support": attack, "benign_support": benign,
        "missing_scores": tiers["missing"]["attack"] + tiers["missing"]["benign"],
        "tier_counts": tiers, "at_t_R": review_level, "at_t_H": high_level,
        "per_attack_category": per_cat,
    }


def verdicts(result, targets):
    """So với target đã khai báo trước; None khi không định nghĩa. Không có 'gần đạt'."""
    def ge(v, t):
        return None if v is None or t is None else v >= t

    def le(v, t):
        return None if v is None or t is None else v <= t

    return {
        "t_R_recall": ge(result["at_t_R"]["recall"], targets.get("t_R_recall_min")),
        "t_H_recall": ge(result["at_t_H"]["recall"], targets.get("t_H_recall_min")),
        "t_H_fpr": le(result["at_t_H"]["fpr"], targets.get("t_H_fpr_max")),
        "no_missing_scores": result["missing_scores"] == 0,
    }


def run(protocol_path, dataset_root, score_paths: dict, output_dir, comparator_paths: dict | None = None):
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Output đã tồn tại; final test chỉ chạy một lần, không ghi đè")
    protocol = load_protocol(protocol_path)
    root = Path(dataset_root)
    files = {key: root / name for key, name in HASHED_FILES.items()}
    observed = {k: text_sha256(p) for k, p in files.items()}
    mismatched = [k for k in files if observed[k] != protocol[k]]
    if mismatched:
        raise ValueError(f"Hash dataset không khớp protocol: {mismatched}")
    seeds = [str(s) for s in protocol["seeds"]]
    if set(score_paths) != set(seeds):
        raise ValueError(f"Cần score cho đúng các seed {seeds}")
    comparator_paths = comparator_paths or {}
    if comparator_paths and set(comparator_paths) != set(seeds):
        raise ValueError(f"Score đối chứng phải có đủ các seed {seeds}")
    ids = read_ids(files["test_ids_sha256"])
    truth = read_truth(files["test_ground_truth_sha256"], ids)
    batches = make_batches(ids, read_stime(files["test_metadata_sha256"], ids),
                           protocol["ranking"]["batch_size_N"])
    per_seed, inputs = {}, {}
    for seed in seeds:
        path = Path(score_paths[seed])
        scores, counts = read_scores(path, ids)
        result = evaluate_seed(ids, truth, scores, protocol)
        result["score_file_counts"] = counts
        result["verdicts"] = verdicts(result, protocol.get("targets", {}))
        inputs[f"scores_seed_{seed}"] = {"name": path.name, "sha256": text_sha256(path)}
        comparator = None
        if comparator_paths:
            cpath = Path(comparator_paths[seed])
            comparator, ccounts = read_scores(cpath, ids)
            result["comparator_score_file_counts"] = ccounts
            inputs[f"comparator_scores_seed_{seed}"] = {"name": cpath.name, "sha256": text_sha256(cpath)}
        result["ranking"] = evaluate_ranking(batches, truth, scores, comparator, protocol)
        per_seed[seed] = result
    worst = {
        "t_R_recall_min": min(r["at_t_R"]["recall"] for r in per_seed.values()),
        "t_H_recall_min": min(r["at_t_H"]["recall"] for r in per_seed.values()),
        "t_H_fpr_max": max(r["at_t_H"]["fpr"] for r in per_seed.values()),
    }
    report = {
        "protocol_version": PROTOCOL_VERSION,
        "run_at_utc": datetime.now(timezone.utc).isoformat(),
        "protocol_sha256": text_sha256(Path(protocol_path)),
        "evaluator_sha256": text_sha256(Path(__file__)),
        "dataset_hashes": observed,
        "inputs": inputs,
        "thresholds": {"t_R": protocol["t_R"], "t_H": protocol["t_H"]},
        "targets": protocol.get("targets", {}),
        "worst_seed": worst,
        "all_seeds_meet_targets": all(all(v is True for v in r["verdicts"].values()) for r in per_seed.values()),
        "ranking_protocol": protocol["ranking"],
        "batches": {"count": len(batches), "sizes": sorted({len(b) for b in batches}, reverse=True)},
        "outcome_status": "reported_with_comparator" if comparator_paths else "incomplete_missing_comparator",
        "per_seed": per_seed,
        "notes": [
            "Final test được đánh giá một lần với ngưỡng đã freeze; không chọn lại ngưỡng sau khi xem kết quả.",
            "Missing score vẫn nằm trong N: attack thiếu score tính là bị bỏ sót, benign thiếu score không tạo alert.",
            "Recall@K gộp trên mọi batch (tổng attack trong top K / tổng attack); không lấy trung bình tỷ lệ từng batch.",
            "So với mô hình đối chứng chỉ để mô tả: batch liền thời gian tương quan nên không kết luận ý nghĩa thống kê.",
            "Chỉ số trên UNSW là offline; release thật vẫn cần shadow mode, rollback và giám sát drift.",
        ],
    }
    output_dir.mkdir(parents=True)
    (output_dir / "final-ml-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8", newline="\n")
    return report


def pct(v):
    return "n/a" if v is None else f"{100 * v:.3f}%"


def ci(v):
    return "n/a" if v[0] is None else f"[{100 * v[0]:.3f}%, {100 * v[1]:.3f}%]"


def summary_markdown(r):
    lines = [
        "# Final ML test — chính sách hai tầng",
        "",
        f"- t_R = `{r['thresholds']['t_R']}`, t_H = `{r['thresholds']['t_H']}`; protocol `{r['protocol_sha256'][:12]}`.",
        f"- Tất cả seed đạt target: **{r['all_seeds_meet_targets']}**.",
        "",
        "| Seed | N | Missing | Recall@t_R (Wilson 95%) | FPR@t_R | Recall@t_H (Wilson 95%) | FPR@t_H (Wilson 95%) | Alerts High / Review |",
        "|---:|---:|---:|---|---:|---|---|---:|",
    ]
    for seed, s in r["per_seed"].items():
        a, h = s["at_t_R"], s["at_t_H"]
        review_alerts = a["alerts"] - h["alerts"]
        lines.append(f"| {seed} | {s['N']} | {s['missing_scores']} | {pct(a['recall'])} {ci(a['recall_wilson_95'])} | "
                     f"{pct(a['fpr'])} | {pct(h['recall'])} {ci(h['recall_wilson_95'])} | {pct(h['fpr'])} {ci(h['fpr_wilson_95'])} | "
                     f"{h['alerts']} / {review_alerts} |")
    lines += ["", "## Lát hiếm", "", "| Seed | Category | Support | Recall@t_R | Recall@t_H |", "|---:|---|---:|---:|---:|"]
    for seed, s in r["per_seed"].items():
        for cat, c in s["per_attack_category"].items():
            if c["rare"]:
                lines.append(f"| {seed} | {cat} | {c['support']} | {pct(c['recall_at_t_R'])} | {pct(c['recall_at_t_H'])} |")
    lines += ["", "## Verdict theo seed", ""]
    for seed, s in r["per_seed"].items():
        lines.append(f"- Seed {seed}: " + ", ".join(f"{k}={v}" for k, v in s["verdicts"].items()))
    k = r["ranking_protocol"].get("batch_size_N")
    lines += ["", f"## Recall@K và Precision@K (P01, batch {k} event theo stime)", "",
              f"Batch: {r['batches']['count']}; trạng thái so sánh: `{r['outcome_status']}`.", "",
              "| Seed | Hệ | K | Attack trong top K / tổng attack | Recall@K (Wilson 95%) | Precision@K | Batch dưới K alert |",
              "|---:|---|---:|---|---|---:|---:|"]
    for seed, s in r["per_seed"].items():
        g = s["ranking"]
        rows = [("baseline, gate t_R", g["system_at_t_R"]), ("baseline, xếp toàn batch", g["baseline_ranking_only"])]
        if g["comparator_ranking_only"]:
            rows.append(("đối chứng, xếp toàn batch", g["comparator_ranking_only"]))
        rows += [("baseline, gate t_R (độ nhạy)", v) for v in g["system_sensitivity"].values()]
        for name, m in rows:
            lines.append(f"| {seed} | {name} | {m['K']} | {m['attacks_in_top_k']} / {m['attacks']} | "
                         f"{pct(m['recall_at_k'])} {ci(m['recall_at_k_wilson_95'])} | {pct(m['precision_at_k'])} | "
                         f"{m['batches_below_K_alerts']} |")
        rc = g["random_order_control"][str(g["system_at_t_R"]["K"])]
        lines.append(f"| {seed} | thứ tự ngẫu nhiên (kỳ vọng) | {rc['K']} | {rc['expected_attacks_in_top_k']:.1f} | "
                     f"{pct(rc['recall_at_k'])} | {pct(rc['precision_at_k'])} | |")
        if g["comparison"]:
            c = g["comparison"]
            lines.append(f"\nSeed {seed}, baseline so với đối chứng theo batch có attack: thắng {c['baseline_wins']}, "
                         f"hòa {c['ties']}, thua {c['baseline_losses']}; chênh tổng attack trong top K: "
                         f"{c['attacks_in_top_k_difference']}.\n")
    lines += ["", *[f"- {n}" for n in r["notes"]], ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--scores", nargs="+", required=True, metavar="SEED=PATH",
                        help="score của bundle baseline đã freeze")
    parser.add_argument("--comparator-scores", nargs="+", default=[], metavar="SEED=PATH",
                        help="score của mô hình đối chứng (candidate) cho cùng các seed")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    def pairs(items, flag):
        paths = {}
        for item in items:
            seed, sep, path = item.partition("=")
            if not sep or not seed or not path or seed in paths:
                parser.error(f"{flag} phải có dạng SEED=PATH, không trùng seed")
            paths[seed] = path
        return paths

    report = run(args.protocol, args.dataset_root, pairs(args.scores, "--scores"), args.output_dir,
                 pairs(args.comparator_scores, "--comparator-scores"))
    print(json.dumps(report["worst_seed"], ensure_ascii=False))
    return 0 if report["all_seeds_meet_targets"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
