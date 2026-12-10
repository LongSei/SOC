"""Thống kê cho mẫu nhỏ trong RAG lab, theo ``llm/lab/generation-eval.v2.json``.

Thuần Python (không numpy) để kết quả bootstrap tái lập được với cùng seed trên mọi máy:

- ``wilson``: khoảng Wilson cho tỷ lệ 0/1 mức event.
- ``bootstrap_mean`` / ``paired_bootstrap`` / ``paired_ratio_bootstrap``: bootstrap theo cụm event (lấy mẫu lại
  event có hoàn lại), CI percentile nội suy tuyến tính.
- ``classify`` / ``non_inferiority``: luật quyết định khai báo trước.
- ``sample_size_paired``: số cặp event cần để phát hiện hiệu số ``delta`` với alpha 0,05 hai phía, power 80%.
"""
from __future__ import annotations

import math
import random
import re
import unicodedata
from statistics import NormalDist
from typing import Callable, Sequence

Z95 = 1.959963984540054
RESAMPLES = 10_000
SEED = 20261210


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """Khoảng Wilson cho k thành công trên n lần thử; None nếu n = 0."""
    if n <= 0:
        return None
    if not 0 <= k <= n:
        raise ValueError("k phải nằm trong [0, n]")
    p = k / n
    z2 = z * z
    denom = 1 + z2 / n
    center = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Percentile q (0..1) của dãy đã sắp, nội suy tuyến tính giữa hai thống kê thứ tự kề nhau."""
    if not sorted_values:
        raise ValueError("dãy rỗng")
    pos = (len(sorted_values) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def sd(values: Sequence[float]) -> float | None:
    """Độ lệch chuẩn mẫu (chia n - 1); None nếu ít hơn 2 giá trị."""
    if len(values) < 2:
        return None
    m = mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))


def _resample(n: int, statistic: Callable[[list[int]], float], resamples: int, seed: int) -> list[float]:
    rng = random.Random(seed)
    out = []
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        value = statistic(idx)
        if value is not None:
            out.append(value)
    out.sort()
    return out


def _ci(stats: list[float]) -> tuple[float, float]:
    return percentile(stats, 0.025), percentile(stats, 0.975)


def bootstrap_mean(values: Sequence[float], *, resamples: int = RESAMPLES, seed: int = SEED) -> dict | None:
    """Trung bình kèm CI 95% bootstrap (lấy mẫu lại phần tử có hoàn lại)."""
    values = list(values)
    if not values:
        return None
    stats = _resample(len(values), lambda idx: sum(values[i] for i in idx) / len(idx), resamples, seed)
    lo, hi = _ci(stats)
    return {"n": len(values), "mean": mean(values), "ci95": [lo, hi]}


def paired_bootstrap(base: Sequence[float], cand: Sequence[float], *, resamples: int = RESAMPLES,
                     seed: int = SEED) -> dict | None:
    """Hiệu số trung bình d_i = cand_i - base_i theo cặp, CI 95% bootstrap theo cặp."""
    if len(base) != len(cand):
        raise ValueError("Hai dãy phải cùng độ dài (cùng cặp event)")
    diffs = [c - b for b, c in zip(base, cand)]
    if not diffs:
        return None
    stats = _resample(len(diffs), lambda idx: sum(diffs[i] for i in idx) / len(idx), resamples, seed)
    lo, hi = _ci(stats)
    return {"n_pairs": len(diffs), "diff": mean(diffs), "ci95": [lo, hi], "sd_diff": sd(diffs)}


def paired_ratio_bootstrap(base_num: Sequence[float], base_den: Sequence[float], cand_num: Sequence[float],
                           cand_den: Sequence[float], *, resamples: int = RESAMPLES, seed: int = SEED) -> dict | None:
    """Hiệu hai tỷ lệ gộp sum(num)/sum(den) (cand - base), CI bằng bootstrap theo cụm (cùng event cho cả hai)."""
    n = len(base_num)
    if not (len(base_den) == len(cand_num) == len(cand_den) == n):
        raise ValueError("Các dãy phải cùng độ dài")
    if n == 0 or not sum(base_den) or not sum(cand_den):
        return None

    def stat(idx):
        bd = sum(base_den[i] for i in idx)
        cd = sum(cand_den[i] for i in idx)
        if not bd or not cd:
            return None
        return sum(cand_num[i] for i in idx) / cd - sum(base_num[i] for i in idx) / bd

    stats = _resample(n, stat, resamples, seed)
    lo, hi = _ci(stats)
    point = sum(cand_num) / sum(cand_den) - sum(base_num) / sum(base_den)
    return {"n_pairs": n, "base": sum(base_num) / sum(base_den), "cand": sum(cand_num) / sum(cand_den),
            "diff": point, "ci95": [lo, hi]}


def classify(diff: float, ci95: Sequence[float], *, higher_is_better: bool, practical: float) -> str:
    """Nhãn theo luật quyết định của generation-eval.v2 (diff và ci95 cùng đơn vị với ``practical``)."""
    lo, hi = ci95
    if lo > 0 or hi < 0:
        better = (diff > 0) == higher_is_better
        word = "tốt hơn" if better else "kém hơn"
        return word if abs(diff) >= practical else f"{word} (nhỏ)"
    if -practical <= lo and hi <= practical:
        return "tương đương thực dụng"
    return "chưa phân biệt được"


def non_inferiority(ci95: Sequence[float], margin: float, *, higher_is_better: bool) -> str:
    """'đạt' / 'không đạt' / 'chưa kết luận' so với biên ``margin`` (âm nếu cao hơn tốt hơn)."""
    lo, hi = ci95
    if higher_is_better:
        return "đạt" if lo > margin else ("không đạt" if hi < margin else "chưa kết luận")
    return "đạt" if hi < margin else ("không đạt" if lo > margin else "chưa kết luận")


def sample_size_paired(sd_diff: float | None, delta: float, *, alpha: float = 0.05, power: float = 0.80) -> int | None:
    """Số cặp cần: ceil(((z_{1-alpha/2} + z_power) * sd / delta)^2)."""
    if sd_diff is None or delta <= 0:
        return None
    z = NormalDist().inv_cdf(1 - alpha / 2) + NormalDist().inv_cdf(power)
    return math.ceil((z * sd_diff / delta) ** 2)


_TOKEN = re.compile(r"[a-z0-9_]+")


def tokens(text: str) -> frozenset[str]:
    """Tập token: NFKD, bỏ dấu, đ -> d, chữ thường, chuỗi [a-z0-9_]+."""
    text = text.replace("đ", "d").replace("Đ", "D")
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    return frozenset(_TOKEN.findall(plain.lower()))


def jaccard(a: frozenset, b: frozenset) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def duplicates(texts: Sequence[str], threshold: float = 0.8) -> tuple[int, int]:
    """(số claim trùng, số claim có token). Claim j trùng nếu có claim i < j với Jaccard >= threshold."""
    sets = [t for t in (tokens(x) for x in texts) if t]
    dup = 0
    for j, tj in enumerate(sets):
        if any(jaccard(sets[i], tj) >= threshold for i in range(j)):
            dup += 1
    return dup, len(sets)
