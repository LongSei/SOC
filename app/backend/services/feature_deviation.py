"""Độ lệch feature của một flow so với phân vị train (Component C, đề xuất v1.0.0).

Dùng cho biểu đồ "feature lệch so với phân vị train" trong chi tiết alert. Chỉ mô tả flow đứng
ở đâu so với phân bố train; KHÔNG phải đóng góp của model (không phải SHAP), không phải ngưỡng
tấn công, không dùng nhãn hay attack_cat. Phân vị đọc từ file tĩnh
``app/backend/resources/train-feature-quantiles.v1.json`` (chỉ có p10/p50/p90 và mốc phân vị nội).

Cách tính lệch, không phụ thuộc thang đo của từng feature:

- Thang tham chiếu riêng mỗi feature ``s = (mốc phân vị dương nhỏ nhất của train) / 10``; nếu train
  không có mốc dương (feature đếm/cờ gần như luôn 0) thì ``s = 1``.
- Biến đổi ``T(x) = asinh(x / s)``: gần tuyến tính khi x nhỏ hơn s (giữ được giá trị 0), gần
  ``log`` khi x lớn hơn nhiều so với s. Nhân mọi giá trị và phân vị với cùng một hằng số thì s
  cũng nhân theo, nên kết quả không đổi (không phụ thuộc đơn vị byte/giây/gói).
- Dải tham chiếu là [p10, p90] của train; độ rộng ``w = max(T(p90) - T(p10), ln 2)``. Sàn ln 2
  (khoảng gấp đôi trên vùng log) tránh chia cho 0 khi p10 = p90 (dải suy biến).
- ``u = (T(x) - T(p10)) / w``: vị trí của flow tính theo số "độ rộng dải"; dải train là [0, 1]
  (hoặc một điểm khi suy biến). Độ lệch ``deviation = max(0, -u, u - u_p90)``: bằng 0 nếu nằm
  trong dải, tăng theo khoảng cách ra ngoài đuôi. Code không cắt độ lệch ở phía nào. Phía dưới p10,
  với feature không âm (x >= 0 nên T(x) >= 0) độ lệch tự có trần ``T(p10) / w``, đạt khi x = 0; khi
  p10 = 0 thì không giá trị không âm nào nằm dưới p10. Bảng không có phân vị thấp hơn p10, nên "dưới
  p10" chỉ nói flow thấp hơn mốc p10 của train (thuộc khoảng 10% thấp nhất), không nói thấp đến phân
  vị nào. Cờ ``clipped`` chỉ là cắt khi vẽ trên trục chung (``AXIS_CAP``), không đổi ``deviation``.

Giá trị thiếu hoặc không hợp lệ (None, chuỗi, bool, NaN, vô cực) KHÔNG được coi là 0: chúng được
liệt kê riêng là "không có dữ liệu" / "không hợp lệ" và không được vẽ.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

QUANTILES_PATH = Path(__file__).resolve().parents[1] / "resources" / "train-feature-quantiles.v1.json"
QUANTILES_SCHEMA = "soc-train-feature-quantiles-v1"

# Không đưa vào biểu đồ: cổng (bản chất là định danh/categorical) và số thứ tự TCP ban đầu (ngẫu
# nhiên). Feature categorical (proto/state/service) không có phân vị nên cũng không vẽ.
EXCLUDED_FEATURES = {
    "sport": "cổng nguồn là định danh, không có thứ tự ý nghĩa",
    "dsport": "cổng đích là định danh, không có thứ tự ý nghĩa",
    "stcpb": "số thứ tự TCP ban đầu ngẫu nhiên",
    "dtcpb": "số thứ tự TCP ban đầu ngẫu nhiên",
}

MIN_LOG_WIDTH = math.log(2.0)
DEFAULT_TOP = 5
MAX_TOP = 12
# Cửa sổ trục chung cho các hàng (đơn vị: độ rộng dải). Giá trị ngoài cửa sổ được vẽ ở mép kèm cờ
# ``clipped`` để UI ghi rõ, không kéo giãn trục làm dải train co lại thành một điểm.
AXIS_MIN_SPAN = (-0.75, 1.75)
AXIS_CAP = (-4.0, 5.0)


def reference_scale(q: Mapping[str, Any]) -> float:
    """Thang ``s`` của feature: mốc phân vị dương nhỏ nhất / 10, hoặc 1 nếu không có mốc dương."""
    edges = q.get("inner_edges") or [q.get("p10"), q.get("p50"), q.get("p90")]
    positive = [float(e) for e in edges if e is not None and float(e) > 0]
    return min(positive) / 10.0 if positive else 1.0


def transform(x: float, scale: float) -> float:
    return math.asinh(x / scale)


def parse_value(raw: Any) -> tuple[Optional[float], Optional[str]]:
    """Trả (giá trị, None) nếu hợp lệ; (None, "missing" | "invalid") nếu không."""
    if raw is None:
        return None, "missing"
    if isinstance(raw, bool):
        return None, "invalid"
    if isinstance(raw, (int, float)):
        value = float(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        if text == "":
            return None, "missing"
        try:
            value = float(text)
        except ValueError:
            return None, "invalid"
    else:
        return None, "invalid"
    if not math.isfinite(value):
        return None, "invalid"
    return value, None


def build_quantile_table(reference: Mapping[str, Any], *, source: str, source_sha256: str) -> Dict[str, Any]:
    """Dựng bảng phân vị từ ``train-reference.json`` của monitor online (A, PR #121).

    Reference lưu ``edges = np.unique(np.quantile(v, [0.1, ..., 0.9]))``. Sau ``np.unique`` phần tử
    nhỏ nhất luôn là p10 và lớn nhất luôn là p90; p50 chỉ xác định chắc chắn khi đủ 9 mốc (không
    trùng), nếu trùng thì để ``null`` thay vì đoán.
    """
    features: Dict[str, Any] = {}
    for name in reference["columns"]:
        spec = reference["bins"].get(name) or {}
        if spec.get("kind") != "num" or name in EXCLUDED_FEATURES:
            continue
        edges = [float(x) for x in spec.get("edges", [])]
        if not edges:
            continue
        features[name] = {
            "p10": edges[0],
            "p50": edges[4] if len(edges) == 9 else None,
            "p90": edges[-1],
            "inner_edges": edges,
            "train_missing_rate": float(reference.get("train_missing_rate", {}).get(name, 0.0)),
        }
    return {
        "schema": QUANTILES_SCHEMA,
        "source": source,
        "source_sha256": source_sha256,
        "dataset_manifest_sha256": reference.get("dataset_manifest_sha256"),
        "train_features_sha256": reference.get("train_features_sha256"),
        "train_rows": reference.get("train_rows"),
        "split": "train",
        "note": ("Phân vị tính trên tập train của dataset v2 (mọi flow, không dùng nhãn hay attack_cat), "
                 "bỏ giá trị thiếu. inner_edges là các phân vị p10..p90 bước 10 sau khi bỏ mốc trùng; "
                 "p10 = mốc nhỏ nhất, p90 = mốc lớn nhất, p50 = null khi có mốc trùng."),
        "excluded_features": dict(EXCLUDED_FEATURES),
        "features": features,
    }


@lru_cache(maxsize=4)
def load_quantiles(path: str = str(QUANTILES_PATH)) -> Dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != QUANTILES_SCHEMA:
        raise ValueError(f"Bảng phân vị sai schema: {data.get('schema')!r}")
    return data


def _feature_row(name: str, value: float, q: Mapping[str, Any]) -> Dict[str, Any]:
    lo, hi = float(q["p10"]), float(q["p90"])
    scale = reference_scale(q)
    l_lo, l_hi = transform(lo, scale), transform(hi, scale)
    width = max(l_hi - l_lo, MIN_LOG_WIDTH)
    u_p90 = (l_hi - l_lo) / width
    u_value = (transform(value, scale) - l_lo) / width
    if u_value < 0:
        side, deviation = "below_p10", -u_value
    elif u_value > u_p90:
        side, deviation = "above_p90", u_value - u_p90
    else:
        side, deviation = "within", 0.0
    p50 = q.get("p50")
    return {
        "feature": name,
        "value": value,
        "p10": lo,
        "p50": float(p50) if p50 is not None else None,
        "p90": hi,
        "scale": scale,
        # Suy biến thật: p10 = p90 (vẽ thành vạch). Dải hẹp hơn sàn vẫn vẽ đúng vị trí p90 (u_p90 < 1).
        "degenerate_band": hi == lo,
        "width_floored": l_hi - l_lo < MIN_LOG_WIDTH,
        "side": side,
        "deviation": round(deviation, 6),
        "u_value": u_value,
        "u_p50": (transform(float(p50), scale) - l_lo) / width if p50 is not None else None,
        "u_p90": u_p90,
    }


def compute_deviation(features: Optional[Mapping[str, Any]], table: Mapping[str, Any],
                      top: int = DEFAULT_TOP) -> Dict[str, Any]:
    """Xếp hạng feature theo độ lệch so với dải p10-p90 của train. Không đọc nhãn/attack_cat."""
    top = max(1, min(int(top), MAX_TOP))
    features = features or {}
    rows: List[Dict[str, Any]] = []
    missing: List[str] = []
    invalid: List[str] = []
    for name, q in table["features"].items():
        value, problem = parse_value(features.get(name))
        if problem == "missing":
            missing.append(name)
        elif problem == "invalid":
            invalid.append(name)
        else:
            rows.append(_feature_row(name, value, q))  # type: ignore[arg-type]

    # Lệch nhiều nhất trước; trong dải thì gần mép dải hơn đứng trước; tên feature phá hòa (ổn định).
    rows.sort(key=lambda r: (-r["deviation"], -abs(r["u_value"] - 0.5 * r["u_p90"]), r["feature"]))
    shown = rows[:top]

    lo = min([AXIS_MIN_SPAN[0]] + [r["u_value"] for r in shown])
    hi = max([AXIS_MIN_SPAN[1]] + [r["u_value"] for r in shown])
    lo, hi = max(lo, AXIS_CAP[0]), min(hi, AXIS_CAP[1])
    for r in shown:
        r["clipped"] = None
        if r["u_value"] < lo:
            r["clipped"] = "low"
        elif r["u_value"] > hi:
            r["clipped"] = "high"

    return {
        "top": shown,
        "axis": {"u_min": lo, "u_max": hi,
                 "unit": "độ rộng dải p10-p90 của train trên thang asinh(x/s)"},
        "summary": {
            "reference_features": len(table["features"]),
            "evaluated": len(rows),
            "outside_band": sum(1 for r in rows if r["side"] != "within"),
            "missing": missing,
            "invalid": invalid,
        },
        "reference": {
            "schema": table.get("schema"),
            "split": table.get("split"),
            "train_rows": table.get("train_rows"),
            "source_sha256": table.get("source_sha256"),
        },
    }


def _main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Dựng bảng phân vị train cho biểu đồ độ lệch feature.")
    parser.add_argument("--build-from", required=True, type=Path, help="train-reference.json của monitor online")
    parser.add_argument("--source", required=True, help="Ghi chú nguồn (đường dẫn trong repo, branch/PR, commit)")
    parser.add_argument("--output", type=Path, default=QUANTILES_PATH)
    args = parser.parse_args(argv)
    raw = args.build_from.read_bytes()
    table = build_quantile_table(json.loads(raw), source=args.source, source_sha256=hashlib.sha256(raw).hexdigest())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(table['features'])} feature -> {args.output.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
