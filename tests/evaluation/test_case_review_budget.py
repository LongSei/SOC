"""Test nhỏ cho evaluation/case_review_budget.py với dữ liệu tổng hợp (IP giả trong dải tài liệu)."""
import json

import numpy as np
import pandas as pd
import pytest

from evaluation import case_review_budget as cb
from evaluation.base_rate_precision import period_of

P1_T0 = 1421928000  # 2015-01-22 12:00 UTC, bội của 900 giây
P2_T0 = 1424217600  # 2015-02-18 00:00 UTC
HI, MID, LO = 0.99, 0.80, 0.30


def _frame(rows):
    frame = pd.DataFrame(rows, columns=["srcip", "dstip", "stime", "score", "label"])
    frame["stime"] = frame.stime.astype(int).astype(str)
    frame["period"] = period_of(frame.stime)
    return frame


def _synthetic(seed=0, p1_cycles=8, p2_cycles=6):
    """Mỗi chu kỳ: host benign điểm thấp, vài host attack; P2 có chu kỳ tăng vọt."""
    rng = np.random.default_rng(seed)
    rows = []
    for base, n in ((P1_T0, p1_cycles), (P2_T0, p2_cycles)):
        for c in range(n):
            start = base + 900 * c
            for i in range(20):
                rows.append(("192.0.2.%d" % (i % 5), "203.0.113.9", start + 40 * i, float(rng.uniform(0, 0.5)), 0))
            hosts = 2 if c % 2 == 0 else 5
            if base == P2_T0 and c == 3:
                hosts = 9
            for h in range(hosts):
                for j in range(3):
                    rows.append(("198.51.100.%d" % h, "203.0.113.%d" % j, start + 300 * j + h,
                                 float(rng.uniform(0.62, 1.0)), int(h % 3 != 2)))
    return _frame(rows)


def test_assign_cycles_split_and_empty_bin():
    stime = np.array([P1_T0, P1_T0 + 900 * 3 + 5, P1_T0 + 900 * 5, P2_T0, P2_T0 + 900], dtype=float)
    period = period_of(pd.Series(stime.astype(int).astype(str)))
    cycle_of, cycles = cb.assign_cycles(stime, period)
    assert list(cycles.period) == ["P1"] * 6 + ["P2"] * 2
    assert list(cycles.segment) == ["calibration"] * 3 + ["E1"] * 3 + ["E2"] * 2
    assert cycle_of.tolist() == [0, 3, 5, 6, 7]


def test_update_rules_are_clamped_and_directional():
    for kind, eta in (("add", 0.05), ("mul", 0.5)):
        up = cb.update(kind, cb.T_R, 20, 2, eta)
        assert cb.T_R < up <= cb.T_H
        assert cb.update(kind, cb.T_R, 0, 2, eta) == pytest.approx(cb.T_R)
        assert cb.update(kind, cb.T_H, 1000, 2, 10.0) == pytest.approx(cb.T_H)
        assert cb.update(kind, 0.9, 2, 2, eta) == pytest.approx(0.9)
        assert cb.update(kind, 0.9, 0, 2, eta) < 0.9


def test_review_order_and_budget():
    cc = cb.CycleCases(np.array([1, 1, 2, 3, 3, 3]), np.array([0.7, 0.95, 0.95, 0.8, 0.9, 0.7]))
    n, picked = cb.in_budget_cases(cc, cb.T_R, 2)
    assert n == 3
    # Case 1 và 2 cùng max 0.95: case 1 có 2 flow nên đứng trước.
    assert picked.tolist() == [1, 2]
    n, picked = cb.in_budget_cases(cc, 0.85, None)
    assert n == 3 and sorted(picked.tolist()) == [1, 2, 3]
    n, _ = cb.in_budget_cases(cc, 0.96, 1)
    assert n == 0


def test_controller_is_online():
    cycles = [cb.CycleCases(np.arange(k), np.full(k, 0.9)) for k in (5, 1, 6, 0, 7)]
    base = cb.run_policy(cycles, 2, "add", 0.02)
    changed = cb.run_policy(cycles[:3] + [cb.CycleCases(np.arange(30), np.full(30, 0.99))] * 2, 2, "add", 0.02)
    # Ngưỡng chu kỳ k chỉ phụ thuộc chu kỳ trước k: đổi chu kỳ 3, 4 không đổi ngưỡng chu kỳ 0..3.
    assert np.allclose(base["thresholds"][:4], changed["thresholds"][:4])
    assert base["thresholds"][0] == pytest.approx(cb.T_R)
    assert base["thresholds"][1] > cb.T_R


def test_select_eta_tie_prefers_smaller_eta():
    quiet = [cb.CycleCases(np.zeros(0, dtype=np.int64), np.zeros(0))] * 4
    sel = cb.select_eta(quiet, 2, "mul")
    assert sel["selected_eta"] == min(cb.ETA_GRID["mul"])
    assert sel["warm_t0"] == pytest.approx(cb.T_R)


def test_budget_levels_round_up_and_min_one():
    levels = cb.budget_levels(np.array([0, 0, 0, 1, 2, 7]))
    assert levels["levels_by_quantile"]["50"] == 1
    assert levels["budgets"] == sorted(set(levels["levels_by_quantile"].values()))
    assert all(b >= 1 for b in levels["budgets"])
    assert cb.budget_levels(np.array([2.0, 2.0, 2.0]))["budgets"] == [2]


def _truth(frame, key="src"):
    stime = frame.stime.astype(float).to_numpy()
    cycle_of, cycles = cb.assign_cycles(stime, frame.period.to_numpy())
    struct = cb.case_structure(frame[["srcip", "dstip", "stime"]], key)
    truth = cb.Truth(cycle_of, struct["case"], struct["key"], struct["window"], stime,
                     frame.score.to_numpy(dtype=float), frame.label.to_numpy(dtype=int))
    return truth, cycles


def test_segment_metrics_split_attack_flows_outside_budget():
    t0 = P1_T0
    frame = _frame([
        ("192.0.2.1", "203.0.113.1", t0 + 10, HI, 0),       # case benign điểm cao, chiếm ngân sách
        ("198.51.100.1", "203.0.113.1", t0 + 20, MID, 1),   # attack, alert, ngoài ngân sách B=1
        ("198.51.100.2", "203.0.113.1", t0 + 30, LO, 1),    # attack, không phải alert
        ("198.51.100.3", "203.0.113.1", t0 + 900 + 5, HI, 1),  # chu kỳ sau, attack trong ngân sách
    ])
    truth, cycles = _truth(frame)
    ids = cycles.cycle.astype(int).tolist()
    cycle_bin = dict(zip(cycles.cycle.astype(int), cycles.bin.astype(int)))
    per_cycle = cb.cycle_alert_cases(truth.cycle_of, truth.case, truth.score, len(cycles))
    pol = cb.run_policy(per_cycle, 1, "fixed")
    m = cb.segment_metrics(truth, ids, pol, 1, ids, cycle_bin)
    assert m["cycles_over_budget"] == 1 and m["cases"] == 3 and m["cases_in_budget"] == 2
    assert m["attack_cases_reference"] == 3 and m["attack_cases_in_budget"] == 1
    assert m["attack_flows"] == 3 and m["attack_flows_in_budget"] == 1
    assert m["attack_flows_stored_over_budget"] == 1 and m["attack_flows_not_alert"] == 1
    assert m["attack_flows_stored_below_controller"] == 0
    assert m["cases_in_budget_without_attack"] == 1
    assert m["episodes"] == 3 and m["detected"] == 1
    # Phát hiện cuối chu kỳ thứ hai: (t0 + 1800) - (t0 + 905) giây.
    assert m["delay_minutes_median"] == pytest.approx((1800 - 905) / 60)
    # Ngưỡng điều khiển cao hơn score attack alert: flow đó thành "dưới ngưỡng điều khiển", vẫn là alert lưu trữ.
    high = cb.run_policy(per_cycle, 1, "fixed", t0=0.9)
    mh = cb.segment_metrics(truth, ids, high, 1, ids, cycle_bin)
    assert mh["attack_flows_stored_below_controller"] == 1 and mh["attack_flows_stored_over_budget"] == 0


def test_episode_spans_consecutive_windows():
    frame = _frame([("198.51.100.1", "203.0.113.1", P1_T0 + 10, LO, 1),
                    ("198.51.100.1", "203.0.113.1", P1_T0 + 310, HI, 1),
                    ("198.51.100.1", "203.0.113.1", P1_T0 + 1500, HI, 1)])
    truth, _ = _truth(frame)
    ep = cb.episodes(truth, np.ones(3, dtype=bool))
    # Cửa sổ 0 và 1 liên tiếp (một đợt); cửa sổ 5 là đợt khác.
    assert ep.episode.nunique() == 2


def test_threshold_curve_cases_never_increase():
    frame = _synthetic()
    truth, cycles = _truth(frame, "pair")
    curve = cb.threshold_curve(truth, cycles.cycle.astype(int).tolist())
    cases = [r["cases"] for r in curve["rows"]]
    assert all(a >= b for a, b in zip(cases, cases[1:]))
    assert curve["steps_case_increase_any_cycle"] == 0


def _decision_view(report):
    keep = ("budget", "method", "start", "eta", "segment", "cases", "cases_in_budget", "cycles_over_budget",
            "threshold_mean", "threshold_max")
    out = {}
    for name, block in report["case_definitions"].items():
        out[name] = {"budgets": block["budgets"], "eta": {k: v["selected_eta"] for k, v in block["eta_selection"].items()},
                     "results": [{k: r[k] for k in keep} for r in block["results"]],
                     "curve": block["threshold_curve"]}
    out["thresholds"] = [{k: v for k, v in r.items() if k.startswith("t_") or k.startswith("cases_tR")}
                         for r in report["cycle_table"]]
    return out


def test_labels_do_not_change_cases_or_thresholds():
    frame = _synthetic()
    base = cb.analyse(frame)
    permuted = frame.copy()
    permuted["label"] = np.random.default_rng(3).permutation(frame.label.to_numpy())
    other = cb.analyse(permuted)
    assert _decision_view(base) == _decision_view(other)


def test_analyse_end_to_end_no_ip_and_safety():
    frame = _synthetic()
    report = cb.analyse(frame)
    text = json.dumps(report)
    for ip in set(frame.srcip) | set(frame.dstip):
        assert ip not in text
    assert report["denominators"]["rows_without_cycle"] == 0
    block = report["case_definitions"][cb.PRIMARY_CASE_DEF]
    for r in block["results"]:
        if r["threshold_mean"] is not None:
            assert cb.T_R - 1e-12 <= r["threshold_mean"] <= cb.T_H + 1e-12
        # Mẫu số flow attack khớp tổng các phần.
        assert r["attack_flows"] == (r["attack_flows_in_budget"] + r["attack_flows_stored_over_budget"]
                                     + r["attack_flows_stored_below_controller"] + r["attack_flows_not_alert"])
        if r["method"] == "no_budget_tR":
            assert r["recall_case_in_budget"] == r["recall_case_stored"]
    assert block["spike"]["cycles"]["spike"]
    assert any(k.endswith("|spike") for k in block["spike"]["effects"])
    md = cb.render_markdown({"denominators": report["denominators"], **report})
    assert "Kịch bản tăng vọt" in md
