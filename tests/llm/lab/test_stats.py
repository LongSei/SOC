"""Thống kê mẫu nhỏ (llm/lab/stats.py) theo llm/lab/generation-eval.v2.json; ví dụ tính tay, không network."""
import json
import math
import random
from pathlib import Path

import pytest

from llm.lab import stats

DECL = json.loads((Path(stats.__file__).with_name("generation-eval.v2.json")).read_text(encoding="utf-8"))


def test_constants_match_declaration():
    boot = DECL["paired_comparison"]["bootstrap"]
    assert stats.RESAMPLES == boot["resamples"] == 10000
    assert stats.SEED == boot["seed"] == 20261210
    assert stats.Z95 == pytest.approx(1.959964, abs=1e-6)


@pytest.mark.parametrize("k,n,lo,hi", [
    (8, 10, 0.4902, 0.9433),   # tính tay: p=0,8; tâm 0,71674; nửa độ rộng 0,22657
    (0, 10, 0.0, 0.2775),
    (10, 10, 0.7225, 1.0),
    (5, 10, 0.2366, 0.7634),
    (28, 30, 0.7868, 0.9815),
])
def test_wilson_known_values(k, n, lo, hi):
    got = stats.wilson(k, n)
    assert got[0] == pytest.approx(lo, abs=1e-4) and got[1] == pytest.approx(hi, abs=1e-4)


def test_wilson_formula_and_edges():
    k, n, z = 13, 29, stats.Z95
    p = k / n
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z / (1 + z * z / n) * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    assert stats.wilson(k, n) == pytest.approx((center - half, center + half))
    assert stats.wilson(0, 0) is None
    with pytest.raises(ValueError):
        stats.wilson(11, 10)


def test_percentile_linear_interpolation():
    xs = [1.0, 2.0, 3.0, 4.0]
    assert stats.percentile(xs, 0.5) == 2.5
    assert stats.percentile(xs, 0.025) == pytest.approx(1.075)
    assert stats.percentile(xs, 0.975) == pytest.approx(3.925)
    assert stats.percentile([7.0], 0.3) == 7.0


def test_sd_sample():
    assert stats.sd([2, 4, 4, 4, 5, 5, 7, 9]) == pytest.approx(2.13809, abs=1e-5)
    assert stats.sd([1.0]) is None


def test_paired_bootstrap_reproducible_with_seed():
    rnd = random.Random(1)
    base = [rnd.random() for _ in range(30)]
    cand = [b + rnd.gauss(0.02, 0.1) for b in base]
    a = stats.paired_bootstrap(base, cand, resamples=2000, seed=7)
    b = stats.paired_bootstrap(base, cand, resamples=2000, seed=7)
    c = stats.paired_bootstrap(base, cand, resamples=2000, seed=8)
    assert a == b
    assert a["ci95"] != c["ci95"]
    assert a["ci95"][0] < a["diff"] < a["ci95"][1]
    assert a["n_pairs"] == 30 and a["diff"] == pytest.approx(sum(cand) / 30 - sum(base) / 30)


def test_paired_bootstrap_matches_manual_resampling():
    base, cand = [0.0, 1.0, 0.5], [1.0, 1.0, 0.0]
    diffs = [1.0, 0.0, -0.5]
    rng = random.Random(3)
    manual = []
    for _ in range(50):
        idx = [rng.randrange(3) for _ in range(3)]
        manual.append(sum(diffs[i] for i in idx) / 3)
    manual.sort()
    res = stats.paired_bootstrap(base, cand, resamples=50, seed=3)
    assert res["ci95"] == [stats.percentile(manual, 0.025), stats.percentile(manual, 0.975)]
    assert res["diff"] == pytest.approx(1 / 6)


def test_paired_bootstrap_constant_difference_and_errors():
    res = stats.paired_bootstrap([0, 0, 0, 0], [1, 1, 1, 1], resamples=100)
    assert res["diff"] == 1 and res["ci95"] == [1, 1] and res["sd_diff"] == 0
    assert stats.paired_bootstrap([], []) is None
    with pytest.raises(ValueError):
        stats.paired_bootstrap([1], [1, 2])


def test_paired_ratio_bootstrap_point_and_reproducible():
    # gốc: 9/10 và 1/2 -> 10/12; ứng viên 10/10 và 0/2 -> 10/12; hiệu gộp 0
    res = stats.paired_ratio_bootstrap([9, 1], [10, 2], [10, 0], [10, 2], resamples=500, seed=1)
    assert res["diff"] == pytest.approx(0.0)
    assert res == stats.paired_ratio_bootstrap([9, 1], [10, 2], [10, 0], [10, 2], resamples=500, seed=1)
    assert stats.paired_ratio_bootstrap([], [], [], []) is None


def test_bootstrap_mean():
    res = stats.bootstrap_mean([1.0, 1.0, 1.0])
    assert res == {"n": 3, "mean": 1.0, "ci95": [1.0, 1.0]}
    assert stats.bootstrap_mean([]) is None


@pytest.mark.parametrize("diff,ci,higher,label", [
    (3.0, (1.0, 5.0), True, "tốt hơn"),
    (1.0, (0.2, 1.8), True, "tốt hơn (nhỏ)"),
    (-3.0, (-5.0, -1.0), True, "kém hơn"),
    (-3.0, (-5.0, -1.0), False, "tốt hơn"),       # chỉ số thấp hơn tốt hơn
    (0.5, (-1.0, 1.5), True, "tương đương thực dụng"),
    (-3.3, (-7.0, 0.5), True, "chưa phân biệt được"),
])
def test_classify(diff, ci, higher, label):
    assert stats.classify(diff, ci, higher_is_better=higher, practical=2.0) == label


@pytest.mark.parametrize("ci,margin,higher,result", [
    ((-4.0, 1.0), -5.0, True, "đạt"),
    ((-9.0, -6.0), -5.0, True, "không đạt"),
    ((-9.0, 1.0), -5.0, True, "chưa kết luận"),
    ((-1.0, 4.0), 5.0, False, "đạt"),
    ((6.0, 9.0), 5.0, False, "không đạt"),
    ((1.0, 7.0), 5.0, False, "chưa kết luận"),
])
def test_non_inferiority(ci, margin, higher, result):
    assert stats.non_inferiority(ci, margin, higher_is_better=higher) == result


def test_sample_size_paired_hand_example():
    # (1,959964 + 0,841621)^2 = 7,8489; sd 10: delta 5 -> 31,4 -> 32; delta 2 -> 196,2 -> 197
    assert stats.sample_size_paired(10.0, 5.0) == 32
    assert stats.sample_size_paired(10.0, 2.0) == 197
    assert stats.sample_size_paired(None, 2.0) is None


def test_tokens_and_duplicates():
    assert stats.tokens("Đích không trả lời (dbytes=0)") == stats.tokens("dich khong tra loi dbytes 0")
    assert stats.jaccard(frozenset("ab"), frozenset("bc")) == pytest.approx(1 / 3)
    texts = ["sload cao hon p90 cua train", "Sload cao hơn p90 của train.", "dttl la 252", "", "dttl la 252 ngoai dai"]
    # claim 2 trùng claim 1 (Jaccard 1); claim cuối Jaccard 3/5 = 0,6 với "dttl la 252"; claim rỗng bị bỏ
    assert stats.duplicates(texts, 0.8) == (1, 4)
    assert stats.duplicates(texts, 0.6) == (2, 4)
    assert stats.duplicates(["a b"], 0.8) == (0, 1)
