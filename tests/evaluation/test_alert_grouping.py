"""Test nhỏ cho evaluation/alert_grouping.py với dữ liệu tổng hợp (IP giả trong dải tài liệu)."""
import json

import numpy as np
import pandas as pd
import pytest

from evaluation import alert_grouping as ag

T0 = 1421927400  # bội của 900 giây


def _hosts():
    return pd.DataFrame({
        "srcip": ["192.0.2.1", "192.0.2.1", "192.0.2.1", "198.51.100.7", "175.45.176.1", "175.45.176.1"],
        "dstip": ["203.0.113.5", "203.0.113.5", "203.0.113.6", "203.0.113.5", "203.0.113.5", "203.0.113.5"],
        "stime": [str(T0), str(T0 + 50), str(T0 + 400), str(T0 + 10), str(T0 + 20), str(T0 + 1000)],
    })


def test_group_codes_keys_and_windows():
    hosts = _hosts()
    assert len(set(ag.group_codes(hosts, "src", None))) == 3
    assert len(set(ag.group_codes(hosts, "dst", None))) == 2
    assert len(set(ag.group_codes(hosts, "pair", None))) == 4
    # Cửa sổ 1 phút: hai flow đầu (0 s, 50 s) chung; 400 s tách.
    codes = ag.group_codes(hosts, "src", 1)
    assert codes[0] == codes[1] and codes[2] != codes[0]
    # Cửa sổ 15 phút: 0 và 400 s chung khối; 1000 s sang khối sau.
    codes15 = ag.group_codes(hosts, "src", 15)
    assert codes15[0] == codes15[2] and codes15[4] != codes15[5]


def test_group_codes_reject_label_columns_and_ignore_labels():
    hosts = _hosts()
    with pytest.raises(ValueError, match="only host/time"):
        ag.group_codes(hosts.assign(label=1), "src", 5)
    codes = ag.group_codes(hosts, "pair", 5)
    labels_a = np.array([1, 0, 1, 0, 1, 1])
    labels_b = labels_a[::-1].copy()
    # Gán nhóm không phụ thuộc nhãn: cùng codes, chỉ độ thuần đổi.
    assert ag.group_codes(hosts, "pair", 5).tolist() == codes.tolist()
    assert ag.grouping_stats(codes, labels_a)["groups"] == ag.grouping_stats(codes, labels_b)["groups"]


def test_missing_stime_is_own_group():
    hosts = _hosts()
    hosts.loc[[0, 1], "stime"] = ""
    codes = ag.group_codes(hosts, "src", 5)
    assert codes[0] != codes[1]


def test_grouping_stats_purity_counts():
    codes = np.array([0, 0, 1, 1, 2, 3])
    labels = np.array([1, 1, 0, 0, 1, 0])
    labels[3] = 1  # nhóm 1 lẫn
    s = ag.grouping_stats(codes, labels)
    assert (s["alerts"], s["groups"], s["tp"], s["fp"]) == (6, 4, 4, 2)
    assert (s["groups_all_tp"], s["groups_all_fp"], s["groups_mixed"]) == (2, 1, 1)
    assert (s["alerts_in_all_tp"], s["alerts_in_all_fp"], s["alerts_in_mixed"]) == (3, 1, 2)
    assert (s["tp_in_mixed"], s["fp_in_mixed"]) == (1, 1)
    assert s["alerts_in_all_tp"] + s["alerts_in_all_fp"] + s["alerts_in_mixed"] == s["alerts"]
    assert s["singleton_groups"] == 2 and s["alerts_per_group_max"] == 2


def test_fp_host_curve_and_tp_lost():
    keys = pd.Series(["a", "a", "a", "b", "b", "c", "d"])
    labels = np.array([0, 0, 1, 0, 0, 0, 1])
    curve = ag.fp_host_curve(keys, labels, attacks_total=3, curve_k=(1, 2, "all"))
    first, second, every = curve["curve"]
    # a và b hòa 2 FP; a có TP nên b xếp trước.
    assert curve["ranking"].key.tolist()[:2] == ["b", "a"]
    assert (first["fp_removed"], first["tp_lost"]) == (2, 0)
    assert (second["fp_removed"], second["tp_lost"]) == (4, 1)
    assert (every["fp_removed"], every["fp_removed_share"]) == (5, 1.0)
    assert every["recall_after"] == pytest.approx(1 / 3)
    assert curve["keys_with_fp_and_tp"] == 1
    assert curve["k_to_cover_fp_share"]["0.5"] == 2


def test_holdout_selects_on_one_part_and_measures_on_other():
    rows = ag.holdout_effect(pd.Series(["a", "a", "b"]), np.array([0, 0, 0]),
                             pd.Series(["a", "c", "c"]), np.array([0, 0, 1]), eval_attacks=1, curve_k=(1,))
    assert (rows[0]["fp_removed"], rows[0]["fp_total"], rows[0]["tp_lost"]) == (1, 2, 0)


def test_anonymize_hides_ip_and_marks_attack_prefix():
    mapping = ag.anonymize_hosts(["192.0.2.9", "192.0.2.1", "175.45.176.3", "203.0.113.5"])
    assert mapping["175.45.176.3"] == "S-atk.h1"
    assert mapping["192.0.2.1"].endswith(".h1") and mapping["192.0.2.9"].endswith(".h2")
    assert all("." not in v.split(".h")[0] for v in mapping.values())


def test_analyse_output_has_no_ip_and_full_denominators():
    hosts = _hosts()
    frame = hosts.assign(score=[0.9, 0.9, 0.8, 0.95, 0.99, 0.1], label=[0, 0, 1, 0, 1, 1],
                         half=["V_A", "V_B", "V_A", "V_B", "V_A", "V_B"], period=["P1"] * 6)
    report = ag.analyse(frame, threshold=0.5)
    d = report["denominators"]
    assert (d["alerts"], d["tp"], d["fp"], d["attacks"]) == (5, 2, 3, 3)
    assert len(report["groupings"]) == len(ag.KEYS) * len(ag.WINDOWS)
    text = json.dumps(report) + ag.render_markdown(report)
    for ip in set(hosts.srcip) | set(hosts.dstip):
        assert ip not in text
    post = {(r["src_side"], r["label"], r["period"]): (r["flows"], r["alerts"])
            for r in report["post_hoc_srcip_prefix_breakdown"]["rows"]}
    assert post[("S-atk", 1, "all")] == (2, 1)  # flow attack S-atk thứ hai có score 0.1
    assert post[("S-atk", 1, "all")][0] + post[("other", 1, "all")][0] == 3
    assert report["attack_side"]["fp_from_attack_prefix"] == 0
