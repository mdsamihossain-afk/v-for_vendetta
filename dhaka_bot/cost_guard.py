"""Donated-credit survival: poll OpenRouter remaining balance and degrade tiers."""

from __future__ import annotations

import logging
import os
from typing import Any

import requests

from dhaka_bot.tiers import ForecastTier

logger = logging.getLogger(__name__)


def openrouter_limit_remaining(api_key: str | None = None) -> float | None:
    """Return remaining USD on the OpenRouter key, or None if unavailable."""
    key = api_key or os.getenv("OPENROUTER_API_KEY")
    if not key:
        return None
    try:
        resp = requests.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {key}"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json().get("data") or resp.json()
        remaining = data.get("limit_remaining")
        if remaining is None:
            return None
        return float(remaining)
    except Exception as exc:  # noqa: BLE001 — never fail a forecast run on budget probe
        logger.warning("Could not read OpenRouter limit_remaining: %s", exc)
        return None


def choose_tier(
    preferred: ForecastTier,
    *,
    remaining_usd: float | None,
    remaining_questions_estimate: int | None = None,
    degrade_floor_usd: float = 0.25,
) -> ForecastTier:
    """
    Step down Tier B → A when dollars-per-remaining-question fall below floor.

    Never emit a 0.50 default on budget exhaustion — degrade the stack instead.
    """
    if preferred is ForecastTier.A:
        return ForecastTier.A
    if remaining_usd is None:
        return preferred
    if remaining_questions_estimate and remaining_questions_estimate > 0:
        per_q = remaining_usd / remaining_questions_estimate
        if per_q < degrade_floor_usd:
            logger.warning(
                "Budget tight (≈$%.3f/q left); degrading %s → A",
                per_q,
                preferred.value,
            )
            return ForecastTier.A
    if remaining_usd < degrade_floor_usd:
        logger.warning("OpenRouter remaining $%.2f < floor; forcing Tier A", remaining_usd)
        return ForecastTier.A
    return preferred


def budget_banner(tier: ForecastTier, remaining_usd: float | None) -> str:
    rem = "unknown" if remaining_usd is None else f"${remaining_usd:.2f}"
    return f"tier={tier.value} openrouter_remaining={rem}"


def wrap_monetary_cost_manager(max_cost: float) -> Any:
    """Return forecasting-tools MonetaryCostManager if present, else a no-op CM."""
    try:
        from forecasting_tools import MonetaryCostManager

        return MonetaryCostManager(max_cost)
    except Exception:  # noqa: BLE001
        from contextlib import nullcontext

        return nullcontext()
