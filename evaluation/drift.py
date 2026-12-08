"""Drift reference và kiểm chứng cảnh báo drift (v0.6-A). Chỉ đọc features/metadata, không đọc nhãn.

Ba phần:
1. split: PSI train→validation và train→test (split ngẫu nhiên có phân tầng nên kỳ vọng ~0;
   đây là sanity check của reference, không phải bằng chứng hệ thống ổn định ngoài thực tế).
2. window: chia validation+test theo `stime` thành cửa sổ N event liên tiếp, PSI từng cửa sổ so
   với train. Cho biết dao động tự nhiên theo thời gian trong UNSW.
3. scenarios: tạo bản sao test đã biến đổi có chủ đích (không gán nhãn mới, không đưa vào metric
   detection) để kiểm alarm có bật đúng không, và bản không đổi để kiểm alarm không báo nhầm.

Cần numpy/pandas (data/requirements-prepare-split.txt). Đọc thẳng từ thư mục hoặc file zip.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd

CATEGORICAL = ("proto", "state", "service")
EPS = 1e-4
WARN, ALARM = 0.10, 0.25   # ngưỡng PSI thông dụng; khai báo trước khi chạy
BINS = 10
# Ba cột thiếu theo từng file nguồn UNSW (~50% NaN ở train); báo riêng để không che drift khác.
MISSINGNESS_FEATURES = ("ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd")
# Monitor v2 (#108, khai báo trước khi chạy lại): với 3 cột trên, PSI chỉ tính trên giá trị quan sát
# được; riêng tỷ lệ thiếu được theo dõi như tín hiệu chất lượng dữ liệu, báo khi đổi >= MISSING_STEP
# (tuyệt đối) so với cửa sổ liền trước. Train trộn mọi giai đoạn ghi (~50% thiếu) nên so với train
# luôn lệch; so với cửa sổ trước mới bắt được lúc nguồn đổi chế độ ghi.
MISSING_STEP = 0.20
# PSI 10 bin trên n giá trị có sai lệch mẫu cỡ (bins-1)/n; dưới ngưỡng này PSI theo giá trị quan sát được
# quá nhiễu (cửa sổ thiếu 98% chỉ còn ~2% giá trị) nên bỏ qua cột đó và ghi tên cột bị bỏ vào report.
MIN_OBSERVED = 500


def _open(source: Path, name: str):
    if zipfile.is_zipfile(source):
        return zipfile.ZipFile(source).open(name)
    return (source / name).open("rb")


def read_csv(source: Path, name: str, **kw) -> pd.DataFrame:
    with _open(source, name) as f:
        return pd.read_csv(f, low_memory=False, **kw)


class Reference:
    """Bins cố định từ train: numeric theo quantile, categorical theo top-K + other; NaN là bin riêng."""

    def __init__(self, train: pd.DataFrame, top_k: int = 15):
        self.bins = {}
        for col in train.columns:
            s = train[col]
            if col in CATEGORICAL:
                top = s.dropna().astype(str).value_counts().head(top_k).index.tolist()
                self.bins[col] = ("cat", top)
            else:
                v = pd.to_numeric(s, errors="coerce").dropna().to_numpy()
                edges = np.unique(np.quantile(v, np.linspace(0, 1, BINS + 1)[1:-1])) if len(v) else np.array([])
                self.bins[col] = ("num", edges)
        self.expected = {c: self.distribution(train[c], c) for c in train.columns}
        self.expected_observed = {c: self.distribution(train[c], c, observed_only=True)
                                  for c in MISSINGNESS_FEATURES if c in train.columns}

    def distribution(self, s: pd.Series, col: str, observed_only: bool = False) -> np.ndarray:
        kind, spec = self.bins[col]
        if kind == "cat":
            vals = s.astype("string")
            counts = [int((vals == c).sum()) for c in spec]
            nan = int(s.isna().sum())
            other = len(s) - sum(counts) - nan
            counts += [other, nan]
        else:
            v = pd.to_numeric(s, errors="coerce")
            nan = int(v.isna().sum())
            idx = np.searchsorted(spec, v.dropna().to_numpy(), side="right")
            counts = np.bincount(idx, minlength=len(spec) + 1).tolist() + [nan]
        if observed_only:
            counts = counts[:-1]   # bỏ bin NaN, chuẩn hóa trên giá trị quan sát được
        arr = np.asarray(counts, dtype=float)
        return arr / arr.sum() if arr.sum() else arr

    def psi(self, frame: pd.DataFrame, observed_only=(), min_observed: int = MIN_OBSERVED) -> dict:
        """PSI theo cột. Cột trong observed_only bỏ bin NaN; cột có ít hơn min_observed giá trị quan sát bị bỏ qua."""
        out = {}
        for col in self.bins:
            if col in observed_only:
                if int(frame[col].notna().sum()) < max(min_observed, 1):
                    continue
                a = self.distribution(frame[col], col, observed_only=True)
                e = self.expected_observed[col]
            else:
                a, e = self.distribution(frame[col], col), self.expected[col]
            e, a = np.clip(e, EPS, None), np.clip(a, EPS, None)
            out[col] = float(np.sum((a - e) * np.log(a / e)))
        return out


def missingness_step(previous: dict | None, current: dict) -> dict:
    """So tỷ lệ thiếu của cửa sổ với cửa sổ liền trước; cửa sổ đầu không có mốc so."""
    if previous is None:
        return {"shift": False, "max_abs_change": None, "columns": []}
    delta = {c: abs(current[c] - previous[c]) for c in current}
    return {"shift": max(delta.values()) >= MISSING_STEP, "max_abs_change": round(max(delta.values()), 4),
            "columns": [c for c, d in delta.items() if d >= MISSING_STEP]}


def level(value: float) -> str:
    return "alarm" if value >= ALARM else ("warn" if value >= WARN else "ok")


def summarize(psi: dict) -> dict:
    top = sorted(psi.items(), key=lambda kv: kv[1], reverse=True)
    return {
        "max_psi": top[0][1], "max_feature": top[0][0],
        "alarm_features": [k for k, v in top if v >= ALARM],
        "warn_features": [k for k, v in top if WARN <= v < ALARM],
        "status": level(top[0][1]),
        "top5": [{"feature": k, "psi": round(v, 6)} for k, v in top[:5]],
    }


def scenarios(test: pd.DataFrame, seed: int = 42):
    """Biến đổi có chủ đích; tên ghi rõ kỳ vọng. Không tạo nhãn detection cho dữ liệu đã sửa."""
    rng = np.random.default_rng(seed)
    out = {}
    out["no_change_resample"] = (test.sample(frac=0.5, random_state=seed), "ok")
    t = test.copy(); t["sbytes"] = pd.to_numeric(t["sbytes"], errors="coerce") * 3
    out["sbytes_x3"] = (t, "alarm")
    t = test.copy(); t["dur"] = pd.to_numeric(t["dur"], errors="coerce") + 1.0
    out["dur_plus_1s"] = (t, "alarm")
    t = test.copy(); m = rng.random(len(t)) < 0.5; t.loc[m, "proto"] = "udp"
    out["proto_half_udp"] = (t, "alarm")
    t = test.copy(); m = rng.random(len(t)) < 0.3; t.loc[m, "service"] = np.nan
    out["service_30pct_missing"] = (t, "alarm")
    t = test.copy(); m = rng.random(len(t)) < 0.02; t.loc[m, "sbytes"] = pd.to_numeric(t.loc[m, "sbytes"], errors="coerce") * 3
    out["sbytes_x3_on_2pct"] = (t, "ok")   # nhiễu nhỏ: không được báo alarm
    return out


def run(source: Path, output: Path, window: int = 10_000) -> dict:
    if output.exists():
        raise FileExistsError("Output đã tồn tại; không ghi đè")
    train = read_csv(source, "train_features.csv")
    val = read_csv(source, "validation_features.csv")
    test = read_csv(source, "test_features.csv")
    meta = {s: read_csv(source, f"{s}_metadata.csv", usecols=["record_id", "stime"]) for s in ("validation", "test")}
    for name, frame in (("validation", val), ("test", test)):
        if len(meta[name]) != len(frame):
            raise ValueError(f"{name}: metadata và features lệch số dòng")
    ref = Reference(train)
    report = {
        "tool": "evaluation/drift.py",
        "source_name": source.name,
        "thresholds": {"warn_psi": WARN, "alarm_psi": ALARM, "bins": BINS},
        "rows": {"train": len(train), "validation": len(val), "test": len(test)},
        "labels_read": False,
    }
    report["split"] = {name: summarize(ref.psi(frame)) for name, frame in (("validation", val), ("test", test))}
    pooled = pd.concat([val.assign(_stime=meta["validation"]["stime"].to_numpy()),
                        test.assign(_stime=meta["test"]["stime"].to_numpy())], ignore_index=True)
    pooled = pooled.sort_values("_stime", kind="stable").reset_index(drop=True)
    windows, previous_nan = [], None
    observed = [c for c in MISSINGNESS_FEATURES if c in train.columns]
    for start in range(0, len(pooled), window):
        part = pooled.iloc[start:start + window]
        if len(part) < window // 2:
            continue   # cửa sổ cuối quá nhỏ: bỏ khỏi thống kê, ghi count
        psi = ref.psi(part.drop(columns="_stime"))
        s = summarize(psi)
        rest = summarize({k: v for k, v in psi.items() if k not in MISSINGNESS_FEATURES})
        nan_share = {c: round(float(part[c].isna().mean()), 4) for c in MISSINGNESS_FEATURES}
        conditional = summarize(ref.psi(part.drop(columns="_stime"), observed_only=observed))
        step = missingness_step(previous_nan, nan_share)
        previous_nan = nan_share
        windows.append({"start_index": start, "rows": len(part),
                        "stime_min": int(part["_stime"].min()), "stime_max": int(part["_stime"].max()),
                        **{k: s[k] for k in ("max_psi", "max_feature", "status")},
                        "alarm_features": s["alarm_features"],
                        "excluding_missingness": {k: rest[k] for k in ("max_psi", "max_feature", "status")},
                        "missing_share": nan_share,
                        "monitor_v2": {"feature_drift": {k: conditional[k] for k in ("max_psi", "max_feature", "status")},
                                       "feature_drift_alarm_features": conditional["alarm_features"],
                                       "observed_psi_skipped": [c for c in observed if int(part[c].notna().sum()) < MIN_OBSERVED],
                                       "missingness_step": step}})
    statuses = [w["status"] for w in windows]
    rest_statuses = [w["excluding_missingness"]["status"] for w in windows]
    v2_statuses = [w["monitor_v2"]["feature_drift"]["status"] for w in windows]
    report["window"] = {
        "window_rows": window, "count": len(windows),
        "status_counts": {k: statuses.count(k) for k in ("ok", "warn", "alarm")},
        "status_counts_excluding_missingness": {k: rest_statuses.count(k) for k in ("ok", "warn", "alarm")},
        "missingness_features": list(MISSINGNESS_FEATURES),
        "train_missing_share": {c: round(float(train[c].isna().mean()), 4) for c in MISSINGNESS_FEATURES},
        "dropped_tail_rows": len(pooled) % window if len(pooled) % window < window // 2 else 0,
        "monitor_v2": {
            "rule": "PSI trên giá trị quan sát được cho cột missingness; tỷ lệ thiếu theo dõi riêng so với cửa sổ liền trước",
            "missing_step_abs": MISSING_STEP,
            "min_observed_for_psi": MIN_OBSERVED,
            "windows_with_observed_psi_skipped": [i for i, w in enumerate(windows) if w["monitor_v2"]["observed_psi_skipped"]],
            "feature_drift_status_counts": {k: v2_statuses.count(k) for k in ("ok", "warn", "alarm")},
            "missingness_shift_windows": [i for i, w in enumerate(windows) if w["monitor_v2"]["missingness_step"]["shift"]],
        },
        "windows": windows,
    }
    rows = []
    for name, (frame, expected) in scenarios(test).items():
        s = summarize(ref.psi(frame))
        v2 = summarize(ref.psi(frame, observed_only=observed))
        rows.append({"scenario": name, "expected": expected, "observed": s["status"],
                     "max_feature": s["max_feature"], "max_psi": round(s["max_psi"], 6),
                     "passed": (s["status"] == "alarm") == (expected == "alarm"),
                     "observed_monitor_v2": v2["status"],
                     "passed_monitor_v2": (v2["status"] == "alarm") == (expected == "alarm")})
    report["scenarios"] = {"all_passed": all(r["passed"] for r in rows),
                           "all_passed_monitor_v2": all(r["passed_monitor_v2"] for r in rows), "cases": rows}
    output.mkdir(parents=True)
    (output / "drift-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                              encoding="utf-8", newline="\n")
    (output / "summary.md").write_text(markdown(report), encoding="utf-8", newline="\n")
    return report


def markdown(r: dict) -> str:
    lines = ["# Drift reference và kiểm chứng alarm (evaluation/drift.py)", "",
             f"- Nguồn: `{r['source_name']}`; không đọc nhãn. PSI warn ≥ {r['thresholds']['warn_psi']}, alarm ≥ {r['thresholds']['alarm_psi']} (khai báo trước).",
             f"- Số dòng: train {r['rows']['train']:,}, validation {r['rows']['validation']:,}, test {r['rows']['test']:,}.", "",
             "## 1. Train → validation/test (sanity của reference)", "",
             "| Split | Max PSI | Feature | Trạng thái |", "|---|---:|---|---|"]
    for name, s in r["split"].items():
        lines.append(f"| {name} | {s['max_psi']:.5f} | {s['max_feature']} | {s['status']} |")
    w = r["window"]
    lines += ["", f"## 2. Cửa sổ thời gian ({w['window_rows']:,} event, validation+test theo `stime`)", "",
              f"- {w['count']} cửa sổ: ok {w['status_counts']['ok']}, warn {w['status_counts']['warn']}, alarm {w['status_counts']['alarm']}.",
              f"- Bỏ 3 cột {', '.join(w['missingness_features'])}: ok {w['status_counts_excluding_missingness']['ok']}, "
              f"warn {w['status_counts_excluding_missingness']['warn']}, alarm {w['status_counts_excluding_missingness']['alarm']}.",
              f"- Tỷ lệ thiếu của 3 cột này ở train: {w['train_missing_share']}. Theo thời gian, tỷ lệ thiếu nhảy giữa khoảng 0% và khoảng 98% "
              "(theo file nguồn UNSW), trong khi train trộn ~50%, nên PSI rất lớn. Đây là thay đổi về chất lượng dữ liệu theo giai đoạn ghi, cần alarm riêng về missingness.",
              "- Split ngẫu nhiên nên train trộn mọi thời điểm; cửa sổ ngắn lệch so với trung bình là dao động tự nhiên của lưu lượng, không phải lỗi model.", "",
              "| Cửa sổ | stime | Max PSI | Feature | Trạng thái | Max PSI (bỏ 3 cột) | Feature | Trạng thái | NaN is_ftp_login |",
              "|---:|---|---:|---|---|---:|---|---|---:|"]
    for i, x in enumerate(w["windows"]):
        e = x["excluding_missingness"]
        lines.append(f"| {i} | {x['stime_min']}–{x['stime_max']} | {x['max_psi']:.4f} | {x['max_feature']} | {x['status']} | "
                     f"{e['max_psi']:.4f} | {e['max_feature']} | {e['status']} | {x['missing_share']['is_ftp_login']:.0%} |")
    if "monitor_v2" in w:
        m = w["monitor_v2"]
        c = m["feature_drift_status_counts"]
        lines += ["", "### Monitor v2: tách drift feature và thay đổi missingness", "",
                  f"- Drift feature (PSI trên giá trị quan sát được cho 3 cột thiếu): ok {c['ok']}, warn {c['warn']}, alarm {c['alarm']}.",
                  f"- Thay đổi missingness >= {m['missing_step_abs']:.0%} so với cửa sổ trước: cửa sổ {m['missingness_shift_windows'] or 'không có'}. "
                  "Đây là tín hiệu chất lượng dữ liệu riêng, không bị bỏ đi.",
                  f"- Cửa sổ có cột thiếu dưới {m['min_observed_for_psi']} giá trị quan sát (không tính PSI cho cột đó, không được coi là ổn định): "
                  f"{m['windows_with_observed_psi_skipped'] or 'không có'}.", "",
                  "| Cửa sổ | Max PSI v2 | Feature | Trạng thái v2 | Missingness đổi | Cột |", "|---:|---:|---|---|---|---|"]
        for i, x in enumerate(w["windows"]):
            f, st = x["monitor_v2"]["feature_drift"], x["monitor_v2"]["missingness_step"]
            lines.append(f"| {i} | {f['max_psi']:.4f} | {f['max_feature']} | {f['status']} | "
                         f"{'có' if st['shift'] else ''} | {', '.join(st['columns'])} |")
    lines += ["", "## 3. Kịch bản kiểm alarm (dữ liệu sửa có chủ đích, không gán nhãn detection)", "",
              f"Tất cả đạt: **{r['scenarios']['all_passed']}**"
              + (f"; monitor v2: **{r['scenarios']['all_passed_monitor_v2']}**" if "all_passed_monitor_v2" in r["scenarios"] else ""), "",
              "| Kịch bản | Kỳ vọng | Quan sát | Feature | Max PSI | Đạt | Quan sát v2 | Đạt v2 |", "|---|---|---|---|---:|---|---|---|"]
    for c in r["scenarios"]["cases"]:
        lines.append(f"| {c['scenario']} | {c['expected']} | {c['observed']} | {c['max_feature']} | {c['max_psi']:.4f} | {c['passed']} | "
                     f"{c.get('observed_monitor_v2', 'n/a')} | {c.get('passed_monitor_v2', 'n/a')} |")
    lines += ["", "Giới hạn: PSI theo từng feature, không đo drift đa biến hay concept drift (cần nhãn). "
              "Ngưỡng alarm cho production phải hiệu chỉnh lại trên shadow traffic thật.", ""]
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True, help="Thư mục dataset v2 hoặc zip gói B (không cần nhãn)")
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--window", type=int, default=10_000)
    a = p.parse_args(argv)
    r = run(a.source, a.output_dir, a.window)
    print(json.dumps({"split": {k: v["status"] for k, v in r["split"].items()},
                      "windows": r["window"]["status_counts"], "scenarios_all_passed": r["scenarios"]["all_passed"]}))
    print(json.dumps({"monitor_v2": {k: r["window"]["monitor_v2"][k]
                                     for k in ("feature_drift_status_counts", "missingness_shift_windows")}}))
    return 0 if r["scenarios"]["all_passed"] and r["scenarios"]["all_passed_monitor_v2"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
