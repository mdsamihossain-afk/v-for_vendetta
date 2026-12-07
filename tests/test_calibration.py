"""Offline unit tests — no network."""

from dhaka_bot.calibration import (
    aggregate_binary,
    clip_binary,
    clip_mc_probs,
    logit_average,
    trimmed_median,
)
from dhaka_bot.cost_guard import choose_tier
from dhaka_bot.tiers import ForecastTier


def test_clip_binary_bounds():
    assert clip_binary(0.0) == 0.02
    assert clip_binary(1.0) == 0.98
    assert clip_binary(0.5) == 0.5


def test_clip_mc_renormalizes():
    out = clip_mc_probs([0.9, 0.0, 0.1], floor=0.01)
    assert abs(sum(out) - 1.0) < 1e-9
    assert min(out) >= 0.01


def test_trimmed_median_and_logit():
    assert trimmed_median([0.1, 0.5, 0.9]) == 0.5
    mid = logit_average([0.2, 0.8])
    assert 0.45 < mid < 0.55
    assert aggregate_binary([0.1, 0.2, 0.9], method="median") == 0.2


def test_choose_tier_degrades():
    assert choose_tier(ForecastTier.B, remaining_usd=5.0, remaining_questions_estimate=10) == ForecastTier.B
    assert choose_tier(ForecastTier.B, remaining_usd=1.0, remaining_questions_estimate=10) == ForecastTier.A
    assert choose_tier(ForecastTier.A, remaining_usd=0.01) == ForecastTier.A
