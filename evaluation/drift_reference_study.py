"""Nghiên cứu pilot theo data/protocols/drift-reference-distance.v1.json (chạy local, offline, nhẹ).

Hai lệnh:

    # Bước phát triển trên train (trước khi khóa protocol): kiểm ổn định L = 64 so với L = 128.
    python -m evaluation.drift_reference_study dev-l --dataset-root DS --output-dir OUT

    # Nghiên cứu chính (sau khi protocol đã commit), rồi mô tả thêm (post_hoc, không dùng cho kết luận).
    python -m evaluation.drift_reference_study run --dataset-root DS --ns3-root NS3 --output-dir OUT \
        --report-dir evaluation/reports/v1.0.0-A-drift-reference-distance
    python -m evaluation.drift_reference_study post-hoc --scores OUT/window-scores.csv.gz \
        --report-dir evaluation/reports/v1.0.0-A-drift-reference-distance

Chỉ đọc train_* và validation_* của dataset v2 (kiểm hash theo split_manifest), không đọc test_*,
không đọc nhãn UNSW. Nhãn ns-3 (is_attack) chỉ dùng để tách nguồn benign-only và attack-only khi trộn.
Đầu ra thô (điểm từng cửa sổ) ghi vào OUT ngoài repo; chỉ bản tổng hợp vào report dir.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import resource
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from evaluation import drift_reference as dr
from evaluation.audit_channel_v3 import clopper_pearson
from evaluation.audit_sampling import validation_half

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "data/protocols/drift-reference-distance.v1.json"
SPLIT_MANIFEST = "data/reports/unsw-nb15-dataset-v2/split_manifest.json"

SEED = 20261214
N_WIN = 1000
K_BLOCKS = 5
L_MAIN, L_ALT = 64, 128
FIT_ROWS = 50_000
MMD_PER_BLOCK = 200
STRIDE_DESC = 250
SYNTH_WINDOWS = 300
DEV_WINDOWS = 100
DEV_SHARE = 0.10
DOSES = (0.0, 0.01, 0.05, 0.20)
PRIMARY_DOSE = 0.05
PRIMARY_RUN = "C2"
BOOT = 2000
FA_MAX, SENS_MIN, MARGIN_MIN = 0.02, 0.80, 0.10
PERIOD_BOUNDARY = 1422748800   # 2015-02-01 00:00 UTC
CPU_LIMIT_S, RSS_LIMIT_B = 1200.0, 6 * 1024 ** 3
SPEARMAN_MIN = 0.95

CANDIDATE = "mix_sw"
BASELINES = ("pooled_sw", "nearest_sw", "psi_max", "psi_count", "mmd")
METHODS = (CANDIDATE,) + BASELINES
NS3_RUNS = {
    "C0": ("run-20261212T0654Z/fixed", "2aed2935e8ec2f70ba0aa113193d519f64a546297ac8a1959213a262bb642edd",
           "4913d106ef2399004cdee7c02c64b0385b4f826cc29372c3713f0ba6aa473bc9"),
    "C1": ("run-20261212T1504Z/work/c1", "a5b62c51c4517e9f07eaa5ca4b9a8969bc0d65a15082d64edbb5b90242be2dc7",
           "a05eb7ecfb4fe4a4d1e8d47d2c88af149eb215a02a65a4c102b6a7533be24483"),
    "C2": ("run-20261212T1504Z/work/c2", "81a9080c46bc3bc945d3fa6e882382c4971edbc7da60e3f830f0aa664123abf8",
           "6e8c3f0e0cd1d379a6b8fb3f485282242b760d89d5d97d62a65e4ee97161e445"),
    "C2_noisn": ("run-20261212T1504Z/work/c2-noisn", "f742adebae673382d84804e124502d9a2543298d93e83e4a41c8eab5486d6c4f",
                 "3d83d77ac1355ed4a631c2b9396d221b0961bec6cca7191610d83af81b77aa72"),
}
TYPES = ("benign_only", "attack_only")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def cpu_seconds() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def max_rss_bytes() -> int:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(rss if sys.platform == "darwin" else rss * 1024)


def guard(stage: str) -> None:
    cpu, rss = cpu_seconds(), max_rss_bytes()
    print(f"[guard] {stage}: cpu {cpu:.1f}s, max_rss {rss / 1e9:.2f} GB", flush=True)
    if cpu > CPU_LIMIT_S or rss > RSS_LIMIT_B:
        raise SystemExit(f"Vượt giới hạn ở {stage}: cpu {cpu:.0f}s, rss {rss / 1e9:.2f} GB; dừng theo protocol")


# --- Dữ liệu -----------------------------------------------------------------------------------------
def check_split(root: Path, names: Sequence[str]) -> Dict[str, Any]:
    manifest = json.loads((REPO_ROOT / SPLIT_MANIFEST).read_text(encoding="utf-8-sig"))
    out = {}
    for n in names:
        got = sha256_file(root / n)
        if got != manifest["artifacts"][n]["sha256"]:
            raise ValueError(f"Hash lệch split_manifest: {n}")
        out[n] = got
    return {"features": manifest["feature_columns"], "sha256": out}


def read_rows(path: Path, rows: np.ndarray, chunk: int = 200_000) -> pd.DataFrame:
    """Đọc các dòng chỉ định (theo vị trí) bằng chunk, giữ thứ tự tăng dần của vị trí."""
    rows = np.sort(np.asarray(rows))
    parts, start = [], 0
    for frame in pd.read_csv(path, chunksize=chunk, keep_default_na=False, na_values=[""],
                             float_precision="round_trip", low_memory=False):
        stop = start + len(frame)
        lo, hi = np.searchsorted(rows, [start, stop])
        if hi > lo:
            parts.append(frame.iloc[rows[lo:hi] - start])
        start = stop
    out = pd.concat(parts)
    out.index = rows
    return out


def train_plan(meta: pd.DataFrame) -> Dict[str, Any]:
    """Khối thời gian K, phần fit, mẫu tham chiếu, phần dev và phần mixture tổng hợp (rời nhau)."""
    n = len(meta)
    order = np.argsort(meta["stime"].to_numpy(), kind="stable")
    rank = np.empty(n, dtype=np.int64)
    rank[order] = np.arange(n)
    block = (rank * K_BLOCKS) // n
    rng = np.random.default_rng([SEED, 1])
    part = np.full(n, "synth", dtype=object)
    part[rng.permutation(n)[:FIT_ROWS]] = "fit"
    refs = []
    for k in range(K_BLOCKS):
        cand = np.flatnonzero((block == k) & (part == "synth"))
        pick = rng.choice(cand, N_WIN, replace=False)
        part[pick] = "ref"
        refs.append(pick)
    rest = np.flatnonzero(part == "synth")
    dev = rest[rng.random(len(rest)) < DEV_SHARE]
    part[dev] = "dev"
    return {"block": block, "rank": rank, "part": part, "refs": refs, "order": order}


def mixture_windows(plan: Mapping[str, Any], part: str, count: int, seed_tag: int) -> List[Dict[str, Any]]:
    """Cửa sổ tổng hợp: trộn hai đoạn liên tiếp theo thời gian (1.000 flow mỗi đoạn) của cùng phần train."""
    pool = plan["order"][plan["part"][plan["order"]] == part]   # vị trí dòng theo thứ tự thời gian
    rng = np.random.default_rng([SEED, seed_tag])
    out = []
    while len(out) < count:
        s1, s2 = rng.integers(0, len(pool) - N_WIN, size=2)
        if abs(int(s1) - int(s2)) < N_WIN:
            continue
        a = float(rng.random())
        c1 = int(round(a * N_WIN))
        rows = np.concatenate([rng.choice(pool[s1:s1 + N_WIN], c1, replace=False),
                               rng.choice(pool[s2:s2 + N_WIN], N_WIN - c1, replace=False)])
        out.append({"rows": rows, "share_first": a,
                    "blocks": [int(plan["block"][pool[s1]]), int(plan["block"][pool[s2]])]})
    return out


def load_ns3(root: Path, features: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    out = {}
    for name, (rel, h_replay, h_gt) in NS3_RUNS.items():
        replay, gt = root / rel / "events/runtime/replay.jsonl", root / rel / "events/ground_truth.jsonl"
        if sha256_file(replay) != h_replay or sha256_file(gt) != h_gt:
            raise ValueError(f"Hash ns-3 lệch protocol: {name}")
        events = [json.loads(x) for x in replay.read_text(encoding="utf-8").splitlines() if x.strip()]
        truth = {}
        for x in gt.read_text(encoding="utf-8").splitlines():
            if x.strip():
                r = json.loads(x)
                truth[str(r["event_id"])] = int(r["is_attack"])
        frame = pd.DataFrame([{c: e["features"].get(c) for c in features} for e in events])
        for c in features:
            if c not in dr.CATEGORICAL:
                frame[c] = pd.to_numeric(frame[c], errors="coerce")
        label = np.array([truth[str(e["event_id"])] for e in events])
        out[name] = {"frame": frame, "attack": label == 1, "path": rel, "replay_sha256": h_replay,
                     "ground_truth_sha256": h_gt, "flows": len(frame), "attack_flows": int((label == 1).sum()),
                     "benign_flows": int((label == 0).sum()),
                     "nan_share": {c: round(float(frame[c].isna().mean()), 4) for c in features
                                   if frame[c].isna().any()}}
    return out


# --- Chấm điểm ---------------------------------------------------------------------------------------
class Scorer:
    def __init__(self, family: dr.ReferenceFamily, mmd: dr.MMD, psi: dr.PSI):
        self.family, self.mmd, self.psi = family, mmd, psi
        self.cpu = {m: 0.0 for m in ("mix_sw", "pooled_sw", "nearest_sw", "psi", "mmd")}
        self.wall = dict(self.cpu)
        self.calls = 0

    def _timed(self, key: str, fn):
        c0, w0 = time.process_time(), time.perf_counter()
        out = fn()
        self.cpu[key] += time.process_time() - c0
        self.wall[key] += time.perf_counter() - w0
        return out

    def score(self, raw: pd.DataFrame, X: np.ndarray, key: Sequence[int]) -> Dict[str, Any]:
        self.calls += 1
        rng = np.random.default_rng([SEED, 7, *key])
        mix, w = self._timed("mix_sw", lambda: self.family.score_crossfit(X, rng))
        pooled = self._timed("pooled_sw", lambda: self.family.pooled_sw(X))
        nearest, idx = self._timed("nearest_sw", lambda: self.family.nearest_sw(X))
        psi = self._timed("psi", lambda: self.psi.scores(raw))
        mmd = self._timed("mmd", lambda: self.mmd.score(X))
        out = {"mix_sw": mix, "pooled_sw": pooled, "nearest_sw": nearest, "nearest_block": idx,
               "psi_max": psi["psi_max"], "psi_count": psi["psi_count"], "mmd": mmd}
        out.update({f"w{k}": float(v) for k, v in enumerate(w)})
        return out


def memory_probe(scorer: Scorer, windows: Sequence[Tuple[pd.DataFrame, np.ndarray]]) -> Dict[str, int]:
    """Đỉnh cấp phát (tracemalloc) khi chấm 10 cửa sổ, riêng từng phương pháp."""
    fns = {"mix_sw": lambda r, X: scorer.family.score_crossfit(X, np.random.default_rng(0)),
           "pooled_sw": lambda r, X: scorer.family.pooled_sw(X),
           "nearest_sw": lambda r, X: scorer.family.nearest_sw(X),
           "psi": lambda r, X: scorer.psi.scores(r), "mmd": lambda r, X: scorer.mmd.score(X)}
    out = {}
    for name, fn in fns.items():
        tracemalloc.start()
        for raw, X in windows:
            fn(raw, X)
        out[name] = int(tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
    return out


def build_reference(ds: Path, features: Sequence[str], L: int, need_extra: Sequence[np.ndarray] = ()):
    meta = pd.read_csv(ds / "train_metadata.csv", usecols=["record_id", "stime"])
    ids = pd.read_csv(ds / "train_ids.csv", usecols=["record_id"])
    if not meta["record_id"].equals(ids["record_id"]):
        raise ValueError("train_metadata và train_ids lệch thứ tự")
    meta["stime"] = pd.to_numeric(meta["stime"], errors="raise")
    plan = train_plan(meta)
    fit_rows = np.flatnonzero(plan["part"] == "fit")
    needed = np.unique(np.concatenate([fit_rows, *plan["refs"], *need_extra]))
    raw = read_rows(ds / "train_features.csv", needed)
    if list(raw.columns) != list(features):
        raise ValueError("Cột train lệch feature list")
    keys = meta["record_id"].to_numpy(dtype=str)
    rep = dr.Representation(features).fit(raw.loc[fit_rows], row_keys=keys[fit_rows])
    theta = dr.directions(len(rep.columns), L, seed=SEED)
    refs = [rep.transform(raw.loc[np.sort(r)]) for r in plan["refs"]]
    family = dr.ReferenceFamily(refs, theta)
    pick = np.random.default_rng([SEED, 4])
    mmd_ref = np.vstack([r[np.sort(pick.choice(len(r), MMD_PER_BLOCK, replace=False))] for r in refs])
    mmd = dr.MMD(mmd_ref)
    psi = dr.PSI(raw.loc[fit_rows])
    return {"meta": meta, "plan": plan, "raw": raw, "rep": rep, "theta": theta, "family": family, "mmd": mmd,
            "psi": psi, "keys": keys, "fit_rows": fit_rows}


# --- Bước phát triển: ổn định L ---------------------------------------------------------------------
def dev_l(ds: Path, out_dir: Path) -> Dict[str, Any]:
    from scipy.stats import spearmanr

    t0 = time.perf_counter()
    split = check_split(ds, ["train_features.csv", "train_ids.csv", "train_metadata.csv"])
    meta = pd.read_csv(ds / "train_metadata.csv", usecols=["record_id", "stime"])
    plan = train_plan(meta.assign(stime=pd.to_numeric(meta["stime"])))
    wins = mixture_windows(plan, "dev", DEV_WINDOWS, seed_tag=2)
    base = build_reference(ds, split["features"], L_MAIN, [w["rows"] for w in wins])
    rep, raw = base["rep"], base["raw"]
    refs_X = [rep.transform(raw.loc[np.sort(r)]) for r in base["plan"]["refs"]]
    fam = {L: dr.ReferenceFamily(refs_X, dr.directions(len(rep.columns), L, seed=SEED)) for L in (L_MAIN, L_ALT)}
    scores = {L: {"mix_sw": [], "pooled_sw": []} for L in fam}
    for i, w in enumerate(wins):
        X = rep.transform(raw.loc[np.sort(w["rows"])])
        for L, f in fam.items():
            scores[L]["mix_sw"].append(f.score_crossfit(X, np.random.default_rng([SEED, 9, i]))[0])
            scores[L]["pooled_sw"].append(f.pooled_sw(X))
    result = {}
    for m in ("mix_sw", "pooled_sw"):
        a, b = np.array(scores[L_MAIN][m]), np.array(scores[L_ALT][m])
        result[m] = {"spearman": float(spearmanr(a, b).statistic),
                     "median_rel_diff": float(np.median(np.abs(a - b) / b)),
                     "q99_L64": float(np.quantile(a, 0.99, method="higher")),
                     "q99_L128": float(np.quantile(b, 0.99, method="higher"))}
    lock = L_MAIN if all(r["spearman"] >= SPEARMAN_MIN for r in result.values()) else L_ALT
    report = {"step": "dev-l (chỉ train, phần dev rời phần fit/ref/synth)", "windows": DEV_WINDOWS,
              "rule": f"Spearman >= {SPEARMAN_MIN} cho cả mix_sw và pooled_sw thì khóa L = {L_MAIN}, ngược lại {L_ALT}",
              "result": result, "locked_L": lock, "representation": rep.summary(),
              "cpu_seconds": round(cpu_seconds(), 1), "wall_seconds": round(time.perf_counter() - t0, 1),
              "max_rss_gb": round(max_rss_bytes() / 1e9, 2)}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "dev-l.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return report


# --- Nghiên cứu chính --------------------------------------------------------------------------------
def windows_of(n: int, stride: int) -> List[int]:
    return list(range(0, n - N_WIN + 1, stride))


def three_level(k: int, n: int) -> Dict[str, Any]:
    rate, cp = k / n, clopper_pearson(k, n)
    if rate > FA_MAX:
        verdict = "không đạt"
    elif cp[1] > FA_MAX:
        verdict = "chưa đủ bằng chứng"
    else:
        verdict = "đạt"
    return {"alarms": int(k), "windows": int(n), "rate": rate, "cp95": cp, "verdict": verdict}


def run(ds: Path, ns3_root: Path, out_dir: Path, report_dir: Path) -> Dict[str, Any]:
    t_start = time.perf_counter()
    protocol_path = REPO_ROOT / PROTOCOL
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    if protocol.get("status") != "declared_before_run":
        raise ValueError("Protocol chưa ở trạng thái declared_before_run")
    L = int(protocol["parameters"]["L"])
    split = check_split(ds, ["train_features.csv", "train_ids.csv", "train_metadata.csv",
                             "validation_features.csv", "validation_ids.csv", "validation_metadata.csv"])
    features = split["features"]
    if any(p.name.startswith("test_") for p in ds.iterdir()):
        print("Cảnh báo: thư mục có file test_*; study không đọc chúng", flush=True)

    meta = pd.read_csv(ds / "train_metadata.csv", usecols=["record_id", "stime"])
    plan0 = train_plan(meta.assign(stime=pd.to_numeric(meta["stime"])))
    synth = mixture_windows(plan0, "synth", SYNTH_WINDOWS, seed_tag=3)
    base = build_reference(ds, features, L, [w["rows"] for w in synth])
    guard("train loaded")
    rep, raw_tr, family, keys = base["rep"], base["raw"], base["family"], base["keys"]
    scorer = Scorer(family, base["mmd"], base["psi"])
    ref_rows = np.concatenate(base["plan"]["refs"])
    fit_keys = set(keys[base["fit_rows"]]) | set(keys[ref_rows])

    # validation
    val = pd.read_csv(ds / "validation_features.csv", keep_default_na=False, na_values=[""],
                      float_precision="round_trip", low_memory=False)
    vids = pd.read_csv(ds / "validation_ids.csv", usecols=["record_id"])
    vmeta = pd.read_csv(ds / "validation_metadata.csv", usecols=["record_id", "stime"])
    if not (vids["record_id"].equals(vmeta["record_id"]) and len(val) == len(vids)):
        raise ValueError("validation lệch thứ tự")
    vkeys = vids["record_id"].to_numpy(dtype=str)
    dr.assert_disjoint(fit_keys, vkeys)
    half = validation_half(vkeys)
    stime = pd.to_numeric(vmeta["stime"], errors="coerce").to_numpy()
    X_val = rep.transform(val)
    halves = {}
    for h in ("V_A", "V_B"):
        idx = np.flatnonzero((half == h) & np.isfinite(stime))
        halves[h] = idx[np.argsort(stime[idx], kind="stable")]
    guard("validation loaded")

    rows: List[Dict[str, Any]] = []

    def add(kind: str, raw: pd.DataFrame, X: np.ndarray, key: Sequence[int], **info: Any) -> None:
        rows.append({"set": kind, **info, **scorer.score(raw, X, key)})

    # bộ nhớ từng phương pháp (10 cửa sổ đầu V_A)
    probe = [(val.iloc[halves["V_A"][s:s + N_WIN]], X_val[halves["V_A"][s:s + N_WIN]])
             for s in windows_of(len(halves["V_A"]), N_WIN)[:10]]
    mem_peak = memory_probe(scorer, probe)

    for hi, h in enumerate(("V_A", "V_B")):
        order = halves[h]
        for s in windows_of(len(order), STRIDE_DESC):
            idx = order[s:s + N_WIN]
            st = stime[idx]
            add(h, val.iloc[idx], X_val[idx], (1, hi, s), start=s, disjoint=bool(s % N_WIN == 0),
                stime_median=float(np.median(st)), period="P1" if np.median(st) < PERIOD_BOUNDARY else "P2",
                p1_share=float(np.mean(st < PERIOD_BOUNDARY)))
        guard(f"{h} scored")

    synth_keys = keys[np.concatenate([w["rows"] for w in synth])]
    dr.assert_disjoint(fit_keys, synth_keys)
    for i, w in enumerate(synth):
        r = np.sort(w["rows"])
        add("synth", raw_tr.loc[r], rep.transform(raw_tr.loc[r]), (2, i), start=i,
            share_first=w["share_first"], block_first=w["blocks"][0], block_second=w["blocks"][1])
    guard("synth scored")

    ns3 = load_ns3(ns3_root, features)
    vb = halves["V_B"]
    vb_starts = windows_of(len(vb), N_WIN)
    for ri, (name, run_) in enumerate(ns3.items()):
        X_ns = rep.transform(run_["frame"])
        for ti, typ in enumerate(TYPES):
            pool = np.flatnonzero(run_["attack"] if typ == "attack_only" else ~run_["attack"])
            for di, dose in enumerate(DOSES[1:], start=1):
                k = int(round(dose * N_WIN))
                for wi, s in enumerate(vb_starts):
                    rng = np.random.default_rng([SEED, 5, ri, ti, di, wi])
                    idx = vb[s:s + N_WIN]
                    keep = np.sort(rng.choice(N_WIN, N_WIN - k, replace=False))
                    pick = rng.choice(pool, k, replace=False)
                    raw = pd.concat([val.iloc[idx[keep]], run_["frame"].iloc[pick]], ignore_index=True)
                    X = np.vstack([X_val[idx[keep]], X_ns[pick]])
                    add("dose", raw, X, (3, ri, ti, di, wi), start=s, run=name, type=typ, dose=dose,
                        stime_median=float(np.median(stime[idx])))
            guard(f"ns-3 {name} {typ}")

    frame = pd.DataFrame(rows)
    out_dir.mkdir(parents=True, exist_ok=True)
    frame.to_csv(out_dir / "window-scores.csv.gz", index=False, float_format="%.10g")
    summary = summarize(frame, protocol, ns3)
    total_cpu = cpu_seconds()
    summary["runtime"] = {
        "windows_scored": scorer.calls,
        "per_method": {m: {"cpu_seconds_total": round(scorer.cpu[m], 2), "wall_seconds_total": round(scorer.wall[m], 2),
                           "cpu_ms_per_window": round(1000 * scorer.cpu[m] / scorer.calls, 2),
                           "peak_alloc_mb_10_windows": round(mem_peak[m] / 1e6, 2)} for m in scorer.cpu},
        "state_mb": {"reference_family": round(family.nbytes() / 1e6, 2), "mmd_reference": round(base["mmd"].nbytes() / 1e6, 2)},
        "process_cpu_seconds": round(total_cpu, 1), "process_wall_seconds": round(time.perf_counter() - t_start, 1),
        "process_max_rss_gb": round(max_rss_bytes() / 1e9, 2),
        "limits": {"cpu_seconds": CPU_LIMIT_S, "rss_gb": RSS_LIMIT_B / 1024 ** 3},
        "within_limits": total_cpu <= CPU_LIMIT_S and max_rss_bytes() <= RSS_LIMIT_B,
        "note": "psi gồm cả psi_max và psi_count (một lần tính). Thời gian CPU gồm mọi luồng BLAS.",
    }
    import scipy
    summary["environment"] = {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
                              "scipy": scipy.__version__, "offline": True}
    summary["inputs"] = {"split_sha256": split["sha256"], "protocol_sha256": sha256_file(protocol_path),
                         "ns3": {n: {k: v for k, v in r.items() if k not in ("frame", "attack")} for n, r in ns3.items()},
                         "window_scores_sha256": sha256_file(out_dir / "window-scores.csv.gz")}
    summary["representation"] = rep.summary()
    summary["train_plan"] = {"rows": int(len(keys)), "fit_rows": int(len(base["fit_rows"])),
                             "ref_rows_per_block": N_WIN, "dev_rows": int((base["plan"]["part"] == "dev").sum()),
                             "synth_rows": int((base["plan"]["part"] == "synth").sum()),
                             "block_stime_bounds": [[int(base["meta"]["stime"].to_numpy()[base["plan"]["block"] == k].min()),
                                                     int(base["meta"]["stime"].to_numpy()[base["plan"]["block"] == k].max())]
                                                    for k in range(K_BLOCKS)],
                             "block_p1_share": [float(np.mean(base["meta"]["stime"].to_numpy()[base["plan"]["block"] == k]
                                                              < PERIOD_BOUNDARY)) for k in range(K_BLOCKS)],
                             "mmd_sigma": base["mmd"].sigma}
    summary["validation"] = {"V_A_flows": int(len(halves["V_A"])), "V_B_flows": int(len(halves["V_B"])),
                             "stime_missing": int((~np.isfinite(stime)).sum())}
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "drift-reference-distance.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1, default=_json_default) + "\n", encoding="utf-8")
    return summary


def _json_default(o: Any) -> Any:
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    raise TypeError(type(o))


def summarize(frame: pd.DataFrame, protocol: Mapping[str, Any], ns3: Mapping[str, Any]) -> Dict[str, Any]:
    va = frame[frame.set == "V_A"]
    vb_all = frame[frame.set == "V_B"]
    vb = vb_all[vb_all.disjoint]
    synth = frame[frame.set == "synth"]
    dose = frame[frame.set == "dose"]
    tau = {m: dr.threshold_q99(va[m]) for m in METHODS}
    out: Dict[str, Any] = {"protocol": PROTOCOL, "thresholds_q99_V_A": tau,
                           "calibration_windows_V_A": int(len(va)), "calibration_stride": STRIDE_DESC}

    fa = {}
    for m in METHODS:
        fa[m] = {"V_B_disjoint": three_level(int(dr.alarms(vb[m], tau[m]).sum()), len(vb)),
                 "synth": three_level(int(dr.alarms(synth[m], tau[m]).sum()), len(synth)),
                 "V_B_sliding_rate_descriptive": float(dr.alarms(vb_all[m], tau[m]).mean()),
                 "V_A_disjoint_rate_descriptive": float(dr.alarms(va[va.disjoint][m], tau[m]).mean())}
    out["false_alarm"] = fa

    def sens(rows: pd.DataFrame, m: str) -> np.ndarray:
        return dr.alarms(rows[m], tau[m]).astype(float)

    background = {m: sens(vb, m) for m in METHODS}
    curves = {}
    for name in ns3:
        for typ in TYPES:
            key = f"{name}/{typ}"
            curves[key] = {}
            for d in DOSES:
                if d == 0.0:
                    sub = vb
                else:
                    sub = dose[(dose.run == name) & (dose.type == typ) & np.isclose(dose.dose, d)].sort_values("start")
                cell = {}
                for m in METHODS:
                    a = sens(sub, m)
                    cell[m] = {"rate": float(a.mean()), "k": int(a.sum()), "n": int(len(a)),
                               "cp95": clopper_pearson(int(a.sum()), len(a))}
                if d > 0:
                    best = max(BASELINES, key=lambda b: (cell[b]["rate"], -BASELINES.index(b)))
                    rng = np.random.default_rng([SEED, 11, list(ns3).index(name), TYPES.index(typ), DOSES.index(d)])
                    diff = cell[CANDIDATE]["rate"] - cell[best]["rate"]
                    ci = dr.paired_bootstrap_diff(sens(sub, CANDIDATE), sens(sub, best), rng, BOOT)
                    cell["vs_best_baseline"] = {"baseline": best, "diff": diff, "ci95_paired_bootstrap": ci}
                curves[key][f"{d:.2f}"] = cell
    out["dose_response"] = curves

    b_parts = {}
    for typ in TYPES:
        c = curves[f"{PRIMARY_RUN}/{typ}"][f"{PRIMARY_DOSE:.2f}"]
        v = c["vs_best_baseline"]
        ok_s, ok_m, ok_ci = c[CANDIDATE]["rate"] >= SENS_MIN, v["diff"] >= MARGIN_MIN, v["ci95_paired_bootstrap"][0] > 0
        b_parts[typ] = {"sensitivity": c[CANDIDATE], "best_baseline": v["baseline"],
                        "best_baseline_sensitivity": c[v["baseline"]], "diff": v["diff"],
                        "ci95": v["ci95_paired_bootstrap"], "sensitivity_ge_0.80": ok_s,
                        "diff_ge_0.10": ok_m, "ci_lower_gt_0": ok_ci, "pass": ok_s and ok_m and ok_ci}
    a_vb, a_syn = fa[CANDIDATE]["V_B_disjoint"]["verdict"], fa[CANDIDATE]["synth"]["verdict"]
    b_ok = all(p["pass"] for p in b_parts.values())
    parts = [a_vb, a_syn, "đạt" if b_ok else "không đạt"]
    if "không đạt" in parts:
        overall = "KHÔNG ĐẠT"
    elif "chưa đủ bằng chứng" in parts:
        overall = "chưa kết luận, phần đo được đều đạt"
    else:
        overall = "ĐẠT"
    out["A4"] = {"a_V_B": fa[CANDIDATE]["V_B_disjoint"], "a_synth": fa[CANDIDATE]["synth"],
                 "b_primary_run": PRIMARY_RUN, "b_dose": PRIMARY_DOSE, "b": b_parts, "b_pass": b_ok,
                 "verdict": overall}

    periods = {}
    for p in ("P1", "P2"):
        sub = vb[vb.period == p]
        periods[p] = {"windows": int(len(sub)),
                      "alarm_rate": {m: float(dr.alarms(sub[m], tau[m]).mean()) if len(sub) else None for m in METHODS},
                      "median_score": {m: float(sub[m].median()) if len(sub) else None for m in METHODS},
                      "mean_weights": [float(sub[f"w{k}"].mean()) for k in range(K_BLOCKS)] if len(sub) else None,
                      "nearest_block_counts": {str(k): int((sub.nearest_block == k).sum()) for k in range(K_BLOCKS)}}
    out["periods_V_B_descriptive"] = periods
    out["synth_weight_check"] = {
        "note": "Mô tả: cửa sổ tổng hợp trộn hai đoạn train; tổng trọng số ước lượng trên hai khối nguồn.",
        "mean_weight_on_source_blocks": float(np.mean([
            (r[f"w{int(r.block_first)}"] + (r[f"w{int(r.block_second)}"] if r.block_second != r.block_first else 0.0))
            for _, r in synth.iterrows()]))}
    return out


def post_hoc(scores_csv: Path, report_dir: Path) -> Dict[str, Any]:
    """Mô tả thêm sau khi thấy kết quả (post_hoc: true, không dùng cho kết luận A4).

    Phân vị điểm trên cửa sổ V_A, median điểm theo điều kiện trộn ns-3 và tỷ lệ cửa sổ trộn có điểm cao hơn
    chính cửa sổ V_B nền tương ứng (ghép cặp, không phụ thuộc ngưỡng).
    """
    f = pd.read_csv(scores_csv)
    va, vb = f[f.set == "V_A"], f[(f.set == "V_B") & f.disjoint].set_index("start")
    dose = f[f.set == "dose"]
    out: Dict[str, Any] = {"post_hoc": True, "note": "Chỉ mô tả; không đổi ngưỡng, tiêu chí hay kết luận.",
                           "V_A_quantiles": {m: {q: float(va[m].quantile(float(q))) for q in ("0.5", "0.9", "0.99")}
                                             for m in METHODS},
                           "V_B_median": {m: float(vb[m].median()) for m in METHODS}, "dose": {}}
    for (run_, typ, d), g in dose.groupby(["run", "type", "dose"]):
        g = g.set_index("start")
        base = vb.loc[g.index]
        out["dose"][f"{run_}/{typ}/{d:.2f}"] = {
            m: {"median": float(g[m].median()), "share_above_own_background": float((g[m] > base[m]).mean())}
            for m in METHODS}
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "post-hoc-descriptive.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                                                          encoding="utf-8")
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("dev-l")
    a.add_argument("--dataset-root", type=Path, required=True)
    a.add_argument("--output-dir", type=Path, required=True)
    b = sub.add_parser("run")
    b.add_argument("--dataset-root", type=Path, required=True)
    b.add_argument("--ns3-root", type=Path, required=True)
    b.add_argument("--output-dir", type=Path, required=True)
    b.add_argument("--report-dir", type=Path, required=True)
    c = sub.add_parser("post-hoc")
    c.add_argument("--scores", type=Path, required=True)
    c.add_argument("--report-dir", type=Path, required=True)
    args = p.parse_args(argv)
    if args.cmd == "post-hoc":
        post_hoc(args.scores, args.report_dir)
        return 0
    if args.cmd == "dev-l":
        r = dev_l(args.dataset_root, args.output_dir)
        print(json.dumps({k: r[k] for k in ("result", "locked_L", "cpu_seconds", "max_rss_gb")}, indent=1))
    else:
        r = run(args.dataset_root, args.ns3_root, args.output_dir, args.report_dir)
        print(json.dumps({"A4": r["A4"]["verdict"], "runtime": r["runtime"]["process_cpu_seconds"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
