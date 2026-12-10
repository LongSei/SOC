"""Hiệu chỉnh lại ngưỡng monitor theo model production DEC04 (protocol data/protocols/monitor-dec04-recal.v1.json).

Chạy lại đúng luật chọn ngưỡng của online-monitor.v3 (kênh drift, capture_trace, data_quality) và ttl-drift.v1
(kênh ttl_drift), chỉ thay model chấm trạng thái not_flagged/flagged bằng DEC04 (seed 42, t_R). Không đọc nhãn,
chỉ nạp validation: V_A chọn ngưỡng, ghi file ngưỡng, rồi mới tính trên V_B. Support train dùng lại
``ttl-support.v1.json`` đã commit (không phụ thuộc model).

Cần dataset v2 dựng lại từ raw và bundle DEC04 đúng byte. Chạy trên máy được duyệt, không chạy trên máy cá nhân:
    python -m evaluation.monitor_dec04_recal --dataset-root DS_V2 --bundle-dir BUNDLE --output-dir OUT --commit SHA
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from evaluation import monitor_calibration as mc
from evaluation import monitor_ttl_drift as mtd
from evaluation import online_monitor as om

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "data/protocols/monitor-dec04-recal.v1.json"
REPORT_DIR = ROOT / "evaluation/reports/v1.0.0-A-monitor-dec04-recal"
DATASET_MANIFEST = ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json"
OLD_V3_THRESHOLDS = mc.THRESHOLDS
OLD_V3_REPORT = OLD_V3_THRESHOLDS.parent / "calibration-report.json"
OLD_TTL_THRESHOLDS = mtd.THRESHOLDS
OLD_TTL_REPORT = mtd.REPORT_DIR / "ttl-drift-report.json"
SUPPORT = mtd.SUPPORT
SUPPORT_SHA256 = "333869c5f96c8d6142aac1845bd800aae10cfce15844e3400ed83d5a7eed3f43"
DEC04 = {"model_version": "v0.2.0-baseline-seed-42",
         "manifest_sha256": "0a74d868dcfa5868e17002a42f617b1c315daf635c202caca99a2144e1a43efa",
         "threshold": 0.617296224162088}
EXPECTED_ROWS = {"V_A": 103124, "V_B": 102817}
TTL_HOPS = (-1, -2, -5, -10, 1)
NONINFERIORITY = 0.05
R7_V3 = tuple(mc.PRIMARY) + ("real_P1_to_P2",)
R7_TTL = tuple(f"{case}@{p:g}" for case in ("hop_-1", "hop_-2", "hop_-5", "benign_ttl") for p in mtd.FRACTIONS)
NEW_V3_FILE = "thresholds.drift.dec04.v1.json"
NEW_TTL_FILE = "thresholds.ttl.dec04.v1.json"


# --- Model DEC04 ------------------------------------------------------------------------------
def verify_bundle(bundle_dir: Path) -> str:
    """sha256 của manifest.json phải đúng DEC04; adapter tự kiểm các file còn lại theo manifest."""
    digest = om.sha256(Path(bundle_dir) / "manifest.json")
    if digest != DEC04["manifest_sha256"]:
        raise ValueError(f"Bundle không phải DEC04 đúng byte: manifest sha256 {digest}")
    return digest


class Dec04Scorer(mc.StateScorer):
    """Như ``StateScorer`` nhưng nạp thẳng bundle DEC04 tại t_R, không qua registry của checkout."""

    def __init__(self, bundle_dir: Path):  # noqa: D107 - không gọi __init__ của lớp cha (phân giải registry)
        from ml.adapter import PredictionAdapter

        manifest_sha = verify_bundle(bundle_dir)
        self.adapter = PredictionAdapter(bundle_dir=str(bundle_dir), threshold_override=DEC04["threshold"])
        if self.adapter.model_version != DEC04["model_version"]:
            raise ValueError(f"model_version {self.adapter.model_version} khác DEC04")
        if float(self.adapter.threshold) != DEC04["threshold"]:
            raise ValueError("Ngưỡng khác t_R của DEC04")
        self.info = {"source": "protocol monitor-dec04-recal.v1", "registry": None,
                     "bundle": "ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42",
                     "manifest_sha256": manifest_sha, "model_version": self.adapter.model_version,
                     "threshold": float(self.adapter.threshold), "threshold_source": "DEC04 t_R",
                     "policy_mode": "binary-review"}
        self.errors = 0


# --- Luật chấp nhận ---------------------------------------------------------------------------
def _rate(entry: Optional[Dict[str, Any]], channel: str) -> Optional[float]:
    return ((entry or {}).get(channel) or {}).get("rate")


def old_results(v3_report: Dict[str, Any], ttl_report: Dict[str, Any]) -> Dict[str, Dict[str, Optional[float]]]:
    """Kết quả cũ trên V_B (trạng thái từ ml/bundle) cho các trường hợp của R7 và hai tỷ lệ báo động giả."""
    v3 = v3_report.get("summary_selected", {})
    ttl = ttl_report.get("summary", {})
    out = {"v3": {k: _rate(v3.get(f"V_B/contiguous/{k}"), "any_alarm") for k in R7_V3 + ("null",)},
           "ttl": {k: _rate(ttl.get(f"V_B/{k}"), "ttl_drift_alarm") for k in R7_TTL + ("null",)}}
    return out


def acceptance(v3_summary: Optional[Dict[str, Any]], ttl_summary: Dict[str, Any],
               old: Dict[str, Dict[str, Optional[float]]]) -> Dict[str, Any]:
    if v3_summary is not None:
        v3 = mc.acceptance(v3_summary)
        r1, r3, r4 = (v3["C1_null_false_alarm_le_0.05"], v3["C2_primary_synthetic_detection_ge_0.80"],
                      v3["C3_real_P1_to_P2_detection_ge_0.80"])
    else:
        v3_summary, r1, r3, r4 = {}, False, False, False
    ttl = mtd.acceptance(ttl_summary)
    r2, r5, r6 = (ttl["T3_null_false_alarm_le_0.01"], ttl["T1_hop_minus1_full_detect_ge_0.95"],
                  ttl["T2_benign_ttl_full_detect_ge_0.95"])
    cases = []
    for channel, keys, prefix, field in (("v3", R7_V3, "V_B/contiguous/", "any_alarm"),
                                         ("ttl", R7_TTL, "V_B/", "ttl_drift_alarm")):
        summary = v3_summary if channel == "v3" else ttl_summary
        for k in keys:
            new = _rate(summary.get(prefix + k), field)
            before = old[channel].get(k)
            ok = new is not None and before is not None and new >= before - NONINFERIORITY - 1e-12
            cases.append({"channel": channel, "case": k, "old": before, "new": new,
                          "delta": None if new is None or before is None else round(new - before, 6), "ok": bool(ok)})
    r7 = all(c["ok"] for c in cases)
    rules = {"R1_v3_null_any_alarm_le_0.05": bool(r1), "R2_ttl_null_alarm_le_0.01": bool(r2),
             "R3_v3_S1_S4_detect_ge_0.80": bool(r3), "R4_v3_real_P1_to_P2_ge_0.80": bool(r4),
             "R5_ttl_hop_minus1_full_ge_0.95": bool(r5), "R6_ttl_benign_full_ge_0.95": bool(r6),
             "R7_sensitivity_drop_le_0.05": bool(r7)}
    adopt = all(rules[k] for k in ("R1_v3_null_any_alarm_le_0.05", "R2_ttl_null_alarm_le_0.01",
                                   "R4_v3_real_P1_to_P2_ge_0.80", "R5_ttl_hop_minus1_full_ge_0.95",
                                   "R7_sensitivity_drop_le_0.05"))
    return {**rules, "adopt_new_thresholds": bool(adopt), "r7_cases": cases}


# --- Chạy -------------------------------------------------------------------------------------
def _blocks(frame: pd.DataFrame) -> Tuple[Dict[str, pd.DataFrame], Dict[str, np.ndarray],
                                          Dict[str, Tuple[np.ndarray, np.ndarray]]]:
    blocks = mc.period_blocks(frame)
    nf = {p: b["_nf"].to_numpy(dtype=bool) for p, b in blocks.items()}
    states = {p: (b["_nf"].to_numpy(dtype=bool), b["_fl"].to_numpy(dtype=bool)) for p, b in blocks.items()}
    return blocks, nf, states


def _write_json(path: Path, doc: Dict[str, Any]) -> str:
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return om.sha256(path)


def _compact(summary: Dict[str, Any], field: str, prefix: str) -> Dict[str, Any]:
    return {k[len(prefix):]: {kk: v[field].get(kk) for kk in ("k", "n", "rate", "low", "high")}
            for k, v in summary.items() if k.startswith(prefix)}


def null_table(v3_records: List[Dict[str, Any]], v3_th: Optional[Dict[str, Any]],
               ttl_records: List[Dict[str, Any]], ttl_th: Dict[str, Any]) -> pd.DataFrame:
    keys = ["split", "period", "run", "window"]
    ttl = pd.DataFrame(mtd.window_table(ttl_records, ttl_th))
    if v3_th is None:
        return ttl
    v3 = pd.DataFrame(mc.window_table(v3_records, v3_th))
    v3 = v3.rename(columns={"flagged_share": "v3_flagged_share"})
    return v3.merge(ttl, on=keys, how="outer", validate="one_to_one")


def recalibrate(val: pd.DataFrame, columns: List[str], scorer: Any, support_doc: Dict[str, Any], output_dir: Path,
                commit: str = "unknown", expected_rows: Optional[Dict[str, int]] = EXPECTED_ROWS,
                old_v3_report: Optional[Dict[str, Any]] = None, old_ttl_report: Optional[Dict[str, Any]] = None,
                provenance: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """``val`` là validation với ``_record_id`` và ``_stime``. Ngưỡng ghi ra file trước khi chạm V_B."""
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Choose a new output directory")
    started = time.time()
    val = val.copy()
    val["_nf"], val["_fl"] = mtd.score_states(scorer, val, columns)
    par = mc.parity(val["_record_id"])
    sets = {"V_A": val.loc[par == 0], "V_B": val.loc[par == 1]}
    counts = {k: int(len(v)) for k, v in sets.items()}
    if expected_rows and counts != expected_rows:
        raise ValueError(f"V_A/V_B lệch số dòng: {counts}")
    support = mtd.Support(support_doc)
    old_v3_report = old_v3_report if old_v3_report is not None else json.loads(OLD_V3_REPORT.read_text("utf-8"))
    old_ttl_report = old_ttl_report if old_ttl_report is not None else json.loads(OLD_TTL_REPORT.read_text("utf-8"))
    old_v3_th = mc.load_thresholds(OLD_V3_THRESHOLDS)
    old_ttl_th = json.loads(OLD_TTL_THRESHOLDS.read_text("utf-8"))["selected"]
    protocol_sha = om.sha256(PROTOCOL)

    # Bước 1: chỉ V_A. Chọn ngưỡng v3 và khóa ngưỡng TTL, ghi file trước khi chạm V_B.
    blocks, nf, states = _blocks(sets["V_A"])
    v3_va, meta_v3_va = mc.run_family(blocks, nf, columns, "V_A", "contiguous", scorer, True)
    cal = mc.calibrate([r for r in v3_va if r["case"] == "null"], [r for r in v3_va if r["case"] in mc.PRIMARY])
    v3_th = cal["selected"]
    ttl_null_va, meta_ttl_va = mtd.run_split(blocks, states, columns, "V_A", support, None, False, None)
    ttl_th = mtd.lock_thresholds([r["features"] for r in ttl_null_va])
    output_dir.mkdir(parents=True)
    common = {"protocol": str(PROTOCOL.relative_to(ROOT)), "protocol_sha256": protocol_sha, "commit": commit,
              "reference_size": mc.REFERENCE_SIZE, "window": mc.WINDOW, "state_model": scorer.info,
              "status": "khóa trên V_A trước khi tính V_B; dùng được chỉ khi report ghi adopt_new_thresholds = true"}
    frozen = {
        NEW_V3_FILE: _write_json(output_dir / NEW_V3_FILE, {**common, "selected": v3_th,
                                                           "replaces_for_dec04": str(OLD_V3_THRESHOLDS.relative_to(ROOT))}),
        NEW_TTL_FILE: _write_json(output_dir / NEW_TTL_FILE, {**common, "selected": ttl_th,
                                                             "support_file": str(SUPPORT.relative_to(ROOT)),
                                                             "support_min_count": mtd.SUPPORT_MIN_COUNT,
                                                             "replaces_for_dec04": str(OLD_TTL_THRESHOLDS.relative_to(ROOT)),
                                                             "locked_on": f"V_A null liên tiếp, {len(ttl_null_va)} cửa sổ"}),
    }
    locked_at = round(time.time() - started, 1)
    print(json.dumps({"locked": {"v3": v3_th, "ttl": {k: v["threshold"] for k, v in ttl_th["features"].items()}}},
                     ensure_ascii=False), flush=True)

    # Bước 2: V_B (kiểm) với ngưỡng đã ghi.
    blocks, nf, states = _blocks(sets["V_B"])
    v3_vb, meta_v3_vb = mc.run_family(blocks, nf, columns, "V_B", "contiguous", scorer, True)
    ttl_vb, meta_ttl_vb = mtd.run_split(blocks, states, columns, "V_B", support, scorer, True, None,
                                        items=mtd.perturbations(TTL_HOPS))
    v3_records = v3_va + v3_vb
    v3_summary = mc.summarize(v3_records, v3_th) if v3_th is not None else None
    ttl_summary = mtd.summarize(ttl_null_va + ttl_vb, ttl_th)
    old = old_results(old_v3_report, old_ttl_report)
    acc = acceptance(v3_summary, ttl_summary, old)
    old_on_dec04 = {"v3": _compact(mc.summarize(v3_vb, old_v3_th), "any_alarm", "V_B/contiguous/") if old_v3_th else None,
                    "ttl": _compact(mtd.summarize(ttl_vb, old_ttl_th), "ttl_drift_alarm", "V_B/")}
    report = {
        "protocol": common["protocol"], "protocol_sha256": protocol_sha, "commit": commit, "labels_read": False,
        "splits_loaded": ["validation"], "provenance": provenance or {}, "rows": counts,
        "state_model": {**scorer.info, "scoring_errors": scorer.errors},
        "not_flagged_share": {k: round(float(v["_nf"].mean()), 6) for k, v in sets.items()},
        "flagged_share": {k: round(float(v["_fl"].mean()), 6) for k, v in sets.items()},
        "construction": {"v3": {"V_A": meta_v3_va, "V_B": meta_v3_vb}, "ttl": {"V_A": meta_ttl_va, "V_B": meta_ttl_vb}},
        "frozen_threshold_files_sha256": frozen, "locked_at_seconds": locked_at,
        "thresholds": {"v3": {"old": old_v3_th, "new": v3_th}, "ttl": {"old": old_ttl_th, "new": ttl_th}},
        "v3_calibration_candidates": cal["candidates"],
        "old_results_V_B": old, "acceptance": acc,
        "v3_summary": ({k: v for k, v in v3_summary.items() if k.startswith("V_B/") or k == "V_A/contiguous/null"}
                       if v3_summary else None),
        "ttl_summary": ttl_summary, "old_thresholds_on_dec04_windows_V_B": old_on_dec04,
        "drift_only_detection_V_B": ({k[len("V_B/contiguous/"):]: v["drift_alarm"]["rate"]
                                      for k, v in v3_summary.items() if k.startswith("V_B/contiguous/")}
                                     if v3_summary else None),
        "elapsed_seconds": round(time.time() - started, 1),
    }
    _write_json(output_dir / "recal-report.json", report)
    null_table(v3_records, v3_th, ttl_null_va + ttl_vb, ttl_th).to_csv(output_dir / "null-windows.csv", index=False,
                                                                        lineterminator="\n")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    print(json.dumps({k: v for k, v in acc.items() if k != "r7_cases"}, ensure_ascii=False))
    return report


# --- Báo cáo ----------------------------------------------------------------------------------
def _fmt(x: Any) -> str:
    if x is None:
        return "-"
    if isinstance(x, float):
        return f"{x:.4f}".rstrip("0").rstrip(".") if x != 0 else "0"
    return str(x)


def _wilson_cell(e: Optional[Dict[str, Any]]) -> str:
    if not e or e.get("n") in (None, 0):
        return "-"
    return f"{e['k']}/{e['n']} ({_fmt(e['rate'])}) [{_fmt(e['low'])}; {_fmt(e['high'])}]"


def summary_markdown(report: Dict[str, Any]) -> str:
    acc = report["acceptance"]
    th = report["thresholds"]
    sm = report["state_model"]
    v3s = report.get("v3_summary") or {}
    ttls = report["ttl_summary"]
    old = report["old_results_V_B"]
    od = report["old_thresholds_on_dec04_windows_V_B"]
    yes = lambda b: "đạt" if b else "không đạt"  # noqa: E731
    lines = ["# Hiệu chỉnh lại ngưỡng monitor theo DEC04 (monitor-dec04-recal.v1)", "",
             f"Protocol `{report['protocol']}` (sha256 `{report['protocol_sha256']}`), commit `{report['commit']}`. "
             f"Model trạng thái `{sm['model_version']}`, t_R {sm['threshold']}, manifest `{sm['manifest_sha256'][:12]}...`. "
             "Chỉ nạp validation; không đọc nhãn, không dùng train hay test.", "",
             f"Số dòng: V_A {report['rows']['V_A']}, V_B {report['rows']['V_B']}. Tỷ lệ flagged: "
             f"V_A {report['flagged_share']['V_A']}, V_B {report['flagged_share']['V_B']}. Lỗi chấm: {sm['scoring_errors']}.", "",
             "## Luật chấp nhận (khai báo trước)", "", "| Luật | Kết quả |", "|---|---|"]
    for k, v in acc.items():
        if k not in ("r7_cases", "adopt_new_thresholds"):
            lines.append(f"| {k} | {yes(v)} |")
    lines += ["", f"Đề xuất dùng ngưỡng mới (R1, R2, R4, R5, R7): **{'có' if acc['adopt_new_thresholds'] else 'không'}**.", "",
              "## Ngưỡng cũ (ml/bundle, 0,85) và mới (DEC04)", "", "| Kênh | Tham số | Cũ | Mới |", "|---|---|---|---|"]
    o3, n3 = th["v3"]["old"] or {}, th["v3"]["new"] or {}
    for key in ("variant", "drift_threshold", "missing_threshold", "dq_step"):
        lines.append(f"| v3 | {key} | {_fmt(o3.get(key))} | {_fmt(n3.get(key))} |")
    for f, spec in th["ttl"]["new"]["features"].items():
        before = th["ttl"]["old"]["features"].get(f, {}).get("threshold")
        lines.append(f"| ttl_drift | {f} ({spec['direction']}) | {_fmt(before) if before is not None else 'tắt'} | "
                     f"{_fmt(spec['threshold']) if spec['threshold'] is not None else 'tắt'} |")
    lines += ["", "## Báo động giả trên cửa sổ null V_B", "",
              "| Kênh | Ngưỡng mới, cửa sổ DEC04 | Ngưỡng cũ, cửa sổ DEC04 (mô tả) | Kết quả cũ (ml/bundle) | Mức |",
              "|---|---|---|---:|---:|",
              f"| v3 any_alarm | {_wilson_cell((v3s.get('V_B/contiguous/null') or {}).get('any_alarm'))} | "
              f"{_wilson_cell((od.get('v3') or {}).get('null'))} | {_fmt(old['v3'].get('null'))} | 0,05 |",
              f"| ttl_drift | {_wilson_cell((ttls.get('V_B/null') or {}).get('ttl_drift_alarm'))} | "
              f"{_wilson_cell(od['ttl'].get('null'))} | {_fmt(old['ttl'].get('null'))} | 0,01 |", "",
              "## Độ nhạy trên V_B (R7: giảm tối đa 0,05 so với kết quả cũ)", "",
              "| Kênh | Biến đổi | Mới [Wilson 95%] | Cũ | Chênh | R7 |", "|---|---|---|---:|---:|---|"]
    for c in acc["r7_cases"]:
        e = (v3s.get(f"V_B/contiguous/{c['case']}") or {}).get("any_alarm") if c["channel"] == "v3" \
            else (ttls.get(f"V_B/{c['case']}") or {}).get("ttl_drift_alarm")
        lines.append(f"| {c['channel']} | {c['case']} | {_wilson_cell(e)} | {_fmt(c['old'])} | {_fmt(c['delta'])} | "
                     f"{yes(c['ok'])} |")
    lines += ["", "## Mô tả thêm (không thuộc luật)", "", "| Kênh | Biến đổi | Mới [Wilson 95%] |", "|---|---|---|"]
    r7 = {(c["channel"], c["case"]) for c in acc["r7_cases"]}
    for k, v in v3s.items():
        case = k[len("V_B/contiguous/"):]
        if k.startswith("V_B/contiguous/") and case != "null" and ("v3", case) not in r7:
            lines.append(f"| v3 | {case} | {_wilson_cell(v['any_alarm'])} |")
    for k, v in ttls.items():
        case = k[len("V_B/"):]
        if k.startswith("V_B/") and case != "null" and ("ttl", case) not in r7:
            lines.append(f"| ttl_drift | {case} | {_wilson_cell(v['ttl_drift_alarm'])} |")
    return "\n".join(lines) + "\n"


# --- CLI --------------------------------------------------------------------------------------
def load_validation(dataset_root: Path) -> Tuple[pd.DataFrame, List[str], Dict[str, Any]]:
    """Chỉ validation; hash phải khớp manifest đã commit của dataset v2."""
    dataset_root = Path(dataset_root)
    local = json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))
    committed = json.loads(DATASET_MANIFEST.read_text(encoding="utf-8-sig"))
    for name in ("validation_features.csv", "validation_ids.csv", "validation_metadata.csv"):
        if local["artifacts"][name]["sha256"] != committed["artifacts"][name]["sha256"]:
            raise ValueError(f"{name}: manifest dataset khác bản đã commit")
    columns = list(committed["feature_columns"])
    val = mc.load_split(dataset_root, "validation", columns)
    return val, columns, {"dataset_manifest_sha256": om.sha256(dataset_root / "split_manifest.json"),
                          "validation_hashes": "khớp data/reports/unsw-nb15-dataset-v2/split_manifest.json"}


def run(dataset_root: Path, bundle_dir: Path, output_dir: Path, commit: str) -> int:
    if om.sha256(SUPPORT) != SUPPORT_SHA256:
        raise ValueError("ttl-support.v1.json khác bản protocol khai báo")
    scorer = Dec04Scorer(bundle_dir)
    val, columns, provenance = load_validation(dataset_root)
    support_doc = json.loads(SUPPORT.read_text(encoding="utf-8"))
    report = recalibrate(val, columns, scorer, support_doc, output_dir, commit, provenance=provenance)
    return 0 if report else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataset-root", type=Path, required=True)
    p.add_argument("--bundle-dir", type=Path, required=True, help="Bundle DEC04 đúng byte")
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--commit", default="unknown")
    a = p.parse_args(argv)
    return run(a.dataset_root, a.bundle_dir, a.output_dir, a.commit)


if __name__ == "__main__":
    raise SystemExit(main())
