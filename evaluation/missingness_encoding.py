"""Kiểm giả thuyết mã hóa ô trống của 3 cột hay thiếu (protocol missingness-encoding-check.v1).

    python -m evaluation.missingness_encoding --raw-root RAW --dataset-root DS_V2 --output-dir OUT

Chỉ đọc dữ liệu, không fit gì. Luật kết luận khai báo trước trong
`data/protocols/missingness-encoding-check.v1.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import yaml

from data.prepare_split import read_sources

ROOT = Path(__file__).resolve().parents[1]
PREPARE_PROTOCOL = ROOT / "data/protocols/unsw-nb15-prepare-split.v2.yaml"
CHECK_PROTOCOL = ROOT / "data/protocols/missingness-encoding-check.v1.json"
COLUMNS = ("ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd")
SCOPE = {"ct_flw_http_mthd": ("http",), "is_ftp_login": ("ftp", "ftp-data"), "ct_ftp_cmd": ("ftp", "ftp-data")}
EPS = 1e-4
WINDOW = 10_000


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def classify(tokens: pd.Series) -> Dict[str, pd.Series]:
    tok = tokens.astype("string").str.strip()
    blank = tok.eq("").fillna(True)
    num = pd.to_numeric(tok.where(~blank), errors="coerce")
    zero = num.eq(0).fillna(False)
    positive = num.gt(0).fillna(False)
    return {"blank": blank, "zero": zero, "positive": positive, "other": ~(blank | zero | positive), "num": num}


def counts(kind: Dict[str, pd.Series], mask: pd.Series) -> Dict[str, Any]:
    rows = int(mask.sum())
    out: Dict[str, Any] = {"rows": rows}
    for key in ("blank", "zero", "positive", "other"):
        value = int((kind[key] & mask).sum())
        out[key] = value
        out[f"{key}_share"] = round(value / rows, 6) if rows else None
    return out


def psi_counts(a: Dict[str, int], b: Dict[str, int]) -> float:
    keys = sorted(set(a) | set(b), key=float)
    ta, tb = sum(a.values()), sum(b.values())
    if not ta or not tb:
        return float("nan")
    total = 0.0
    for k in keys:
        p = a.get(k, 0) / ta + EPS
        q = b.get(k, 0) / tb + EPS
        total += (p - q) * np.log(p / q)
    return round(float(total), 6)


def raw_stats(raw_root: Path) -> Dict[str, Any]:
    protocol = yaml.safe_load(PREPARE_PROTOCOL.read_text(encoding="utf-8-sig"))
    raw, sources, _, checksums = read_sources(raw_root, protocol)
    service = raw["service"].astype("string").str.strip()
    stime = pd.to_numeric(raw["stime"].astype("string").str.strip(), errors="coerce")
    day = pd.to_datetime(stime, unit="s", utc=True, errors="coerce").dt.strftime("%Y-%m-%d").fillna("unknown")
    files = list(protocol["raw_files"])
    day_sizes = day.value_counts()
    days = [d for d, n in day_sizes.items() if n >= 1000]
    result: Dict[str, Any] = {"raw_checksums_verified": sorted(checksums), "rows": int(len(raw)),
                              "days": {d: int(day_sizes[d]) for d in days},
                              "file_by_day": {f: {d: int(((sources.source_file == f) & (day == d)).sum()) for d in days}
                                              for f in files},
                              "columns": {}}
    for col in COLUMNS:
        kind = classify(raw[col])
        scope = service.isin(SCOPE[col])
        everything = pd.Series(True, index=raw.index)
        entry: Dict[str, Any] = {"all": counts(kind, everything), "scope_services": list(SCOPE[col]),
                                 "by_file": {}, "by_day": {}, "positive_values_by_day": {}}
        for f in files:
            m = (sources.source_file == f).to_numpy()
            m = pd.Series(m, index=raw.index)
            entry["by_file"][f] = {"all": counts(kind, m), "in_scope": counts(kind, m & scope)}
        for d in days:
            m = day.eq(d)
            entry["by_day"][d] = {"all": counts(kind, m), "in_scope": counts(kind, m & scope)}
            values = kind["num"][kind["positive"] & m]
            entry["positive_values_by_day"][d] = {str(int(v) if float(v).is_integer() else v): int(n)
                                                  for v, n in values.value_counts().sort_index().items()}
        if len(days) >= 2:
            a, b = days[0], days[1]
            entry["positive_psi_between_days"] = {"days": [a, b],
                                                  "psi": psi_counts(entry["positive_values_by_day"][a],
                                                                    entry["positive_values_by_day"][b])}
        result["columns"][col] = entry
    return result


def read_split(root: Path, manifest: Dict[str, Any], name: str, usecols: List[str]) -> pd.DataFrame:
    path = root / name
    if sha256(path) != manifest["artifacts"][name]["sha256"]:
        raise ValueError(f"Checksum mismatch: {name}")
    return pd.read_csv(path, usecols=usecols, dtype="string", keep_default_na=False)


def window_stats(dataset_root: Path) -> Dict[str, Any]:
    manifest = json.loads((dataset_root / "split_manifest.json").read_text())
    parts = []
    for split in ("validation", "test"):
        ids = read_split(dataset_root, manifest, f"{split}_ids.csv", ["record_id", "source_file"])
        meta = read_split(dataset_root, manifest, f"{split}_metadata.csv", ["record_id", "stime"])
        feats = read_split(dataset_root, manifest, f"{split}_features.csv", list(COLUMNS))
        if not (ids.record_id.equals(meta.record_id)):
            raise ValueError(f"{split}: ids/metadata misaligned")
        frame = pd.concat([ids, meta[["stime"]], feats], axis=1)
        parts.append(frame)
    pooled = pd.concat(parts, ignore_index=True)
    pooled["_stime"] = pd.to_numeric(pooled["stime"])
    pooled = pooled.sort_values("_stime", kind="stable").reset_index(drop=True)
    pooled["_day"] = pd.to_datetime(pooled["_stime"], unit="s", utc=True).dt.strftime("%Y-%m-%d")
    windows = []
    for index in range(len(pooled) // WINDOW):
        part = pooled.iloc[index * WINDOW:(index + 1) * WINDOW]
        kind = classify(part["ct_flw_http_mthd"])
        everything = pd.Series(True, index=part.index)
        windows.append({"window": index,
                        "by_file": {k: int(v) for k, v in part["source_file"].value_counts().sort_index().items()},
                        "by_day": {k: int(v) for k, v in part["_day"].value_counts().sort_index().items()},
                        "ct_flw_http_mthd": counts(kind, everything)})
    return {"window_rows": WINDOW, "count": len(windows), "windows": windows,
            "note": "Cùng cách chia như evaluation/drift.py (validation+test nối, sort stime stable, bỏ phần dư); "
                    "đánh số từ 0 như bảng và JSON của report drift."}


def decide(raw: Dict[str, Any]) -> Dict[str, Any]:
    col = raw["columns"]["ct_flw_http_mthd"]
    days = list(col["by_day"])
    if len(days) < 2:
        return {"hypothesis_supported": False, "reason": "ít hơn 2 ngày ghi đủ lớn"}
    share = {d: col["by_day"][d]["all"] for d in days[:2]}
    p2 = min(share, key=lambda d: share[d]["zero_share"])
    p1 = [d for d in share if d != p2][0]
    psi = col.get("positive_psi_between_days", {}).get("psi")
    criteria = {
        "P2_zero_share_lt_1pct": share[p2]["zero_share"] < 0.01,
        "P2_blank_share_ge_80pct": share[p2]["blank_share"] >= 0.80,
        "P1_zero_share_ge_50pct": share[p1]["zero_share"] >= 0.50,
        "P1_blank_share_lt_50pct": share[p1]["blank_share"] < 0.50,
        "positive_psi_lt_0_10": psi is not None and psi == psi and psi < 0.10,
    }
    return {"P1": p1, "P2": p2, "P1_counts": share[p1], "P2_counts": share[p2], "positive_psi": psi,
            "criteria": criteria, "hypothesis_supported": all(criteria.values())}


def summary_markdown(report: Dict[str, Any]) -> str:
    d = report["decision"]
    lines = ["# Kiểm giả thuyết mã hóa ô trống (missingness-encoding-check.v1)", "",
             f"- Raw: {report['raw']['rows']:,} dòng, 4 file, checksum khớp. Ngày ghi (UTC): "
             + ", ".join(f"{k} ({v:,})" for k, v in report["raw"]["days"].items()) + ".",
             f"- **Kết luận theo luật khai báo trước: {'GIẢ THUYẾT ĐƯỢC ỦNG HỘ' if d['hypothesis_supported'] else 'KHÔNG đủ điều kiện kết luận'}.**",
             ""]
    if "criteria" in d:
        lines += ["| Tiêu chí | Giá trị | Đạt |", "|---|---|---|",
                  f"| P2 = {d['P2']}: tỷ lệ 0 < 1% | {d['P2_counts']['zero_share']:.4%} | {d['criteria']['P2_zero_share_lt_1pct']} |",
                  f"| P2: tỷ lệ trống >= 80% | {d['P2_counts']['blank_share']:.4%} | {d['criteria']['P2_blank_share_ge_80pct']} |",
                  f"| P1 = {d['P1']}: tỷ lệ 0 >= 50% | {d['P1_counts']['zero_share']:.4%} | {d['criteria']['P1_zero_share_ge_50pct']} |",
                  f"| P1: tỷ lệ trống < 50% | {d['P1_counts']['blank_share']:.4%} | {d['criteria']['P1_blank_share_lt_50pct']} |",
                  f"| PSI giá trị dương P1 so với P2 < 0,10 | {d['positive_psi']} | {d['criteria']['positive_psi_lt_0_10']} |", ""]
    lines += ["## Theo ngày ghi (toàn bộ / trong service liên quan)", "",
              "| Cột | Ngày | Dòng | Trống | 0 | Dương | Trống (scope) | 0 (scope) | Dương (scope) |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for col, entry in report["raw"]["columns"].items():
        for day, x in entry["by_day"].items():
            a, s = x["all"], x["in_scope"]
            lines.append(f"| {col} | {day} | {a['rows']:,} | {a['blank_share']:.2%} | {a['zero_share']:.2%} | "
                         f"{a['positive_share']:.2%} | {s['blank_share'] if s['rows'] else '-'} | "
                         f"{s['zero_share'] if s['rows'] else '-'} | {s['positive_share'] if s['rows'] else '-'} |")
    lines += ["", "## PSI giá trị dương giữa hai ngày", ""]
    for col, entry in report["raw"]["columns"].items():
        p = entry.get("positive_psi_between_days")
        if p:
            lines.append(f"- {col}: {p['psi']} ({p['days'][0]} so với {p['days'][1]})")
    lines += ["", "## 41 cửa sổ drift: ngày ghi và tỷ lệ trống của ct_flw_http_mthd", "",
              "| Cửa sổ | Ngày | Trống | 0 | Dương |", "|---:|---|---:|---:|---:|"]
    for w in report["windows"]["windows"]:
        c = w["ct_flw_http_mthd"]
        days = ", ".join(f"{k}: {v}" for k, v in w["by_day"].items())
        lines.append(f"| {w['window']} | {days} | {c['blank_share']:.2%} | {c['zero_share']:.2%} | {c['positive_share']:.2%} |")
    return "\n".join(lines) + "\n"


def main(argv: List[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--raw-root", type=Path, required=True)
    p.add_argument("--dataset-root", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, required=True)
    a = p.parse_args(argv)
    if a.output_dir.exists():
        p.error("output dir đã tồn tại; không ghi đè")
    raw = raw_stats(a.raw_root)
    windows = window_stats(a.dataset_root)
    report = {"protocol": json.loads(CHECK_PROTOCOL.read_text())["protocol_version"],
              "protocol_sha256": sha256(CHECK_PROTOCOL), "tool_sha256": sha256(Path(__file__)),
              "dataset_manifest_sha256": sha256(a.dataset_root / "split_manifest.json"),
              "decision": decide(raw), "raw": raw, "windows": windows}
    a.output_dir.mkdir(parents=True)
    (a.output_dir / "encoding-check.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    (a.output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    print(json.dumps(report["decision"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
