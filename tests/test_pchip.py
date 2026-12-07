"""Offline PCHIP and aggregation checks. No network."""

from dhaka_bot.calibration import aggregate_binary, aggregate_mc, sharp_disagreement
from dhaka_bot.pchip import median_pchip_knots, pchip_eval
from dhaka_bot.prompts import continuous_prompt
from dhaka_bot.tiers import tier_llm_config
from dhaka_bot.tiers import ForecastTier


def test_pchip_hits_knots_and_stays_between_them():
    knots = [(0.1, 10.0), (0.5, 40.0), (0.9, 70.0)]
    assert abs(pchip_eval(knots, 0.1) - 10.0) < 1e-9
    assert abs(pchip_eval(knots, 0.9) - 70.0) < 1e-9
    mid = pchip_eval(knots, 0.5)
    assert abs(mid - 40.0) < 1e-6
    between = pchip_eval(knots, 0.3)
    assert 10.0 <= between <= 40.0


def test_pointwise_median_is_middle_lab_and_cdf_is_valid():
    low = [(0.1, 10.0), (0.2, 20.0), (0.4, 30.0), (0.5, 40.0), (0.6, 50.0), (0.8, 60.0), (0.9, 70.0)]
    high = [(prob, value + 20.0) for prob, value in low]
    knots = median_pchip_knots(
        [low, high],
        lower=0.0,
        upper=100.0,
        open_lower=True,
        open_upper=True,
    )
    by_prob = dict(knots)
    # Median of 40 and 60 at p50, before smoothing pulls it slightly. Stay in between.
    assert 40.0 <= by_prob[0.5] <= 60.0
    assert all(knots[i][1] < knots[i + 1][1] for i in range(len(knots) - 1))

    from forecasting_tools import NumericDistribution, Percentile

    distribution = NumericDistribution(
        declared_percentiles=[Percentile(percentile=prob, value=value) for prob, value in knots],
        open_upper_bound=True,
        open_lower_bound=True,
        upper_bound=100.0,
        lower_bound=0.0,
        zero_point=None,
        cdf_size=201,
    )
    cdf = distribution.get_cdf()
    assert len(cdf) == 201
    assert cdf[0].percentile <= cdf[-1].percentile


def test_non_monotone_lab_is_repaired():
    messy = [(0.1, 50.0), (0.5, 10.0), (0.9, 40.0)]
    knots = median_pchip_knots([messy], lower=0.0, upper=100.0)
    values = [value for _, value in knots]
    assert values == sorted(values)
    assert values[0] < values[-1]


def test_tier_a_logit_differs_from_tier_b_median():
    probs = [0.1, 0.2, 0.9]
    assert aggregate_binary(probs, method="median") == 0.2
    assert aggregate_binary(probs, method="logit") > 0.2
    mixed = aggregate_mc([[0.8, 0.2], [0.6, 0.4]], floor=0.01)
    assert abs(sum(mixed) - 1.0) < 1e-9
    assert min(mixed) >= 0.01
    assert sharp_disagreement([0.1, 0.9])
    assert not sharp_disagreement([0.4, 0.5])


def test_continuous_prompt_includes_median_percentile():
    prompt = continuous_prompt(
        kind="numeric",
        question_text="How many?",
        background="",
        resolution="Count the official total.",
        fine_print="",
        research="none",
        unit="people",
        lower_message="not below 0",
        upper_message="not above 100",
        conditional_note="",
    )
    assert "Percentile 50" in prompt
    assert "still unresolved" in prompt or "Resolution" in prompt or "wide 90/10" in prompt


def test_donated_lab_guard_rejects_grok(monkeypatch):
    monkeypatch.setenv("DONATED_OPENROUTER_KEY_ENABLED", "true")
    monkeypatch.setenv("TIER_A_OPENAI_MODEL", "openrouter/x-ai/grok-4")
    try:
        tier_llm_config(ForecastTier.A)
    except RuntimeError as exc:
        assert "donated" in str(exc).lower()
    else:
        raise AssertionError("grok model was accepted on a donated key")
