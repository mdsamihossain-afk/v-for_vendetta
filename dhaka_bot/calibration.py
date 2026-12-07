"""Probability calibration helpers validated on 2025–2026 Metaculus bot surveys."""

from __future__ import annotations

import math
from statistics import median
from typing import Sequence


def clip_binary(p: float, lo: float = 0.02, hi: float = 0.98) -> float:
    """Hard-cap binary probs to avoid catastrophic log-score blowups."""
    return max(lo, min(hi, float(p)))


def clip_mc_probs(probs: Sequence[float], floor: float = 0.01) -> list[float]:
    """Enforce a minimum mass on every MC option (post-normalize guarantee)."""
    if not probs:
        return []
    n = len(probs)
    floor = min(floor, 1.0 / n)
    raw = [max(0.0, float(p)) for p in probs]
    total = sum(raw) or 1.0
    remaining = 1.0 - floor * n
    return [floor + remaining * (p / total) for p in raw]


def trimmed_median(values: Sequence[float]) -> float:
    """Median aggregation (matches nostreambot's simple ensemble result)."""
    if not values:
        raise ValueError("trimmed_median requires at least one value")
    return float(median(values))


def aggregate_binary(probs: Sequence[float], *, method: str) -> float:
    """Tier A uses an equal-weight logit average. Tier B uses a trimmed median."""
    if method == "logit":
        return logit_average(probs)
    if method == "median":
        return trimmed_median(probs)
    raise ValueError(f"unknown binary aggregation method: {method}")


def aggregate_mc(rows: Sequence[Sequence[float]], *, floor: float) -> list[float]:
    """Equal-weight logit average of aligned option probabilities, then a floor."""
    if not rows or not rows[0]:
        raise ValueError("aggregate_mc requires at least one option row")
    width = len(rows[0])
    averaged = [
        logit_average([row[index] for row in rows])
        for index in range(width)
    ]
    return clip_mc_probs(averaged, floor=floor)


def sharp_disagreement(probs: Sequence[float], gap: float = 0.35) -> bool:
    if len(probs) < 2:
        return False
    return max(probs) - min(probs) >= gap


def logit_average(probs: Sequence[float], eps: float = 1e-6) -> float:
    """Equal-weight average in logit space, then sigmoid back."""
    if not probs:
        raise ValueError("logit_average requires at least one value")
    logits = []
    for p in probs:
        p = min(1 - eps, max(eps, float(p)))
        logits.append(math.log(p / (1 - p)))
    mean_logit = sum(logits) / len(logits)
    return 1.0 / (1.0 + math.exp(-mean_logit))
