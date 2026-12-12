"""Stress test gom case khi tấn công phân tán: tách mỗi IP nguồn tấn công thành N nguồn giả (chỉ evaluator).

Protocol: data/protocols/case-grouping-stress.v1.json (khai báo trước). Chỉ validation, score DEC04 có sẵn,
không mở test, không train, không chấm lại model. Đây là mô phỏng stress offline, không phải tính năng suy luận:
nhãn chỉ dùng trong evaluator để chọn flow tấn công cần tách và để đo; bước gom, thứ tự review và ngưỡng không
nhận nhãn. Output chỉ có số đếm tổng hợp, không có IP.

    python -m evaluation.case_grouping_stress --raw-root RAW --output-dir OUT
"""
from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from evaluation.base_rate_precision import (DEFAULT_GROUND_TRUTH, DEFAULT_IDS, DEFAULT_SCORES, REPO_ROOT, RAW_COLUMNS,
                                            T_R, check_inputs, git_commit, load_validation, read_raw_columns,
                                            sha256_file)
from evaluation.case_review_budget import CYCLE_SECONDS, WINDOW_SECONDS, assign_cycles, budget_levels

PROTOCOL = "data/protocols/case-grouping-stress.v1.json"
CASE_REVIEW_REPORT = "evaluation/reports/v1.0.0-A-case-review-budget/case-review-budget.json"
STRESS_RAW_COLUMNS = {**RAW_COLUMNS, "service": 13}
N_VALUES = (1, 2, 4, 8, 16, 64)
REPLICATES = 100
SPLIT_SEED = 20261212
BOOTSTRAP_SEED = 20261213
BOOTSTRAP_DRAWS = 2000
KEYS = ("src_5m", "dst_5m", "dst_service_5m")
PRIMARY_KEY = "src_5m"
SHARED_BUDGET_KEY = "src_5m"
PRIMARY_QUANTILE = "90"
SCOPES = ("all", "evaluation")


# ---------------------------------------------------------------- tách nguồn (nhãn chỉ dùng ở đây)

def split_sources(src_code: np.ndarray, labels: np.ndarray, n: int, rng: np.random.Generator) -> np.ndarray:
    """Nguồn giả: flow attack của IP X sang X#k, k đều trong {0..n-1}; X#0 = X; flow benign giữ nguyên.

    IP tấn công = srcip có ít nhất một flow nhãn attack, nên mọi flow attack đều thuộc một IP tấn công."""
    src_code = np.asarray(src_code, dtype=np.int64)
    attack = np.asarray(labels) == 1
    n_src = int(src_code.max(initial=-1)) + 1
    k = np.zeros(len(src_code), dtype=np.int64)
    if n > 1 and attack.any():
        k[attack] = rng.integers(0, n, size=int(attack.sum()))
    return src_code + n_src * k


def split_rng(n: int, replicate: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence([SPLIT_SEED, n, replicate]))


# ---------------------------------------------------------------- gom case và ngân sách (không dùng nhãn)

def case_codes(key_int: np.ndarray, window: np.ndarray) -> np.ndarray:
    """Mã case = (khóa, cửa sổ 5 phút), đánh số theo thứ tự xuất hiện như pd.factorize ở #175/#200."""
    w = np.asarray(window, dtype=np.int64)
    w0 = w - w.min(initial=0)
    combined = np.asarray(key_int, dtype=np.int64) * (int(w0.max(initial=0)) + 1) + w0
    codes, _ = pd.factorize(combined, sort=False)
    return codes.astype(np.int64)


def key_ints(base: Dict[str, np.ndarray], pseudo_src: np.ndarray) -> Dict[str, np.ndarray]:
    n_svc = int(base["svc"].max(initial=-1)) + 1
    return {"src_5m": pseudo_src, "dst_5m": base["dst"], "dst_service_5m": base["dst"] * n_svc + base["svc"]}


def review_rank(cycle: np.ndarray, code: np.ndarray, score: np.ndarray) -> pd.DataFrame:
    """Case tại t_R theo chu kỳ, kèm hạng review trong chu kỳ (0 = đầu).

    Thứ tự như #200: score lớn nhất giảm dần, hòa: số flow giảm dần, rồi mã case."""
    frame = pd.DataFrame({"cycle": cycle, "code": code, "score": score})
    cases = frame.groupby("code", sort=True).agg(cycle=("cycle", "first"), max_score=("score", "max"),
                                                  flows=("score", "size")).reset_index()
    order = np.lexsort((cases.code.to_numpy(), -cases.flows.to_numpy(), -cases.max_score.to_numpy(),
                        cases.cycle.to_numpy()))
    cases = cases.iloc[order].reset_index(drop=True)
    first = cases.groupby("cycle").cumcount().to_numpy()
    cases["rank"] = first
    return cases


def per_cycle_stats(code: np.ndarray, cycle_of: np.ndarray, score: np.ndarray, labels: np.ndarray, n_cycles: int,
                    budgets: Sequence[int]) -> Dict[str, np.ndarray]:
    """Số đếm mỗi chu kỳ cho một cách gom. Gom và xếp hạng không dùng nhãn; nhãn chỉ dùng để đo."""
    valid = cycle_of >= 0
    alert = valid & (score >= T_R)
    attack = valid & (labels == 1)
    cases = review_rank(cycle_of[alert], code[alert], score[alert])

    def count(cyc: np.ndarray) -> np.ndarray:
        return np.bincount(cyc, minlength=n_cycles)[:n_cycles].astype(np.int64)

    def unique_cases(mask: np.ndarray) -> np.ndarray:
        pairs = pd.DataFrame({"cycle": cycle_of[mask], "code": code[mask]}).drop_duplicates("code")
        return count(pairs.cycle.to_numpy(dtype=np.int64))

    out = {"alerts": count(cycle_of[alert]), "cases": count(cases.cycle.to_numpy(dtype=np.int64)),
           "attack_cases_reference": unique_cases(attack), "attack_cases_stored": unique_cases(attack & alert),
           "attack_flows": count(cycle_of[attack])}
    rank_of = np.full(int(code.max(initial=-1)) + 1, np.iinfo(np.int64).max, dtype=np.int64)
    rank_of[cases.code.to_numpy()] = cases["rank"].to_numpy()
    hit = attack & alert
    for b in budgets:
        inside = hit & (rank_of[code] < b)
        out[f"attack_cases_in_budget_B{b}"] = unique_cases(inside)
        out[f"attack_flows_in_budget_B{b}"] = count(cycle_of[inside])
    return out


# ---------------------------------------------------------------- thống kê

def bootstrap_indices(n_items: int, draws: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, n_items, size=(draws, n_items))


def ratio_summary(num: np.ndarray, den: np.ndarray, scope: np.ndarray, boot: np.ndarray) -> Dict[str, Any]:
    """num, den: (replicate, chu kỳ); scope: chỉ số chu kỳ; boot: vị trí trong scope (draws, len(scope)). Điểm = trung bình qua replicate của tổng num / tổng den trên scope.

    CI = bootstrap cụm theo chu kỳ, lần b dùng replicate b mod R; bỏ lần có mẫu số 0."""
    num = np.asarray(num, dtype=float)[:, scope]
    den = np.asarray(den, dtype=float)[:, scope]
    tot_num, tot_den = num.sum(axis=1), den.sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        per_rep = np.where(tot_den > 0, tot_num / np.where(tot_den > 0, tot_den, 1), np.nan)
    reps = num.shape[0]
    which = np.arange(boot.shape[0]) % reps
    b_num = np.take_along_axis(num[which], boot, axis=1).sum(axis=1)
    b_den = np.take_along_axis(den[which], boot, axis=1).sum(axis=1)
    ok = b_den > 0
    stats = b_num[ok] / b_den[ok]
    valid_rep = per_rep[~np.isnan(per_rep)]
    return {"point": float(valid_rep.mean()) if len(valid_rep) else None,
            "replicate_p2_5": float(np.percentile(valid_rep, 2.5)) if len(valid_rep) else None,
            "replicate_p97_5": float(np.percentile(valid_rep, 97.5)) if len(valid_rep) else None,
            "ci95": [float(np.percentile(stats, 2.5)), float(np.percentile(stats, 97.5))] if len(stats) else None,
            "numerator_mean": float(tot_num.mean()), "denominator_mean": float(tot_den.mean()),
            "bootstrap_dropped_zero_denominator": int((~ok).sum())}


# ---------------------------------------------------------------- phân tích chính

def base_arrays(frame: pd.DataFrame) -> Dict[str, Any]:
    stime = pd.to_numeric(frame.stime.astype("string").str.strip(), errors="coerce").to_numpy(dtype=float)
    if np.isnan(stime).any():
        raise ValueError("stime không đọc được; protocol giả định mọi dòng có stime (#200: 205941/205941)")
    cycle_of, cycles = assign_cycles(stime, frame.period.to_numpy())
    src, _ = pd.factorize(frame.srcip.astype(str), sort=False)
    dst, _ = pd.factorize(frame.dstip.astype(str), sort=False)
    svc, _ = pd.factorize(frame.service.astype(str), sort=False)
    return {"stime": stime, "window": np.floor(stime / WINDOW_SECONDS).astype(np.int64), "cycle_of": cycle_of,
            "cycles": cycles, "src": src.astype(np.int64), "dst": dst.astype(np.int64),
            "svc": svc.astype(np.int64), "score": frame.score.to_numpy(dtype=float),
            "label": frame.label.to_numpy(dtype=int)}


def analyse(frame: pd.DataFrame, n_values: Sequence[int] = N_VALUES, replicates: int = REPLICATES,
            draws: int = BOOTSTRAP_DRAWS) -> Dict[str, Any]:
    """frame: score, label, period, srcip, dstip, service, stime (một dòng mỗi flow validation)."""
    started = time.process_time()
    base = base_arrays(frame)
    cycles, cycle_of = base["cycles"], base["cycle_of"]
    n_cycles = len(cycles)
    score, labels, window = base["score"], base["label"], base["window"]
    calib = cycles.cycle[cycles.segment == "calibration"].to_numpy(dtype=np.int64)
    scope_ids = {"all": cycles.cycle.to_numpy(dtype=np.int64),
                 "evaluation": cycles.cycle[cycles.segment.isin(["E1", "E2"])].to_numpy(dtype=np.int64)}
    boot = {s: bootstrap_indices(len(ids), draws, BOOTSTRAP_SEED + i) for i, (s, ids) in enumerate(scope_ids.items())}

    # Mức B trên dữ liệu gốc (N = 1), chỉ từ số case mỗi chu kỳ calibration tại t_R; không dùng nhãn.
    original = key_ints(base, base["src"])
    budgets: Dict[str, Dict[str, Any]] = {}
    for key in KEYS:
        code = case_codes(original[key], window)
        counts = per_cycle_stats(code, cycle_of, score, np.zeros_like(labels), n_cycles, [])["cases"]
        budgets[key] = budget_levels(counts[calib])
    shared = budgets[SHARED_BUDGET_KEY]["budgets"]
    used = {key: sorted(set(budgets[key]["budgets"]) | set(shared)) for key in KEYS}

    attacker_src = np.unique(base["src"][labels == 1])
    results: Dict[str, Dict[str, Any]] = {key: {} for key in KEYS}
    invariance: Dict[str, bool] = {}
    reference_dst: Dict[str, Dict[str, np.ndarray]] = {}
    for n in n_values:
        reps = 1 if n == 1 else replicates
        stacks: Dict[str, Dict[str, List[np.ndarray]]] = {key: {} for key in KEYS}
        for r in range(reps):
            pseudo = split_sources(base["src"], labels, n, split_rng(n, r))
            keys = key_ints(base, pseudo)
            for key in KEYS:
                stats = per_cycle_stats(case_codes(keys[key], window), cycle_of, score, labels, n_cycles, used[key])
                for name, arr in stats.items():
                    stacks[key].setdefault(name, []).append(arr)
        for key in KEYS:
            arrays = {name: np.vstack(v) for name, v in stacks[key].items()}
            if key != "src_5m":
                ref = reference_dst.setdefault(key, {k: v[0] for k, v in arrays.items()})
                invariance[f"{key}|N{n}"] = bool(all(np.array_equal(arrays[k], np.broadcast_to(ref[k], arrays[k].shape))
                                                     for k in ref))
            block: Dict[str, Any] = {"replicates": reps, "reduction": {}, "recall": {}}
            for scope in SCOPES:
                ids = scope_ids[scope]
                block["reduction"][scope] = {
                    **ratio_summary(arrays["alerts"], arrays["cases"], ids, boot[scope]),
                    "alerts": int(arrays["alerts"][:, ids].sum(axis=1)[0]),
                    "cases_mean": float(arrays["cases"][:, ids].sum(axis=1).mean()),
                    "cases_replicate_range": [int(arrays["cases"][:, ids].sum(axis=1).min()),
                                              int(arrays["cases"][:, ids].sum(axis=1).max())]}
            ev, eb = scope_ids["evaluation"], boot["evaluation"]
            block["recall"]["stored_no_budget"] = ratio_summary(arrays["attack_cases_stored"],
                                                                arrays["attack_cases_reference"], ev, eb)
            for b in used[key]:
                block["recall"][f"B{b}"] = {
                    "budget": b,
                    "budget_source": sorted({f"{key}_p{q}" for q, v in budgets[key]["levels_by_quantile"].items()
                                              if v == b} | {f"{SHARED_BUDGET_KEY}_p{q}" for q, v in
                                                            budgets[SHARED_BUDGET_KEY]["levels_by_quantile"].items()
                                                            if v == b}),
                    "case_recall_in_budget": ratio_summary(arrays[f"attack_cases_in_budget_B{b}"],
                                                           arrays["attack_cases_reference"], ev, eb),
                    "attack_flow_share_in_budget": ratio_summary(arrays[f"attack_flows_in_budget_B{b}"],
                                                                 arrays["attack_flows"], ev, eb),
                    "cycles_over_budget_mean": float((arrays["cases"][:, ev] > b).sum(axis=1).mean()),
                }
            results[key][str(n)] = block
    return {
        "denominators": {"validation_rows": int(len(frame)), "attacks": int(np.sum(labels == 1)),
                         "benign": int(np.sum(labels == 0)), "alerts_tR": int(np.sum(score >= T_R)),
                         "cycles": {s: int(np.sum(cycles.segment == s)) for s in ("calibration", "E1", "E2")},
                         "cycles_all": int(n_cycles), "cycles_evaluation": int(len(scope_ids["evaluation"])),
                         "rows_without_cycle": int(np.sum(cycle_of < 0)),
                         "attacker_source_ips": int(len(attacker_src)),
                         "attack_flows_split": int(np.sum(labels == 1)),
                         "benign_flows_from_attacker_ips": int(np.sum((labels == 0) & np.isin(base["src"], attacker_src))),
                         "alerts_benign_from_attacker_ips": int(np.sum((labels == 0) & (score >= T_R)
                                                                       & np.isin(base["src"], attacker_src)))},
        "budgets": {k: {**v, "used": used[k], "primary": v["levels_by_quantile"][PRIMARY_QUANTILE]}
                    for k, v in budgets.items()},
        "n_values": list(n_values), "replicates_declared": replicates, "bootstrap_draws": draws,
        "bootstrap_seed": BOOTSTRAP_SEED, "split_seed": SPLIT_SEED,
        "dst_keys_invariant_to_split": invariance, "results": results,
        "cpu_seconds_analysis": round(time.process_time() - started, 1),
    }


def n1_check(report: Dict[str, Any], previous: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """N = 1 src_5m phải tái lập #200 (fixed_tR, đoạn evaluation)."""
    if previous is None:
        return {"available": False}
    ours = report["results"]["src_5m"]["1"]
    rows = [r for r in previous["case_definitions"]["src_5m"]["results"]
            if r["segment"] == "evaluation" and r["method"] in ("fixed_tR", "no_budget_tR")]
    checks = []
    for r in rows:
        if r["method"] == "no_budget_tR":
            got = ours["recall"]["stored_no_budget"]
            mine = (int(round(got["numerator_mean"])), int(round(got["denominator_mean"])))
        else:
            got = ours["recall"].get(f"B{r['budget']}")
            if got is None:
                continue
            c = got["case_recall_in_budget"]
            mine = (int(round(c["numerator_mean"])), int(round(c["denominator_mean"])))
        theirs = (r["attack_cases_in_budget"], r["attack_cases_reference"])
        checks.append({"budget": r["budget"], "method": r["method"], "pr200": list(theirs), "here": list(mine),
                       "match": mine == theirs})
    cases_here = int(round(ours["reduction"]["evaluation"]["cases_mean"]))
    cases_200 = int(rows[0]["cases"]) if rows else None
    return {"available": True, "cases_evaluation_pr200": cases_200, "cases_evaluation_here": cases_here,
            "cases_match": cases_here == cases_200, "recall": checks,
            "all_match": cases_here == cases_200 and all(c["match"] for c in checks)}


# ---------------------------------------------------------------- output

def curve_rows(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    for key, by_n in report["results"].items():
        for n, block in by_n.items():
            for scope, red in block["reduction"].items():
                rows.append({"key": key, "N": n, "metric": "alerts_per_case", "scope": scope, "budget": "",
                             **_flat(red)})
            rows.append({"key": key, "N": n, "metric": "case_recall_stored_no_budget", "scope": "evaluation",
                         "budget": "", **_flat(block["recall"]["stored_no_budget"])})
            for name, rec in block["recall"].items():
                if name == "stored_no_budget":
                    continue
                for metric in ("case_recall_in_budget", "attack_flow_share_in_budget"):
                    rows.append({"key": key, "N": n, "metric": metric, "scope": "evaluation",
                                 "budget": rec["budget"], **_flat(rec[metric])})
    return rows


def _flat(s: Dict[str, Any]) -> Dict[str, Any]:
    ci = s.get("ci95") or [None, None]
    return {"point": s["point"], "ci95_low": ci[0], "ci95_high": ci[1], "replicate_p2_5": s["replicate_p2_5"],
            "replicate_p97_5": s["replicate_p97_5"], "numerator_mean": s["numerator_mean"],
            "denominator_mean": s["denominator_mean"]}


def write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in row.items()})


def run(raw_root: Path, output_dir: Path, scores: Path, ids: Path, ground_truth: Path, commit: str = "unknown",
        replicates: int = REPLICATES) -> Dict[str, Any]:
    started = time.process_time()
    inputs = check_inputs({"scores": scores, "ids": ids, "ground_truth": ground_truth})
    raw = read_raw_columns(raw_root, columns=STRESS_RAW_COLUMNS)
    frame = load_validation(scores, ids, ground_truth, raw)
    result = analyse(frame, replicates=replicates)
    previous_path = REPO_ROOT / CASE_REVIEW_REPORT
    previous = json.loads(previous_path.read_text(encoding="utf-8")) if previous_path.exists() else None
    report = {"protocol": PROTOCOL, "protocol_sha256": sha256_file(REPO_ROOT / PROTOCOL), "code_commit": commit,
              "test_split_accessed": False, "model_trained": False, "threshold_t_R": T_R,
              "cycle_minutes": CYCLE_SECONDS // 60, "window_minutes": WINDOW_SECONDS // 60,
              "input_sha256": inputs, "ip_in_output": False,
              "nature": "mô phỏng stress offline trong evaluator; nhãn chỉ dùng để chọn flow tấn công cần tách và để đo",
              **result}
    report["n1_reproduces_pr200"] = n1_check(report, previous)
    report["cpu_seconds_total"] = round(time.process_time() - started, 1)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "case-grouping-stress.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n",
                                                          encoding="utf-8")
    write_csv(output_dir / "stress-curve.csv", curve_rows(report))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--scores", type=Path, default=REPO_ROOT / DEFAULT_SCORES)
    parser.add_argument("--ids", type=Path, default=REPO_ROOT / DEFAULT_IDS)
    parser.add_argument("--ground-truth", type=Path, default=REPO_ROOT / DEFAULT_GROUND_TRUTH)
    parser.add_argument("--replicates", type=int, default=REPLICATES,
                        help="Chỉ để chạy thử ước tính thời gian; kết quả chính dùng giá trị protocol.")
    parser.add_argument("--commit", default=None)
    args = parser.parse_args()
    report = run(args.raw_root, args.output_dir, args.scores, args.ids, args.ground_truth,
                 commit=args.commit or git_commit(), replicates=args.replicates)
    print(json.dumps({"denominators": report["denominators"], "n1": report["n1_reproduces_pr200"],
                      "cpu_seconds_total": report["cpu_seconds_total"]}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
