"""Test nhỏ cho evaluation/case_grouping_stress.py với dữ liệu tổng hợp (IP giả trong dải tài liệu)."""
import json

import numpy as np
import pandas as pd

from evaluation import case_grouping_stress as cs
from evaluation import case_review_budget as cb
from evaluation.base_rate_precision import period_of

P1_T0 = 1421928000  # 2015-01-22 12:00 UTC, bội của 900 giây
P2_T0 = 1424217600  # 2015-02-18 00:00 UTC


def _synthetic(seed=0, p1_cycles=6, p2_cycles=6):
    """Host benign điểm thấp; 2 IP tấn công phát nhiều flow attack điểm cao và vài flow benign có alert."""
    rng = np.random.default_rng(seed)
    rows = []
    for base, n in ((P1_T0, p1_cycles), (P2_T0, p2_cycles)):
        for c in range(n):
            start = base + 900 * c
            for i in range(30):
                rows.append(("192.0.2.%d" % (i % 6), "203.0.113.9", "dns", start + 25 * i,
                             float(rng.uniform(0, 0.5)), 0))
            if c % 3 == 2:
                continue
            for h in range(2):
                for j in range(40):
                    rows.append(("198.51.100.%d" % h, "203.0.113.%d" % (j % 3), ("http", "ftp")[j % 2],
                                 start + 20 * j + h, float(rng.uniform(0.62, 1.0)), 1))
                rows.append(("198.51.100.%d" % h, "203.0.113.50", "-", start + 7, 0.9, 0))
    frame = pd.DataFrame(rows, columns=["srcip", "dstip", "service", "stime", "score", "label"])
    frame["stime"] = frame.stime.astype(int).astype(str)
    frame["period"] = period_of(frame.stime)
    return frame


def test_split_n1_is_identity_and_benign_unchanged():
    src = np.array([0, 0, 1, 2, 2, 2], dtype=np.int64)
    labels = np.array([1, 0, 0, 1, 1, 0])
    assert np.array_equal(cs.split_sources(src, labels, 1, cs.split_rng(1, 0)), src)
    pseudo = cs.split_sources(src, labels, 64, cs.split_rng(64, 3))
    assert np.array_equal(pseudo[labels == 0], src[labels == 0])
    n_src = 3
    assert np.array_equal(pseudo % n_src, src)  # X#k vẫn thuộc IP gốc X
    assert (pseudo // n_src).max() < 64


def test_split_is_seeded_and_roughly_uniform():
    src = np.zeros(64000, dtype=np.int64)
    labels = np.ones(64000, dtype=int)
    a = cs.split_sources(src, labels, 8, cs.split_rng(8, 1))
    b = cs.split_sources(src, labels, 8, cs.split_rng(8, 1))
    assert np.array_equal(a, b)
    counts = np.bincount(a)
    assert len(counts) == 8 and counts.min() > 7500 and counts.max() < 8500


def test_case_codes_follow_first_appearance():
    codes = cs.case_codes(np.array([5, 5, 2, 5, 2]), np.array([10, 11, 10, 10, 10]))
    assert codes.tolist() == [0, 1, 2, 0, 2]


def test_review_rank_matches_pr200_order():
    rng = np.random.default_rng(1)
    code = rng.integers(0, 15, size=200)
    score = np.round(rng.uniform(0.62, 1.0, size=200), 2)
    cycle = np.zeros(200, dtype=np.int64)
    ranked = cs.review_rank(cycle, code, score)
    cc = cb.CycleCases(*(lambda o: (code[o], score[o]))(np.argsort(code, kind="mergesort")))
    _, picked = cb.in_budget_cases(cc, cb.T_R, 15)
    assert ranked.code.tolist() == picked.tolist()


def test_grouping_and_budget_do_not_use_labels():
    frame = _synthetic()
    base = cs.base_arrays(frame)
    pseudo = cs.split_sources(base["src"], base["label"], 4, cs.split_rng(4, 0))
    keys = cs.key_ints(base, pseudo)
    code = cs.case_codes(keys["src_5m"], base["window"])
    n_cycles = len(base["cycles"])
    a = cs.per_cycle_stats(code, base["cycle_of"], base["score"], base["label"], n_cycles, [1, 3])
    b = cs.per_cycle_stats(code, base["cycle_of"], base["score"], np.zeros_like(base["label"]), n_cycles, [1, 3])
    assert np.array_equal(a["cases"], b["cases"]) and np.array_equal(a["alerts"], b["alerts"])


def test_analyse_dst_keys_invariant_src_reduction_falls():
    frame = _synthetic()
    report = cs.analyse(frame, n_values=(1, 2, 8), replicates=5, draws=200)
    assert all(report["dst_keys_invariant_to_split"].values())
    red = {n: report["results"]["src_5m"][n]["reduction"]["all"]["point"] for n in ("1", "2", "8")}
    assert red["1"] > red["2"] > red["8"]
    for key in ("dst_5m", "dst_service_5m"):
        pts = {report["results"][key][n]["reduction"]["all"]["point"] for n in ("1", "2", "8")}
        assert len(pts) == 1
    alerts = {report["results"]["src_5m"][n]["reduction"]["all"]["alerts"] for n in ("1", "2", "8")}
    assert alerts == {report["denominators"]["alerts_tR"]}
    b = report["budgets"]["src_5m"]["primary"]
    rec = {n: report["results"]["src_5m"][n]["recall"][f"B{b}"]["case_recall_in_budget"]["point"]
           for n in ("1", "8")}
    assert rec["8"] <= rec["1"]
    assert report["results"]["src_5m"]["1"]["replicates"] == 1
    assert report["denominators"]["attacker_source_ips"] == 2
    lo, hi = report["results"]["src_5m"]["8"]["reduction"]["all"]["ci95"]
    assert lo <= hi


def test_attack_flow_denominator_constant_across_n():
    frame = _synthetic()
    report = cs.analyse(frame, n_values=(1, 4), replicates=3, draws=100)
    b = report["budgets"]["src_5m"]["primary"]
    dens = {report["results"]["src_5m"][n]["recall"][f"B{b}"]["attack_flow_share_in_budget"]["denominator_mean"]
            for n in ("1", "4")}
    assert len(dens) == 1


def test_bootstrap_deterministic_and_output_has_no_ip():
    frame = _synthetic()
    r1 = cs.analyse(frame, n_values=(1, 4), replicates=3, draws=100)
    r2 = cs.analyse(frame, n_values=(1, 4), replicates=3, draws=100)
    r1.pop("cpu_seconds_analysis"), r2.pop("cpu_seconds_analysis")
    assert r1 == r2
    text = json.dumps(r1) + json.dumps(cs.curve_rows(r1))
    for prefix in ("192.0.2", "198.51.100", "203.0.113"):
        assert prefix not in text


def test_ratio_summary_uses_all_replicates():
    num = np.array([[1, 1], [3, 3]])
    den = np.array([[2, 2], [2, 2]])
    s = cs.ratio_summary(num, den, np.array([0, 1]), cs.bootstrap_indices(2, 50, 0))
    assert s["point"] == 1.0 and s["replicate_p2_5"] < s["replicate_p97_5"]
