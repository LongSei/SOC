"""Precision của alert DEC04 theo tỷ lệ attack (ngoại suy giữ TPR/FPR validation cố định).

Protocol: data/protocols/base-rate-precision.v1.json. Chỉ validation, không mở test, không chấm lại model:
đọc score có sẵn của B, ground truth và stime (từ raw qua source_file/source_row) để gán đợt P1/P2.
CI cụm lấy từ report K5 (#159). Nhãn chỉ dùng trong evaluator.

    python -m evaluation.base_rate_precision --raw-root RAW --cluster-ci K5_JSON --output-dir OUT
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "data/protocols/base-rate-precision.v1.json"
VALIDATION_DIR = "ml/reports/v0.4.0-B-error-analysis-fixed/validation"
DEFAULT_SCORES = f"{VALIDATION_DIR}/scores/baseline/seed-42.csv"
DEFAULT_IDS = f"{VALIDATION_DIR}/validation_ids.csv"
DEFAULT_GROUND_TRUTH = f"{VALIDATION_DIR}/validation_ground_truth.csv"
SOURCE_MANIFEST = "data/manifests/unsw-nb15-kaggle-v1/file_manifest.csv"
RAW_FILES = ("UNSW-NB15_1.csv", "UNSW-NB15_2.csv", "UNSW-NB15_3.csv", "UNSW-NB15_4.csv")
# Chỉ số cột 0-based trong raw không header (NUSW-NB15_features.csv: srcip 1, dstip 3, stime 29).
RAW_COLUMNS = {"srcip": 0, "dstip": 2, "stime": 28}
EXPECTED_INPUT_SHA256 = {
    "scores": "f324ebccfdce8c62a2c76fc9bd8db34d8a6a1b842b8f5057da4258da5246f5f2",
    "ids": "ddb23566cac37005d2cdf3cf1203e251cbc01aacf9a19c86419867ae2f6f212c",
    "ground_truth": "f9cf99359b377722cd1c795ac2e82451d7b838737f457ce077c974528b563eee",
    "cluster_ci": "0fc55391008afab25bba0bcb39277e877462b5a9063698cce041cfcac97196ea",
}
T_R = 0.617296224162088
PERIOD_BOUNDARY = pd.Timestamp("2015-02-01", tz="UTC")
PI_VALUES: Sequence[Any] = ("observed", 0.1, 0.05, 0.01, 0.005, 0.001, 0.0001)
FLOWS_PER_DAY = 1_000_000
Z95 = 1.959963984540054
CLUSTER_SCHEMES = ("time15", "session")
SUBSETS = ("V_B", "V_A", "validation_all")
PERIODS = ("all", "P1", "P2")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=REPO_ROOT).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def wilson(successes: int, total: int) -> Optional[List[float]]:
    if total <= 0:
        return None
    p = successes / total
    denominator = 1 + Z95 * Z95 / total
    centre = (p + Z95 * Z95 / (2 * total)) / denominator
    half = Z95 * math.sqrt(p * (1 - p) / total + Z95 * Z95 / (4 * total * total)) / denominator
    return [max(0.0, centre - half), min(1.0, centre + half)]


def precision_at(tpr: float, fpr: float, pi: float) -> Optional[float]:
    """precision(pi) = TPR*pi / (TPR*pi + FPR*(1-pi))."""
    numerator = tpr * pi
    denominator = numerator + fpr * (1.0 - pi)
    return None if denominator <= 0 else numerator / denominator


def fp_per_tp(tpr: float, fpr: float, pi: float) -> Optional[float]:
    tp = tpr * pi
    return None if tp <= 0 else fpr * (1.0 - pi) / tp


def per_day(tpr: float, fpr: float, pi: float, flows: int = FLOWS_PER_DAY) -> Dict[str, float]:
    tp, fp = flows * tpr * pi, flows * fpr * (1.0 - pi)
    return {"alerts": tp + fp, "tp": tp, "fp": fp}


def precision_interval(tpr_ci: Optional[Sequence[float]], fpr_ci: Optional[Sequence[float]],
                       pi: float) -> Optional[List[float]]:
    """Khoảng bảo thủ ghép cận: thấp = (TPR thấp, FPR cao), cao = (TPR cao, FPR thấp)."""
    if tpr_ci is None or fpr_ci is None:
        return None
    low, high = precision_at(tpr_ci[0], fpr_ci[1], pi), precision_at(tpr_ci[1], fpr_ci[0], pi)
    return None if low is None or high is None else [low, high]


def validation_half(record_ids: Iterable[str]) -> np.ndarray:
    """V_A/V_B theo docs/decisions.yaml: sha256(record_id) mod 2, chẵn V_A."""
    return np.asarray(["V_A" if int(hashlib.sha256(str(r).encode("utf-8")).hexdigest(), 16) % 2 == 0 else "V_B"
                       for r in record_ids], dtype=object).astype(str)


def period_of(stime: pd.Series) -> np.ndarray:
    """P1/P2 theo ngày UTC của stime (giây epoch), mốc 2015-02-01; không đọc được là unknown."""
    seconds = pd.to_numeric(pd.Series(stime).astype("string").str.strip(), errors="coerce")
    moments = pd.to_datetime(seconds, unit="s", utc=True, errors="coerce")
    out = np.where(moments < PERIOD_BOUNDARY, "P1", "P2").astype(object)
    out[moments.isna().to_numpy()] = "unknown"
    return out.astype(str)


def read_raw_columns(raw_root: Path, columns: Dict[str, int] = RAW_COLUMNS, verify: bool = True,
                     manifest_path: Optional[Path] = None, files: Sequence[str] = RAW_FILES) -> pd.DataFrame:
    """Đọc vài cột từ raw không header, kèm source_file/source_row 1-based như data/prepare_split.py."""
    expected: Dict[str, str] = {}
    if verify:
        manifest = pd.read_csv(manifest_path or REPO_ROOT / SOURCE_MANIFEST)
        expected = dict(zip(manifest.file, manifest.sha256))
    names = sorted(columns, key=columns.get)
    frames = []
    for name in files:
        path = Path(raw_root) / name
        if verify and sha256_file(path) != expected.get(name):
            raise ValueError(f"Raw checksum mismatch: {name}")
        frame = pd.read_csv(path, header=None, usecols=[columns[c] for c in names], dtype=str,
                            keep_default_na=False, encoding="utf-8")
        frame.columns = names
        frame.insert(0, "source_row", np.arange(1, len(frame) + 1, dtype=np.int64))
        frame.insert(0, "source_file", name)
        frames.append(frame)
    raw = pd.concat(frames, ignore_index=True)
    for column in names:
        raw[column] = raw[column].str.strip()
    return raw


def load_validation(scores_path: Path, ids_path: Path, ground_truth_path: Path, raw: pd.DataFrame) -> pd.DataFrame:
    """Một dòng mỗi record validation: score, label, half, period và cột raw (srcip/dstip/stime)."""
    scores = pd.read_csv(scores_path, dtype={"record_id": str})
    ids = pd.read_csv(ids_path, dtype={"record_id": str, "source_file": str, "source_row": np.int64})
    truth = pd.read_csv(ground_truth_path, dtype={"record_id": str, "attack_cat": str})
    if not (len(scores) == len(ids) == len(truth)):
        raise ValueError("Scores, IDs and ground truth differ in length")
    if not (scores.record_id.equals(ids.record_id) and ids.record_id.equals(truth.record_id)):
        raise ValueError("Record order differs between scores, IDs and ground truth")
    joined = ids.merge(raw, on=["source_file", "source_row"], how="left", validate="one_to_one")
    if not joined.record_id.equals(ids.record_id):
        raise ValueError("Join changed record order")
    missing = int(joined["stime"].isna().sum())
    if missing:
        raise ValueError(f"{missing} validation rows not found in raw; no approximate join")
    frame = pd.DataFrame({
        "record_id": ids.record_id,
        "score": scores.score.to_numpy(dtype=float),
        "label": truth.label.to_numpy(dtype=int),
        "half": validation_half(ids.record_id),
        "period": period_of(joined["stime"]),
    })
    for column in [c for c in joined.columns if c not in ("record_id", "source_file", "source_row")]:
        frame[column] = joined[column].to_numpy()
    return frame


def count_block(scores: np.ndarray, labels: np.ndarray, threshold: float = T_R) -> Dict[str, Any]:
    alert = scores >= threshold
    attacks, benign = int(np.sum(labels == 1)), int(np.sum(labels == 0))
    tp, fp = int(np.sum(alert & (labels == 1))), int(np.sum(alert & (labels == 0)))
    return {"rows": int(len(labels)), "attacks": attacks, "benign": benign, "tp": tp, "fp": fp,
            "alerts": tp + fp, "ties_at_threshold": int(np.sum(scores == threshold)),
            "observed_pi": attacks / len(labels) if len(labels) else None,
            "tpr": tp / attacks if attacks else None, "fpr": fp / benign if benign else None,
            "tpr_wilson_95": wilson(tp, attacks), "fpr_wilson_95": wilson(fp, benign)}


def cluster_ci_from_k5(report: Dict[str, Any], seed: str = "42",
                       schemes: Sequence[str] = CLUSTER_SCHEMES) -> Dict[str, Dict[str, Any]]:
    """Bao CI 95% của các sơ đồ cụm K5 (frozen_dec04, một seed): cận dưới nhỏ nhất, cận trên lớn nhất."""
    out: Dict[str, Dict[str, Any]] = {}
    for metric in ("recall_tR", "fpr_tR", "fpr_tR_P1", "fpr_tR_P2"):
        points, lows, highs, by_scheme = [], [], [], {}
        for scheme in schemes:
            entry = report["summaries"][scheme]["full"]["frozen_dec04"][metric]["per_seed"][seed]
            points.append(float(entry["point"]))
            lows.append(float(entry["ci_95"][0]))
            highs.append(float(entry["ci_95"][1]))
            by_scheme[scheme] = [float(entry["ci_95"][0]), float(entry["ci_95"][1])]
        iid = report["summaries"]["iid"]["full"]["frozen_dec04"][metric]["per_seed"][seed]["ci_95"]
        out[metric] = {"point": points[0], "points_by_scheme": dict(zip(schemes, points)),
                       "ci_95_envelope": [min(lows), max(highs)], "ci_95_by_scheme": by_scheme,
                       "iid_bootstrap_ci_95": [float(iid[0]), float(iid[1])]}
    if report["settings"]["frozen_dec04"]["t_R"] != T_R:
        raise ValueError("K5 frozen t_R differs from DEC04 t_R")
    return out


def _cluster_for(subset: str, period: str, cluster: Optional[Dict[str, Dict[str, Any]]]):
    """CI cụm chỉ có cho V_B: recall gộp; FPR gộp, P1, P2."""
    if cluster is None or subset != "V_B":
        return None, None
    tpr = cluster["recall_tR"]["ci_95_envelope"] if period == "all" else None
    fpr_key = {"all": "fpr_tR", "P1": "fpr_tR_P1", "P2": "fpr_tR_P2"}[period]
    return tpr, cluster[fpr_key]["ci_95_envelope"]


def consistency_check(blocks: Dict[str, Dict[str, Any]], cluster: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    pairs = {"recall_tR": blocks["V_B|all"]["tpr"], "fpr_tR": blocks["V_B|all"]["fpr"],
             "fpr_tR_P1": blocks["V_B|P1"]["fpr"], "fpr_tR_P2": blocks["V_B|P2"]["fpr"]}
    diffs = {k: abs(v - cluster[k]["point"]) for k, v in pairs.items()}
    ok = all(d <= 1e-12 for d in diffs.values())
    if not ok:
        raise ValueError(f"V_B counts disagree with K5 points: {diffs}")
    return {"max_abs_diff": max(diffs.values()), "passed": ok}


def build_table(frame: pd.DataFrame, cluster: Optional[Dict[str, Dict[str, Any]]],
                threshold: float = T_R, pi_values: Sequence[Any] = PI_VALUES,
                flows: int = FLOWS_PER_DAY) -> Dict[str, Any]:
    scores, labels = frame.score.to_numpy(dtype=float), frame.label.to_numpy(dtype=int)
    half, period = frame.half.to_numpy(dtype=str), frame.period.to_numpy(dtype=str)
    blocks: Dict[str, Dict[str, Any]] = {}
    rows: List[Dict[str, Any]] = []
    for subset in SUBSETS:
        in_subset = np.ones(len(frame), dtype=bool) if subset == "validation_all" else half == subset
        for per in PERIODS:
            mask = in_subset if per == "all" else in_subset & (period == per)
            block = count_block(scores[mask], labels[mask], threshold)
            tpr_cl, fpr_cl = _cluster_for(subset, per, cluster)
            block["tpr_cluster_95"], block["fpr_cluster_95"] = tpr_cl, fpr_cl
            blocks[f"{subset}|{per}"] = block
            if block["tpr"] is None or block["fpr"] is None:
                continue
            for raw_pi in pi_values:
                pi = block["observed_pi"] if raw_pi == "observed" else float(raw_pi)
                tpr, fpr = block["tpr"], block["fpr"]
                p_iid = precision_interval(block["tpr_wilson_95"], block["fpr_wilson_95"], pi)
                # Recall P1/P2 không có CI cụm: dùng Wilson cho TPR, CI cụm cho FPR.
                p_cl = precision_interval(tpr_cl or block["tpr_wilson_95"], fpr_cl, pi) if fpr_cl else None
                day = per_day(tpr, fpr, pi, flows)
                rows.append({
                    "subset": subset, "period": per, "pi_label": str(raw_pi), "pi": pi,
                    "attacks": block["attacks"], "benign": block["benign"], "tp": block["tp"], "fp": block["fp"],
                    "tpr": tpr, "fpr": fpr,
                    "precision": precision_at(tpr, fpr, pi),
                    "precision_iid_95": p_iid, "precision_cluster_95": p_cl,
                    "fp_per_tp": fp_per_tp(tpr, fpr, pi),
                    "fp_per_tp_iid_95": [1 / p_iid[1] - 1, 1 / p_iid[0] - 1] if p_iid else None,
                    "fp_per_tp_cluster_95": [1 / p_cl[1] - 1, 1 / p_cl[0] - 1] if p_cl else None,
                    "alerts_per_day": day["alerts"], "tp_per_day": day["tp"], "fp_per_day": day["fp"],
                    "fp_per_day_iid_95": [flows * b * (1 - pi) for b in block["fpr_wilson_95"]],
                    "fp_per_day_cluster_95": [flows * b * (1 - pi) for b in fpr_cl] if fpr_cl else None,
                })
    return {"blocks": blocks, "rows": rows}


def _fmt_pct(value: Optional[float], digits: int = 2) -> str:
    return "n/a" if value is None else f"{100 * value:.{digits}f}%".replace(".", ",")


def _fmt_ci(ci: Optional[Sequence[float]], digits: int = 2) -> str:
    return "n/a" if not ci else f"[{_fmt_pct(ci[0], digits)}; {_fmt_pct(ci[1], digits)}]"


def _fmt_num(value: Optional[float], digits: int = 1) -> str:
    if value is None:
        return "n/a"
    text = f"{value:,.{digits}f}"
    return text.replace(",", " ").replace(".", ",")


def _fmt_range(ci: Optional[Sequence[float]], digits: int = 1) -> str:
    return "n/a" if not ci else f"[{_fmt_num(ci[0], digits)}; {_fmt_num(ci[1], digits)}]"


def render_markdown(report: Dict[str, Any]) -> str:
    lines = ["# Precision theo tỷ lệ attack (DEC04 seed 42, t_R)", "",
             f"Protocol `{PROTOCOL}`. Ngoại suy toán học giữ TPR và FPR của validation cố định; mạng thật có FPR khác.",
             "Khoảng precision ghép cận TPR/FPR (bảo thủ, không phải CI đồng thời). CI cụm: bao time15 và session của K5 (#159).",
             "", "## Mẫu số", "", "| Tập | Đợt | Attack | Benign | TP | FP | TPR (Wilson) | FPR (Wilson) | FPR CI cụm |",
             "|---|---|---|---|---|---|---|---|---|"]
    for key, b in report["blocks"].items():
        subset, per = key.split("|")
        lines.append(f"| {subset} | {per} | {b['attacks']} | {b['benign']} | {b['tp']} | {b['fp']} | "
                     f"{_fmt_pct(b['tpr'])} {_fmt_ci(b['tpr_wilson_95'])} | {_fmt_pct(b['fpr'], 3)} "
                     f"{_fmt_ci(b['fpr_wilson_95'], 3)} | {_fmt_ci(b['fpr_cluster_95'], 3)} |")
    for subset, per in (("V_B", "all"), ("V_B", "P1"), ("V_B", "P2"), ("validation_all", "all")):
        lines += ["", f"## {subset}, đợt {per}", "",
                  "| pi | Precision | CI Wilson | CI cụm | FP / 1 alert đúng | (CI cụm) | Alert/ngày | FP/ngày (CI cụm) |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in report["rows"]:
            if r["subset"] != subset or r["period"] != per:
                continue
            label = f"{_fmt_pct(r['pi'], 2)} (quan sát)" if r["pi_label"] == "observed" else _fmt_pct(r["pi"], 2)
            lines.append(f"| {label} | {_fmt_pct(r['precision'])} | {_fmt_ci(r['precision_iid_95'])} | "
                         f"{_fmt_ci(r['precision_cluster_95'])} | {_fmt_num(r['fp_per_tp'], 2)} | "
                         f"{_fmt_range(r['fp_per_tp_cluster_95'], 2)} | {_fmt_num(r['alerts_per_day'], 0)} | "
                         f"{_fmt_num(r['fp_per_day'], 0)} {_fmt_range(r['fp_per_day_cluster_95'], 0)} |")
    return "\n".join(lines) + "\n"


def write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    if not rows:
        return
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v) if isinstance(v, list) else v for k, v in row.items()})


def check_inputs(paths: Dict[str, Path]) -> Dict[str, str]:
    actual = {name: sha256_file(path) for name, path in paths.items()}
    for name, digest in actual.items():
        if digest != EXPECTED_INPUT_SHA256[name]:
            raise ValueError(f"Input checksum mismatch: {name}")
    return actual


def run(raw_root: Path, cluster_ci: Path, output_dir: Path, scores: Path, ids: Path, ground_truth: Path,
        commit: str = "unknown") -> Dict[str, Any]:
    inputs = check_inputs({"scores": scores, "ids": ids, "ground_truth": ground_truth, "cluster_ci": cluster_ci})
    raw = read_raw_columns(raw_root, {"stime": RAW_COLUMNS["stime"]})
    frame = load_validation(scores, ids, ground_truth, raw)
    cluster = cluster_ci_from_k5(json.loads(Path(cluster_ci).read_text(encoding="utf-8")))
    table = build_table(frame, cluster)
    report = {
        "protocol": PROTOCOL, "protocol_sha256": sha256_file(REPO_ROOT / PROTOCOL), "code_commit": commit,
        "test_split_accessed": False, "threshold_t_R": T_R, "flows_per_day": FLOWS_PER_DAY,
        "input_sha256": inputs, "period_unknown_rows": int(np.sum(frame.period == "unknown")),
        "cluster_ci_k5": cluster, "consistency_with_k5": consistency_check(table["blocks"], cluster),
        "blocks": table["blocks"], "rows": table["rows"],
        "note": "Ngoại suy giữ TPR/FPR validation cố định; mạng thật có FPR khác.",
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "base-rate-precision.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                         encoding="utf-8")
    write_csv(output_dir / "base-rate-precision.csv", table["rows"])
    (output_dir / "base-rate-precision.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw-root", type=Path, required=True)
    parser.add_argument("--cluster-ci", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--scores", type=Path, default=REPO_ROOT / DEFAULT_SCORES)
    parser.add_argument("--ids", type=Path, default=REPO_ROOT / DEFAULT_IDS)
    parser.add_argument("--ground-truth", type=Path, default=REPO_ROOT / DEFAULT_GROUND_TRUTH)
    parser.add_argument("--commit", default=None)
    args = parser.parse_args()
    report = run(args.raw_root, args.cluster_ci, args.output_dir, args.scores, args.ids, args.ground_truth,
                 commit=args.commit or git_commit())
    vb = report["blocks"]["V_B|all"]
    print(json.dumps({"V_B": {k: vb[k] for k in ("attacks", "benign", "tp", "fp", "tpr", "fpr")},
                      "consistency_with_k5": report["consistency_with_k5"]}, indent=2))


if __name__ == "__main__":
    main()
