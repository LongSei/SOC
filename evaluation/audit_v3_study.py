"""Mô phỏng theo protocol data/protocols/audit-sampling.v3.json (chạy trên laptop, chỉ đọc score đã chấm).

Không train, không chấm lại model, không đọc test. Nhãn validation và nhãn ns-3 chỉ đóng vai câu trả lời
của analyst cho flow được chọn và làm giá trị thật.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from evaluation.audit_channel_v3 import (
    DESIGN_STRATA,
    DESIGNS,
    FLAGGED,
    PROTOCOL,
    RECALL_TARGET,
    _compact,
    _json_default,
    assign_cells,
    cell_counts,
    cell_probs,
    clopper_pearson,
    load_inputs,
    make_period,
    newcombe_diff,
    pooled,
    run_chain,
    source_table,
    summarize_period,
    tier_cuts,
)
from evaluation.audit_sampling import REPO_ROOT, T_R, git_commit, sha256_file

QUANTILE = 0.995
T_085 = 0.85
R_PRIMARY, R_SECONDARY = 0.981, 0.95
K_BENIGN_PRIMARY, K_BENIGN_HEAVY = 1000, 10000
BUDGETS_VB = (250, 500, 750, 900, 1000, 1500, 2000, 3000, 5000)
BUDGETS_1M = (1000, 2000, 3000, 5000, 7500, 10000, 15000, 20000)
VOLUME_1M = 1_000_000
WARMUP, DROP_PERIODS, HORIZON = 5, 5, 30
REPLICATES = 2000
SEED_BASE = 20261213
POWER_MIN, FALSE_ALARM_MAX, COVERAGE_MIN, AUDIT_MAX = 0.90, 0.05, 0.94, 1000.0
PRIMARY_DESIGN = "v3_neyman"
EXPECTED = {
    "v0_model_sha256": "9bb2a0b4fb89d7f0b5b313a01ae69289c6b9493434cf30025ccd1ac6866723bf",
    "v3_model_sha256": "d7575ab670ab8e4d59d1d99008b62e16d31e1913f8ecc10890a4326c4e09edbb",
    "ns3_replay_sha256": "2aed2935e8ec2f70ba0aa113193d519f64a546297ac8a1959213a262bb642edd",
    "ns3_ground_truth_sha256": "4913d106ef2399004cdee7c02c64b0385b4f826cc29372c3713f0ba6aa473bc9",
    "ns3_v0_scores_sha256": "c19279346c8a29b856b6b085b6d34ae148aa127b21addf90a27e543db011dd8e",
    "lofo_npz_sha256": "6b84bb955330d297f38247a4979975ef214f8fe6ba8191e9a5c451a788d16ef5",
}


def verify_inputs(data: Mapping[str, Any]) -> None:
    """Hash bundle và file ns-3 theo protocol; kiểm tái lập trên máy thuê phải đạt."""
    rep = data["scoring_report"]
    got = {"v0_model_sha256": rep["bundles"]["V0"]["model_sha256"], "v3_model_sha256": rep["bundles"]["V3"]["model_sha256"],
           "ns3_replay_sha256": rep["inputs"]["ns3_replay_sha256"],
           "ns3_ground_truth_sha256": data["hashes"]["ns3_ground_truth"],
           "ns3_v0_scores_sha256": rep["inputs"]["ns3_v0_scores_sha256"], "lofo_npz_sha256": rep["inputs"]["lofo_npz_sha256"]}
    bad = [k for k, v in EXPECTED.items() if v is None or got[k] != v]
    if bad:
        raise ValueError("Hash lệch protocol: " + ", ".join(bad))
    if not all(c.get("ok") for c in rep["checks"].values()) or len(rep["checks"]) != 3:
        raise ValueError("Kiểm tái lập trên máy thuê chưa đạt")


def inject_count(tp: int, fn_base: int, target_recall: float) -> int:
    """K = round(TP (1/R - 1)) - FN_base (như v2), không âm."""
    return max(0, int(round(tp * (1.0 / target_recall - 1.0))) - int(fn_base))


def build(data: Mapping[str, Any], with_d: bool = True) -> Dict[str, Any]:
    """Ngưỡng tầng trên V_A, số đếm theo ô của V_B và xác suất ô của flow ns-3 ở t_R và 0,85."""
    val, ns3 = data["validation"], data["ns3"]
    va, vb = val[val.half == "V_A"], val[val.half == "V_B"]
    cuts = tier_cuts(va.s_v0.to_numpy(), va.s_v3.to_numpy() if with_d else None, va.nov.to_numpy(), T_R, QUANTILE)

    def cells(frame, threshold, rows=None):
        f = frame if rows is None else frame[rows]
        return assign_cells(f.s_v0.to_numpy(), f.s_v3.to_numpy() if with_d else None, f.nov.to_numpy(), threshold,
                            cuts["d_cut"], cuts["u_cut"])

    att, ben = ns3.label.to_numpy() == 1, ns3.label.to_numpy() == 0
    out: Dict[str, Any] = {"cuts": cuts, "with_d": with_d, "thresholds": {}}
    for name, t in (("t_R", T_R), ("t_0.85", T_085)):
        c_vb = cells(vb, t)
        c_ns3 = cells(ns3, t)
        orig = cell_counts(c_vb, vb.label.to_numpy())
        pa_all = cell_probs(c_ns3[att])
        score_only = np.isin(c_ns3[att], [6, 7, 8])  # tier "-" x (low, mid, high): không vào D hay N
        pa_score = cell_probs(c_ns3[att][score_only]) if score_only.any() else pa_all * 0
        out["thresholds"][name] = {"threshold": t, "orig": orig, "pa": pa_all, "pa_score_only": pa_score,
                                   "pb": cell_probs(c_ns3[ben]),
                                   "tp": int(orig["attack"][FLAGGED]), "fp": int(orig["benign"][FLAGGED]),
                                   "fn": int(orig["attack"][:FLAGGED].sum()),
                                   "ns3_attack_score_only_flows": int(score_only.sum())}
    base = out["thresholds"]["t_R"]
    out["k_attack"] = {R_PRIMARY: inject_count(base["tp"], base["fn"], R_PRIMARY),
                       R_SECONDARY: inject_count(base["tp"], base["fn"], R_SECONDARY)}
    out["vb_total"] = int(len(vb))
    out["sources"] = {
        "V_A_unflagged_all": source_table(va[va.s_v0 < T_R], T_R, cuts, with_d),
        "V_B_benign": source_table(vb[vb.label == 0], T_R, cuts, with_d),
        "V_B_attack": source_table(vb[vb.label == 1], T_R, cuts, with_d),
        "ns3_benign": source_table(ns3[ben], T_R, cuts, with_d),
        "ns3_attack": source_table(ns3[att], T_R, cuts, with_d),
        "ns3_attack_by_scenario": {s: source_table(ns3[att & (ns3.scenario.to_numpy() == s)], T_R, cuts, with_d)
                                   for s in sorted(set(ns3.scenario[att]))},
    }
    return out


def chain_periods(pops: Mapping[str, Any], scenario: str, k_benign: int, scale: float = 1.0) -> List[Dict[str, Any]]:
    tr, t85 = pops["thresholds"]["t_R"], pops["thresholds"]["t_0.85"]
    healthy = make_period(tr["orig"], tr["pa"], tr["pb"], 0, k_benign, scale)
    if scenario == "H":
        return [healthy] * HORIZON
    if scenario == "S2":
        drop = make_period(t85["orig"], t85["pa"], t85["pb"], 0, k_benign, scale)
    elif scenario == "S3":
        drop = make_period(tr["orig"], tr["pa"], tr["pb"], pops["k_attack"][R_PRIMARY], k_benign, scale)
    elif scenario == "S3_R095":
        drop = make_period(tr["orig"], tr["pa"], tr["pb"], pops["k_attack"][R_SECONDARY], k_benign, scale)
    elif scenario == "S3c":
        drop = make_period(tr["orig"], tr["pa_score_only"], tr["pb"], pops["k_attack"][R_PRIMARY], k_benign, scale)
    else:
        raise ValueError(scenario)
    return [healthy] * WARMUP + [drop] * DROP_PERIODS


def summarize_chain(periods: List[Dict[str, Any]], scenario: str, replicates: int) -> Dict[str, Any]:
    alarms = np.vstack([p["alarm"] for p in periods])
    retrain = np.vstack([p["retrain"] for p in periods])
    out: Dict[str, Any] = {"alarm_rate_by_period": [float(a.mean()) for a in alarms],
                           "audited_mean_by_period": [p["audited_mean"] for p in periods]}
    if scenario == "H":
        any_retrain = retrain.any(axis=0)
        any_alarm = alarms.any(axis=0)
        out.update({
            "false_alarm_per_period": pooled(periods, "alarm", replicates),
            "false_alarm_alt_ci_per_period": pooled(periods, "alarm_alt", replicates),
            "coverage_pooled": pooled(periods, "cover", replicates),
            "coverage_alt_pooled": pooled(periods, "cover_alt", replicates),
            "false_retrain_over_horizon": {"rate": float(any_retrain.mean()),
                                           "cp95": clopper_pearson(int(any_retrain.sum()), replicates)},
            "any_alarm_over_horizon": float(any_alarm.mean()),
            "coverage_given_zero_found": _zero_cov(periods, "cover"),
            "coverage_alt_given_zero_found": _zero_cov(periods, "cover_alt"),
            "last_period": summarize_period(periods[-1], replicates),
        })
        return out
    onset = WARMUP
    after = alarms[onset:]
    first = np.where(after.any(axis=0), after.argmax(axis=0) + 1, 0)
    out.update({
        "warmup_last": summarize_period(periods[onset - 1], replicates),
        "onset": summarize_period(periods[onset], replicates),
        "drop_periods": [summarize_period(p, replicates) for p in periods[onset + 1:]],
        "detected_within_periods": [float(np.mean((first >= 1) & (first <= j))) for j in range(1, DROP_PERIODS + 1)],
        "retrain_within_drop": float(retrain[onset:].any(axis=0).mean()),
        "coverage_adaptive_pooled": pooled(periods[onset + 1:], "cover", replicates),
        "coverage_alt_adaptive_pooled": pooled(periods[onset + 1:], "cover_alt", replicates),
    })
    for p in out["drop_periods"]:
        for key in ("design_N_hat_mean", "N_mean", "positives_by_stratum_mean", "audited_by_source_mean",
                    "attacks_audited_by_source_mean"):
            p.pop(key, None)
    return out


def _zero_cov(periods: Sequence[Mapping[str, Any]], key: str) -> Optional[Dict[str, Any]]:
    cov = np.concatenate([p[key][p["found_zero"]] for p in periods])
    if not len(cov):
        return None
    return {"rate": float(cov.mean()), "n_period_replicates": int(len(cov)),
            "cp95_naive": clopper_pearson(int(cov.sum()), len(cov))}


def simulate(scores_dir: Path, ns3_ground_truth: Path, output_dir: Path, replicates: Optional[int] = None,
             verify: bool = True, data: Optional[Mapping[str, Any]] = None, with_d: bool = True,
             budgets_vb: Sequence[int] = BUDGETS_VB, budgets_1m: Sequence[int] = BUDGETS_1M) -> Dict[str, Any]:
    replicates = replicates or REPLICATES
    data = data or load_inputs(scores_dir, ns3_ground_truth, verify=verify)
    if verify:
        verify_inputs(data)
    pops = build(data, with_d=with_d)
    index = 0

    def rng() -> np.random.Generator:
        nonlocal index
        index += 1
        return np.random.default_rng(SEED_BASE + index - 1)

    def run(scenario: str, design: str, budget: int, analyst: str = "perfect", k_benign: int = K_BENIGN_PRIMARY,
            scale: float = 1.0) -> Dict[str, Any]:
        periods = chain_periods(pops, scenario, k_benign, scale)
        chain = run_chain(periods, design, budget, rng(), replicates, analyst)
        return {"scenario": scenario, "design": design, "budget": budget, "analyst": analyst, "k_benign": k_benign,
                "scale": scale, **summarize_chain(chain, scenario, replicates)}

    grid: List[Dict[str, Any]] = []
    for scenario in ("H", "S3", "S2", "S3_R095", "S3c"):
        for design in DESIGNS:
            for budget in budgets_vb:
                for analyst in ("perfect", "noisy_double"):
                    grid.append(run(scenario, design, budget, analyst))
    heavy = [run(s, d, b, "perfect", K_BENIGN_HEAVY) for s in ("H", "S3") for d in DESIGNS for b in budgets_vb]
    scale = VOLUME_1M / pops["vb_total"]
    volume = [run(s, d, b, "perfect", K_BENIGN_PRIMARY, scale) for s in ("H", "S3", "S2") for d in DESIGNS
              for b in budgets_1m]

    verdicts = decide(grid, volume, replicates)
    report = {
        "protocol": PROTOCOL, "protocol_sha256": sha256_file(REPO_ROOT / PROTOCOL) if (REPO_ROOT / PROTOCOL).is_file()
        else None, "commit": git_commit(), "replicates": replicates, "seed_base": SEED_BASE, "chains_run": index,
        "inputs": {**data.get("hashes", {}), "scoring_report": _scoring_summary(data.get("scoring_report"))},
        "cuts": pops["cuts"], "with_disagreement_tier": with_d, "quantile": QUANTILE,
        "k_attack": {str(k): v for k, v in pops["k_attack"].items()}, "k_benign": {"primary": K_BENIGN_PRIMARY,
                                                                                    "heavy": K_BENIGN_HEAVY},
        "populations": {name: {"threshold": t["threshold"], "tp": t["tp"], "fp": t["fp"], "fn": t["fn"],
                               "orig_attack_by_cell": t["orig"]["attack"], "orig_benign_by_cell": t["orig"]["benign"],
                               "ns3_attack_cell_probs": t["pa"], "ns3_benign_cell_probs": t["pb"],
                               "ns3_attack_score_only_flows": t["ns3_attack_score_only_flows"]}
                        for name, t in pops["thresholds"].items()},
        "vb_total_flows": pops["vb_total"], "volume_scale_1m": scale,
        "sources": pops["sources"],
        "verdicts": verdicts,
        "grid_V_B": grid, "benign_heavy": heavy, "volume_1m": volume,
    }
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    head = {k: v for k, v in report.items() if k not in ("grid_V_B", "benign_heavy", "volume_1m")}
    text = json.dumps(_compact(head), ensure_ascii=False, indent=1, default=_json_default)[:-2]
    for key in ("grid_V_B", "benign_heavy", "volume_1m"):
        text += f',\n "{key}": [\n' + ",\n".join(
            "  " + json.dumps(_compact(c), ensure_ascii=False, separators=(",", ":"), default=_json_default)
            for c in report[key]) + "\n ]"
    (output_dir / "audit-sampling-v3.json").write_text(text + "\n}\n", encoding="utf-8")
    return report


def _scoring_summary(rep: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    if not rep:
        return None
    return {k: rep.get(k) for k in ("commit", "bundles", "inputs", "checks", "outputs", "if_params",
                                    "normal_train_rows", "environment")}


def _pick(cells: Sequence[Mapping[str, Any]], **kw: Any) -> Optional[Mapping[str, Any]]:
    for c in cells:
        if all(c.get(k) == v for k, v in kw.items()):
            return c
    return None


def n90(cells: Sequence[Mapping[str, Any]], scenario: str, design: str, budgets: Sequence[int],
        **kw: Any) -> Optional[Dict[str, Any]]:
    """Ngân sách nhỏ nhất trong lưới có cận dưới CP 95% của power ở kỳ khởi phát >= 0,90."""
    for b in budgets:
        c = _pick(cells, scenario=scenario, design=design, budget=b, **kw)
        if c and c["onset"]["alarm"]["cp95"][0] >= POWER_MIN:
            return {"budget": b, "audited_mean_onset": c["onset"]["audited_mean"],
                    "power": c["onset"]["alarm"]["rate"], "power_cp95": c["onset"]["alarm"]["cp95"]}
    return None


def decide(grid: Sequence[Mapping[str, Any]], volume: Sequence[Mapping[str, Any]], replicates: int) -> Dict[str, Any]:
    budgets = sorted({c["budget"] for c in grid})
    perfect = [c for c in grid if c["analyst"] == "perfect" and c["k_benign"] == K_BENIGN_PRIMARY]
    best = n90(perfect, "S3", PRIMARY_DESIGN, budgets)
    p1 = bool(best and best["audited_mean_onset"] <= AUDIT_MAX)
    b_eval = best["budget"] if p1 else 1000
    s3 = {d: _pick(perfect, scenario="S3", design=d, budget=b_eval) for d in DESIGNS}
    k = {d: s3[d]["onset"]["alarm"]["k"] for d in DESIGNS}
    diff_v2 = newcombe_diff(k[PRIMARY_DESIGN], replicates, k["v2"], replicates)
    p2 = diff_v2[0] > 0
    h = _pick(perfect, scenario="H", design=PRIMARY_DESIGN, budget=b_eval)
    s2 = _pick(perfect, scenario="S2", design=PRIMARY_DESIGN, budget=b_eval)
    g1 = h["false_alarm_per_period"]["cp95_n_chains"][1] <= FALSE_ALARM_MAX
    g2 = s2["onset"]["alarm"]["cp95"][0] >= POWER_MIN
    cov = {"S3_onset": s3[PRIMARY_DESIGN]["onset"]["coverage"]["cp95"][0],
           "S2_onset": s2["onset"]["coverage"]["cp95"][0],
           "H_pooled": h["coverage_pooled"]["cp95_n_chains"][0]}
    g3 = all(v >= COVERAGE_MIN for v in cov.values())
    alt_checks = alt_ci_checks(perfect, b_eval)
    vol = {}
    for scenario in ("S3", "S2"):
        vol[scenario] = {d: n90(volume, scenario, d, sorted({c["budget"] for c in volume})) for d in DESIGNS}
    for d in DESIGNS:
        hv = [c for c in volume if c["scenario"] == "H" and c["design"] == d]
        vol.setdefault("H_false_alarm", {})[d] = {c["budget"]: c["false_alarm_per_period"]["rate"] for c in hv}
    return {
        "primary": {
            "design": PRIMARY_DESIGN, "scenario": "S3 (ns-3, R = 0,981, K_B = 1.000), kỳ khởi phát",
            "n90_primary_design": best,
            "P1_power_lb_ge_0.90_with_audited_le_1000": p1,
            "evaluated_budget": b_eval,
            "power_by_design_at_budget": {d: {"rate": s3[d]["onset"]["alarm"]["rate"], "cp95": s3[d]["onset"]["alarm"]["cp95"],
                                              "audited_mean": s3[d]["onset"]["audited_mean"],
                                              "attack_richness": s3[d]["onset"]["attack_richness"]} for d in DESIGNS},
            "diff_vs_v2_newcombe95": diff_v2,
            "P2_better_than_v2_same_budget": p2,
            "n90_by_design": {d: n90(perfect, "S3", d, budgets) for d in DESIGNS},
            "verdict": "đạt" if (p1 and p2) else "trượt",
        },
        "guardrails": {
            "budget": b_eval,
            "G1_false_alarm_per_period_upper_le_0.05": {"value": h["false_alarm_per_period"], "pass": g1},
            "G2_near_threshold_power_lb_ge_0.90": {"value": s2["onset"]["alarm"], "pass": g2},
            "G3_coverage_lb_ge_0.94": {"value": cov, "pass": g3},
            "false_retrain_over_horizon": h["false_retrain_over_horizon"],
        },
        "alternative_ci_exploratory": alt_checks,
        "volume_1m": vol,
    }


def alt_ci_checks(cells: Sequence[Mapping[str, Any]], budget: int) -> Dict[str, Any]:
    """Kiểm độ phủ khai báo trước cho khoảng thay thế (khám phá): positive hiếm nhiều, 0 positive, tập trung, thích nghi."""
    d = PRIMARY_DESIGN
    many = _pick(cells, scenario="S3_R095", design=d, budget=budget)
    h = _pick(cells, scenario="H", design=d, budget=budget)
    conc = _pick(cells, scenario="S2", design=d, budget=budget)
    adap = _pick(cells, scenario="S3", design=d, budget=budget)
    checks = {
        "many_rare_positives_S3_R095_onset": many["onset"]["coverage_alt_ci"]["cp95"][0],
        "zero_positive_H": (h["coverage_alt_given_zero_found"] or {}).get("cp95_naive", [None])[0],
        "concentrated_S2_onset": conc["onset"]["coverage_alt_ci"]["cp95"][0],
        "adaptive_S3_after_onset": adap["coverage_alt_adaptive_pooled"]["cp95_n_chains"][0],
    }
    ok = all(v is not None and v >= COVERAGE_MIN for v in checks.values())
    return {"budget": budget, "coverage_lb": checks, "passes_declared_checks": ok,
            "power_S3_onset_alt": adap["onset"]["alarm_alt_ci"], "false_alarm_H_alt": h["false_alarm_alt_ci_per_period"],
            "note": "Chỉ khám phá; báo động chính vẫn dùng Korn-Graubard v2."}
