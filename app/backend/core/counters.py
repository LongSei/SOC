"""Bộ đếm trong process cho /api/v1/metrics (reset khi restart; số bền đọc từ DB)."""
from __future__ import annotations

import threading
import time
from collections import Counter
from typing import Dict

_lock = threading.Lock()
_counts: Counter = Counter()
STARTED_AT_MS = int(time.time() * 1000)


def incr(name: str, n: int = 1) -> None:
    with _lock:
        _counts[name] += n


def snapshot() -> Dict[str, int]:
    with _lock:
        return dict(_counts)


def reset() -> None:
    with _lock:
        _counts.clear()
