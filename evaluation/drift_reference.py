"""Điểm drift: sliced Wasserstein tới họ trộn của các cửa sổ tham chiếu (pilot khám phá, chỉ shadow).

Protocol: data/protocols/drift-reference-distance.v1.json. Module chỉ đọc feature đầu vào (43 cột Event),
không đọc nhãn, không đổi t_R, alert hay cổng promotion.

Thành phần:

- ``Representation``: biểu diễn số của 43 feature, fit trên một phần train riêng (không phải dữ liệu đánh giá):
  log1p có dấu cho cột số không âm lệch nặng (skewness > 2), tính trên x / c với c = median của giá trị
  dương trong phần fit (bỏ phụ thuộc đơn vị, ví dụ cột thời gian tính bằng giây), sau đó median/IQR (IQR = 0 thì dùng độ lệch chuẩn,
  độ lệch chuẩn = 0 thì chia 1), cột chỉ báo thiếu cho cột số có NaN, one-hot danh mục (giá trị xuất hiện
  >= 50 lần, còn lại vào ``__other__``). Không clip.
- ``directions``: L hướng chiếu cố định theo seed (Gaussian chuẩn hóa).
- ``ReferenceFamily``: K mẫu tham chiếu (mỗi khối thời gian của train một mẫu). Trọng số trộn w trên simplex
  (dùng chung mọi hướng) ước lượng bằng cực tiểu khoảng cách Cramér-von Mises cắt lát giữa CDF của cửa sổ và
  CDF trộn sum_k w_k F_k (bậc hai lồi theo w, giải SLSQP). Khoảng cách đo là sliced W2 giữa cửa sổ và phân phối
  trộn, quantile của phân phối trộn tính số trên từng hướng. Ước lượng trọng số và đo tách nửa (cross-fitting
  hai nửa của cửa sổ).
- Baseline: SW tới train gộp (trộn đều), SW tới cửa sổ tham chiếu gần nhất (đỉnh simplex), PSI (dùng lại
  ``evaluation.drift.Reference``), MMD RBF với băng thông median heuristic.

Tài liệu công khai: sliced Wasserstein (Rabin và cộng sự, 2011; Bonneel và cộng sự, 2015); MMD
(Gretton và cộng sự, 2012).
"""
from __future__ import annotations

import hashlib
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from evaluation import drift

CATEGORICAL = ("proto", "state", "service")
SKEW_LOG = 2.0
MIN_CATEGORY_COUNT = 50
GRID_POINTS = 256
OTHER = "__other__"
NAN_CAT = "__nan__"


def signed_log1p(x: np.ndarray) -> np.ndarray:
    return np.sign(x) * np.log1p(np.abs(x))


class Representation:
    """Biểu diễn số cho SW/MMD. Tham số chỉ đổi trong ``fit``; ``transform`` không học gì."""

    def __init__(self, features: Sequence[str], categorical: Sequence[str] = CATEGORICAL,
                 skew_log: float = SKEW_LOG, min_category_count: int = MIN_CATEGORY_COUNT):
        self.features = list(features)
        self.categorical = [c for c in self.features if c in set(categorical)]
        self.numeric = [c for c in self.features if c not in set(categorical)]
        self.skew_log = skew_log
        self.min_category_count = min_category_count
        self.params: Dict[str, Dict] = {}
        self.vocab: Dict[str, List[str]] = {}
        self.columns: List[str] = []
        self.fit_rows = 0
        self.fit_fingerprint: Optional[str] = None

    def fit(self, frame: pd.DataFrame, row_keys: Optional[Iterable[str]] = None) -> "Representation":
        self.params, self.vocab, self.columns = {}, {}, []
        for col in self.numeric:
            v = pd.to_numeric(frame[col], errors="coerce").to_numpy(dtype=float)
            ok = v[np.isfinite(v)]
            if not len(ok):
                raise ValueError(f"Cột {col} không có giá trị hữu hạn để fit")
            skew = float(pd.Series(ok).skew()) if len(ok) > 2 else 0.0
            log = bool(ok.min() >= 0 and np.isfinite(skew) and skew > self.skew_log)
            fill = float(np.median(ok))
            pos = ok[ok > 0]
            unit = float(np.median(pos)) if log and len(pos) else 1.0
            t = signed_log1p(ok / unit) if log else ok
            center = float(np.median(t))
            q75, q25 = np.percentile(t, [75, 25])
            iqr = float(q75 - q25)
            if iqr > 0:
                scale, rule = iqr, "iqr"
            elif float(np.std(t)) > 0:
                scale, rule = float(np.std(t)), "std_iqr0"
            else:
                scale, rule = 1.0, "const"
            indicator = bool(np.isnan(v).any())
            self.params[col] = {"log1p": log, "log_unit": unit, "fill": fill, "center": center, "scale": scale,
                                "scale_rule": rule, "missing_indicator": indicator, "skew": skew}
            self.columns.append(col)
            if indicator:
                self.columns.append(col + "__missing")
        for col in self.categorical:
            s = _cat_values(frame[col])
            counts = s.value_counts()
            vocab = sorted(str(k) for k, n in counts.items() if n >= self.min_category_count)
            self.vocab[col] = vocab
            self.columns += [f"{col}={v}" for v in vocab] + [f"{col}={OTHER}"]
        self.fit_rows = int(len(frame))
        if row_keys is not None:
            self.fit_fingerprint = fingerprint(row_keys)
        return self

    def transform(self, frame: pd.DataFrame) -> np.ndarray:
        if not self.params:
            raise RuntimeError("Representation chưa fit")
        blocks: List[np.ndarray] = []
        for col in self.numeric:
            p = self.params[col]
            v = pd.to_numeric(frame[col], errors="coerce").to_numpy(dtype=float)
            miss = ~np.isfinite(v)
            v = np.where(miss, p["fill"], v)
            t = signed_log1p(v / p["log_unit"]) if p["log1p"] else v
            blocks.append(((t - p["center"]) / p["scale"])[:, None])
            if p["missing_indicator"]:
                blocks.append(miss.astype(float)[:, None])
        for col in self.categorical:
            s = _cat_values(frame[col]).to_numpy()
            vocab = self.vocab[col]
            onehot = np.zeros((len(s), len(vocab) + 1))
            index = {v: i for i, v in enumerate(vocab)}
            pos = np.fromiter((index.get(x, len(vocab)) for x in s), dtype=int, count=len(s))
            onehot[np.arange(len(s)), pos] = 1.0
            blocks.append(onehot)
        out = np.hstack(blocks)
        if not np.isfinite(out).all():
            raise ValueError("Biểu diễn còn giá trị không hữu hạn")
        return out

    def summary(self) -> Dict:
        return {"dimension": len(self.columns), "fit_rows": self.fit_rows, "fit_fingerprint": self.fit_fingerprint,
                "log1p_columns": [c for c in self.numeric if self.params[c]["log1p"]],
                "iqr_zero_std_columns": [c for c in self.numeric if self.params[c]["scale_rule"] == "std_iqr0"],
                "constant_columns": [c for c in self.numeric if self.params[c]["scale_rule"] == "const"],
                "missing_indicator_columns": [c for c in self.numeric if self.params[c]["missing_indicator"]],
                "vocab": self.vocab}


def _cat_values(s: pd.Series) -> pd.Series:
    return s.astype("object").where(s.notna(), NAN_CAT).astype(str)


def fingerprint(keys: Iterable[str]) -> str:
    h = hashlib.sha256()
    for k in sorted(str(x) for x in keys):
        h.update(k.encode("utf-8") + b"\n")
    return h.hexdigest()


def assert_disjoint(fit_keys: Iterable[str], eval_keys: Iterable[str]) -> None:
    """Dừng nếu dữ liệu fit biểu diễn/tham chiếu giao dữ liệu đánh giá."""
    common = set(map(str, fit_keys)) & set(map(str, eval_keys))
    if common:
        raise ValueError(f"Dữ liệu fit giao dữ liệu đánh giá ({len(common)} dòng)")


def directions(dim: int, count: int, seed: int) -> np.ndarray:
    """Ma trận (dim, count) các vector đơn vị, cố định theo seed."""
    g = np.random.default_rng(seed).standard_normal((dim, count))
    return g / np.linalg.norm(g, axis=0, keepdims=True)


def _quantile_levels(m: int) -> np.ndarray:
    return (np.arange(m) + 0.5) / m


def _rowwise_searchsorted(sorted_rows: np.ndarray, values: np.ndarray, side: str = "left") -> np.ndarray:
    """searchsorted từng hàng: sorted_rows (L, N) tăng dần theo hàng, values (L, M) hoặc (M,)."""
    values = np.broadcast_to(values, (sorted_rows.shape[0], values.shape[-1]))
    return np.stack([np.searchsorted(r, v, side=side) for r, v in zip(sorted_rows, values)])


def weighted_quantiles(sorted_vals: np.ndarray, sorted_w: np.ndarray, levels: np.ndarray) -> np.ndarray:
    """Quantile của phân phối rời rạc có trọng số trên từng hàng: Q(u) = min{v_i: sum_{j<=i} w_j >= u}."""
    cum = np.cumsum(sorted_w, axis=1)
    cum /= cum[:, -1:]
    idx = _rowwise_searchsorted(cum, levels, side="left")
    idx = np.clip(idx, 0, sorted_vals.shape[1] - 1)
    return np.take_along_axis(sorted_vals, idx, axis=1)


def sliced_w2(X: np.ndarray, Y: np.ndarray, theta: np.ndarray, grid: Optional[int] = None) -> float:
    """Sliced W2 giữa hai mẫu đều trọng số: sqrt(trung bình theo hướng của W2^2 một chiều)."""
    px, py = np.sort(X @ theta, axis=0).T, np.sort(Y @ theta, axis=0).T
    m = grid or max(len(X), len(Y))
    u = _quantile_levels(m)
    qx = weighted_quantiles(px, np.ones_like(px), u)
    qy = weighted_quantiles(py, np.ones_like(py), u)
    return float(np.sqrt(np.mean((qx - qy) ** 2)))


class ReferenceFamily:
    """K mẫu tham chiếu chiếu trên L hướng cố định; khoảng cách SW2 tới phân phối trộn trên simplex."""

    def __init__(self, references: Sequence[np.ndarray], theta: np.ndarray, grid_points: int = GRID_POINTS):
        if len(references) < 2:
            raise ValueError("Cần ít nhất 2 mẫu tham chiếu")
        self.theta = theta
        self.k = len(references)
        self.sizes = np.array([len(r) for r in references], dtype=float)
        proj = [r @ theta for r in references]                          # mỗi phần (n_k, L)
        pooled = np.vstack(proj).T                                       # (L, N)
        labels = np.concatenate([np.full(len(r), i) for i, r in enumerate(references)])
        order = np.argsort(pooled, axis=1, kind="stable")
        self.sorted_vals = np.take_along_axis(pooled, order, axis=1)
        self.sorted_labels = labels[order]                               # (L, N)
        u = _quantile_levels(grid_points)
        self.grid = np.quantile(self.sorted_vals, u, axis=1, method="inverted_cdf").T    # (L, G)
        self.comp_sorted = [np.sort(p, axis=0).T for p in proj]          # (L, n_k)
        self.F = np.stack([self._ecdf(c) for c in self.comp_sorted], axis=2)  # (L, G, K)
        self.A = np.einsum("lgk,lgj->kj", self.F, self.F) / (self.F.shape[0] * self.F.shape[1])

    def _ecdf(self, sorted_rows: np.ndarray) -> np.ndarray:
        return _rowwise_searchsorted(sorted_rows, self.grid, side="right") / sorted_rows.shape[1]

    def nbytes(self) -> int:
        return int(self.sorted_vals.nbytes + self.sorted_labels.nbytes + self.grid.nbytes + self.F.nbytes
                   + sum(c.nbytes for c in self.comp_sorted) + self.theta.nbytes)

    def cvm_objective(self, w: np.ndarray, b: np.ndarray) -> float:
        return float(w @ self.A @ w - 2 * b @ w)

    def fit_weights(self, X: np.ndarray) -> np.ndarray:
        """Trọng số trên simplex cực tiểu trung bình theo hướng và điểm lưới của (F_X - sum_k w_k F_k)^2."""
        from scipy.optimize import minimize

        px = np.sort(X @ self.theta, axis=0).T
        fx = self._ecdf(px)                                              # (L, G)
        b = np.einsum("lg,lgk->k", fx, self.F) / (fx.shape[0] * fx.shape[1])
        k = self.k
        res = minimize(lambda w: self.cvm_objective(w, b), np.full(k, 1.0 / k),
                       jac=lambda w: 2 * (self.A @ w) - 2 * b, method="SLSQP", bounds=[(0.0, 1.0)] * k,
                       constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1.0, "jac": lambda w: np.ones(k)}],
                       options={"ftol": 1e-12, "maxiter": 200})
        w = np.clip(res.x, 0.0, None)
        return w / w.sum()

    def sw_to_mixture(self, X: np.ndarray, w: np.ndarray) -> float:
        """SW2 giữa mẫu X (đều trọng số) và phân phối trộn sum_k w_k R_k (quantile tính số từng hướng)."""
        w = np.asarray(w, dtype=float)
        if w.shape != (self.k,) or (w < -1e-12).any() or abs(w.sum() - 1) > 1e-9:
            raise ValueError("Trọng số phải nằm trên simplex")
        px = np.sort(X @ self.theta, axis=0).T
        u = _quantile_levels(px.shape[1])
        atom_w = (w / self.sizes)[self.sorted_labels]
        q = weighted_quantiles(self.sorted_vals, atom_w, u)
        return float(np.sqrt(np.mean((px - q) ** 2)))

    def score_crossfit(self, X: np.ndarray, rng: np.random.Generator) -> Tuple[float, np.ndarray]:
        """Chia đôi ngẫu nhiên: ước lượng w trên một nửa, đo SW2 trên nửa kia, hai chiều, lấy trung bình."""
        perm = rng.permutation(len(X))
        h1, h2 = X[perm[: len(X) // 2]], X[perm[len(X) // 2:]]
        w1, w2 = self.fit_weights(h1), self.fit_weights(h2)
        score = 0.5 * (self.sw_to_mixture(h2, w1) + self.sw_to_mixture(h1, w2))
        return score, 0.5 * (w1 + w2)

    def pooled_sw(self, X: np.ndarray) -> float:
        return self.sw_to_mixture(X, self.sizes / self.sizes.sum())

    def nearest_sw(self, X: np.ndarray) -> Tuple[float, int]:
        d = [self.sw_to_mixture(X, np.eye(self.k)[i]) for i in range(self.k)]
        i = int(np.argmin(d))
        return float(d[i]), i


class MMD:
    """MMD^2 không chệch, kernel RBF, băng thông = median khoảng cách cặp trên mẫu tham chiếu (cố định)."""

    def __init__(self, reference: np.ndarray):
        self.Y = np.asarray(reference, dtype=float)
        d2 = _sq_dists(self.Y, self.Y)
        iu = np.triu_indices(len(self.Y), 1)
        self.sigma = float(np.median(np.sqrt(d2[iu])))
        if not self.sigma > 0:
            raise ValueError("Băng thông MMD bằng 0")
        kyy = np.exp(-d2 / (2 * self.sigma ** 2))
        m = len(self.Y)
        self.kyy = float((kyy.sum() - np.trace(kyy)) / (m * (m - 1)))
        self.y_sq = np.einsum("ij,ij->i", self.Y, self.Y)

    def nbytes(self) -> int:
        return int(self.Y.nbytes + self.y_sq.nbytes)

    def score(self, X: np.ndarray) -> float:
        n, m = len(X), len(self.Y)
        kxx = np.exp(-_sq_dists(X, X) / (2 * self.sigma ** 2))
        x_sq = np.einsum("ij,ij->i", X, X)
        dxy = np.maximum(x_sq[:, None] + self.y_sq[None, :] - 2 * X @ self.Y.T, 0.0)
        kxy = np.exp(-dxy / (2 * self.sigma ** 2))
        return float((kxx.sum() - np.trace(kxx)) / (n * (n - 1)) + self.kyy - 2 * kxy.mean())


def _sq_dists(A: np.ndarray, B: np.ndarray) -> np.ndarray:
    a, b = np.einsum("ij,ij->i", A, A), np.einsum("ij,ij->i", B, B)
    return np.maximum(a[:, None] + b[None, :] - 2 * A @ B.T, 0.0)


class PSI:
    """PSI theo từng feature (bins của evaluation.drift.Reference fit trên phần fit của train)."""

    def __init__(self, fit_frame: pd.DataFrame, alarm_feature_psi: float = 0.2):
        self.ref = drift.Reference(fit_frame)
        self.cut = alarm_feature_psi

    def scores(self, frame: pd.DataFrame) -> Dict[str, float]:
        psi = self.ref.psi(frame)
        values = np.array(list(psi.values()))
        return {"psi_max": float(values.max()), "psi_count": float((values >= self.cut).sum())}


def threshold_q99(calibration_scores: Sequence[float], q: float = 0.99) -> float:
    """Ngưỡng = phân vị q (numpy method='higher') trên cửa sổ V_A; báo động khi điểm > ngưỡng."""
    v = np.asarray(calibration_scores, dtype=float)
    if not len(v) or not np.isfinite(v).all():
        raise ValueError("Điểm hiệu chỉnh rỗng hoặc không hữu hạn")
    return float(np.quantile(v, q, method="higher"))


def alarms(scores: Sequence[float], threshold: float) -> np.ndarray:
    return np.asarray(scores, dtype=float) > threshold


def paired_bootstrap_diff(a: np.ndarray, b: np.ndarray, rng: np.random.Generator, resamples: int = 2000,
                          alpha: float = 0.05) -> List[float]:
    """CI percentile của mean(a) - mean(b), lấy lại cửa sổ (khối thời gian rời) có hoàn lại, ghép cặp."""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    idx = rng.integers(0, len(a), size=(resamples, len(a)))
    d = a[idx].mean(axis=1) - b[idx].mean(axis=1)
    return [float(np.quantile(d, alpha / 2)), float(np.quantile(d, 1 - alpha / 2))]
