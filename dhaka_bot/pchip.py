"""PCHIP quantile smoothing and pointwise CDF median for numeric and date questions.

forecasting-tools interpolates sparse percentiles linearly. The playbook replaces
that with a monotone PCHIP quantile function (Fritsch–Carlson) and aggregates
labs by the pointwise median of their CDFs, with a small tail pad so the
submitted distribution is not a spike.
"""

from __future__ import annotations

# Probabilities where labs are compared, then where the smooth curve is sampled.
MEDIAN_GRID: tuple[float, ...] = (0.1, 0.2, 0.4, 0.5, 0.6, 0.8, 0.9)
SAMPLE_GRID: tuple[float, ...] = (0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95)


def isotonic_increasing(values: list[float]) -> list[float]:
    """Pool-adjacent-violators so quantile values do not decrease."""
    blocks: list[list[float]] = [[value, 1.0] for value in values]
    index = 0
    while index < len(blocks) - 1:
        left = blocks[index][0] / blocks[index][1]
        right = blocks[index + 1][0] / blocks[index + 1][1]
        if left > right:
            blocks[index] = [
                blocks[index][0] + blocks[index + 1][0],
                blocks[index][1] + blocks[index + 1][1],
            ]
            del blocks[index + 1]
            if index:
                index -= 1
        else:
            index += 1
    repaired: list[float] = []
    for total, count in blocks:
        repaired.extend([total / count] * int(count))
    return repaired


def _strictly_increasing(values: list[float], gap: float) -> list[float]:
    if not values:
        return []
    out = [values[0]]
    for value in values[1:]:
        out.append(value if value > out[-1] + gap else out[-1] + gap)
    return out


def _slopes(xs: list[float], ys: list[float]) -> list[float]:
    n = len(xs)
    h = [xs[i + 1] - xs[i] for i in range(n - 1)]
    delta = [(ys[i + 1] - ys[i]) / h[i] for i in range(n - 1)]
    if n == 2:
        return [delta[0], delta[0]]
    slopes = [0.0] * n
    for i in range(1, n - 1):
        if delta[i - 1] == 0 or delta[i] == 0 or delta[i - 1] * delta[i] < 0:
            slopes[i] = 0.0
        else:
            w1 = 2 * h[i] + h[i - 1]
            w2 = h[i] + 2 * h[i - 1]
            slopes[i] = (w1 + w2) / ((w1 / delta[i - 1]) + (w2 / delta[i]))

    def _end(d0: float, d1: float, h0: float, h1: float) -> float:
        slope = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
        if slope * d0 <= 0:
            return 0.0
        if d0 * d1 < 0 and abs(slope) > abs(3 * d0):
            return 3 * d0
        return slope

    slopes[0] = _end(delta[0], delta[1], h[0], h[1])
    slopes[-1] = _end(delta[-1], delta[-2], h[-1], h[-2])
    return slopes


def pchip_eval(knots: list[tuple[float, float]], x: float) -> float:
    """Evaluate a monotone PCHIP quantile function. Flat outside the knots."""
    if len(knots) < 2:
        raise ValueError("PCHIP needs at least two knots")
    xs = [p for p, _ in knots]
    ys = [v for _, v in knots]
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    slopes = _slopes(xs, ys)
    idx = 0
    while xs[idx + 1] < x:
        idx += 1
    h = xs[idx + 1] - xs[idx]
    t = (x - xs[idx]) / h
    t2 = t * t
    t3 = t2 * t
    h00 = 2 * t3 - 3 * t2 + 1
    h10 = t3 - 2 * t2 + t
    h01 = -2 * t3 + 3 * t2
    h11 = t3 - t2
    return (
        h00 * ys[idx]
        + h10 * h * slopes[idx]
        + h01 * ys[idx + 1]
        + h11 * h * slopes[idx + 1]
    )


def _repair_knots(pairs: list[tuple[float, float]]) -> list[tuple[float, float]]:
    ordered = sorted((float(p), float(v)) for p, v in pairs if 0 < float(p) < 1)
    if len(ordered) < 2:
        raise ValueError("need at least two percentiles")
    deduped: list[tuple[float, float]] = []
    for prob, value in ordered:
        if deduped and abs(prob - deduped[-1][0]) < 1e-6:
            deduped[-1] = (prob, value)
        else:
            deduped.append((prob, value))
    if len(deduped) < 2:
        raise ValueError("percentiles collapsed")
    values = isotonic_increasing([value for _, value in deduped])
    return [(prob, value) for (prob, _), value in zip(deduped, values, strict=True)]


def _value_at(knots: list[tuple[float, float]], prob: float) -> float:
    return pchip_eval(knots, prob)


def _tail_pad(
    knots: list[tuple[float, float]], span: float
) -> list[tuple[float, float]]:
    """Extend beyond p10/p90 by half a neighboring bin so tails are not a spike."""
    width = max(span * 0.01, 1e-6)
    low_anchor = _value_at(knots, 0.1)
    low_next = _value_at(knots, 0.2)
    high_anchor = _value_at(knots, 0.9)
    high_prev = _value_at(knots, 0.8)
    low = low_anchor - 0.5 * max(low_next - low_anchor, width)
    high = high_anchor + 0.5 * max(high_anchor - high_prev, width)
    padded = [(0.02, low), *knots, (0.98, high)]
    return _repair_knots(padded)


def _window(
    lower: float,
    upper: float,
    *,
    open_lower: bool,
    open_upper: bool,
    zero_point: float | None,
) -> tuple[float, float]:
    if upper <= lower:
        raise ValueError("upper bound must exceed lower bound")
    span = upper - lower
    if open_lower:
        lo = lower - 0.2 * span
    else:
        lo = lower + 0.01 * span
    if open_upper:
        hi = upper + 0.2 * span
    else:
        hi = upper - 0.01 * span
    if zero_point is not None:
        lo = max(lo, zero_point + max(span * 1e-6, 1e-9))
    if hi <= lo:
        raise ValueError("no room inside the question bounds")
    return lo, hi


def median_pchip_knots(
    labs: list[list[tuple[float, float]]],
    *,
    lower: float,
    upper: float,
    open_lower: bool = True,
    open_upper: bool = True,
    zero_point: float | None = None,
) -> list[tuple[float, float]]:
    """Pointwise median of lab quantiles, PCHIP-smoothed onto SAMPLE_GRID."""
    repaired: list[list[tuple[float, float]]] = []
    for lab in labs:
        try:
            repaired.append(_repair_knots(lab))
        except ValueError:
            continue
    if not repaired:
        raise ValueError("no usable percentile forecasts")

    median_knots: list[tuple[float, float]] = []
    for prob in MEDIAN_GRID:
        samples = sorted(_value_at(lab, prob) for lab in repaired)
        mid = len(samples) // 2
        if len(samples) % 2:
            value = samples[mid]
        else:
            value = 0.5 * (samples[mid - 1] + samples[mid])
        median_knots.append((prob, value))

    lo, hi = _window(
        lower,
        upper,
        open_lower=open_lower,
        open_upper=open_upper,
        zero_point=zero_point,
    )
    span = upper - lower
    padded = _tail_pad(median_knots, span)
    gap = max(span * 1e-6, 1e-9)
    sampled = [(prob, min(hi, max(lo, pchip_eval(padded, prob)))) for prob in SAMPLE_GRID]
    values = _fit_inside([value for _, value in sampled], lo, hi, gap)
    return [(prob, value) for (prob, _), value in zip(sampled, values, strict=True)]


def _fit_inside(values: list[float], lo: float, hi: float, gap: float) -> list[float]:
    fitted = _strictly_increasing([min(hi, max(lo, value)) for value in values], gap)
    if fitted[-1] <= hi:
        return fitted
    shift = fitted[-1] - hi
    shifted = _strictly_increasing([min(hi, max(lo, value - shift)) for value in fitted], gap)
    if shifted[-1] <= hi:
        return shifted
    count = len(shifted)
    if lo + gap * (count - 1) >= hi:
        raise ValueError("smoothed quantiles do not fit inside the bounds")
    return [lo + (hi - lo) * index / (count - 1) for index in range(count)]
