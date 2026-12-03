"""Đánh giá ML cuối cho chính sách hai tầng (t_R, t_H) trên test, chạy đúng một lần.

Đầu vào:
- protocol JSON đã chốt (ngưỡng, seeds, targets, hash dataset gốc);
- thư mục dataset của A có test_ids.csv, test_ground_truth.csv, split_manifest.json;
- score CSV của B cho từng seed (record_id,score), sinh từ bundle đã freeze.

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

PROTOCOL_VERSION = "soc-final-ml-tiered-v1"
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
    for key in ("split_manifest_sha256", "test_ids_sha256", "test_ground_truth_sha256"):
        if not isinstance(p.get(key), str) or len(p[key]) != 64:
            raise ValueError(f"Thiếu {key}")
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


def run(protocol_path, dataset_root, score_paths: dict, output_dir):
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Output đã tồn tại; final test chỉ chạy một lần, không ghi đè")
    protocol = load_protocol(protocol_path)
    root = Path(dataset_root)
    files = {
        "split_manifest_sha256": root / "split_manifest.json",
        "test_ids_sha256": root / "test_ids.csv",
        "test_ground_truth_sha256": root / "test_ground_truth.csv",
    }
    observed = {k: text_sha256(p) for k, p in files.items()}
    mismatched = [k for k in files if observed[k] != protocol[k]]
    if mismatched:
        raise ValueError(f"Hash dataset không khớp protocol: {mismatched}")
    seeds = [str(s) for s in protocol["seeds"]]
    if set(score_paths) != set(seeds):
        raise ValueError(f"Cần score cho đúng các seed {seeds}")
    ids = read_ids(files["test_ids_sha256"])
    truth = read_truth(files["test_ground_truth_sha256"], ids)
    per_seed, inputs = {}, {}
    for seed in seeds:
        path = Path(score_paths[seed])
        scores, counts = read_scores(path, ids)
        result = evaluate_seed(ids, truth, scores, protocol)
        result["score_file_counts"] = counts
        result["verdicts"] = verdicts(result, protocol.get("targets", {}))
        per_seed[seed] = result
        inputs[f"scores_seed_{seed}"] = {"name": path.name, "sha256": text_sha256(path)}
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
        "per_seed": per_seed,
        "notes": [
            "Final test được đánh giá một lần với ngưỡng đã freeze; không chọn lại ngưỡng sau khi xem kết quả.",
            "Missing score vẫn nằm trong N: attack thiếu score tính là bị bỏ sót, benign thiếu score không tạo alert.",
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
    lines += ["", *[f"- {n}" for n in r["notes"]], ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--scores", nargs="+", required=True, metavar="SEED=PATH")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    paths = {}
    for item in args.scores:
        seed, sep, path = item.partition("=")
        if not sep or not seed or not path or seed in paths:
            parser.error("--scores phải có dạng SEED=PATH, không trùng seed")
        paths[seed] = path
    report = run(args.protocol, args.dataset_root, paths, args.output_dir)
    print(json.dumps(report["worst_seed"], ensure_ascii=False))
    return 0 if report["all_seeds_meet_targets"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
