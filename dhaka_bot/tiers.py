"""Tier A/B model stacks — OpenAI / Anthropic / Google only (donated OpenRouter labs).

xAI/Grok is intentionally excluded: donated Metaculus OpenRouter credits do not
cover it, and a $0-upfront-capital Dhaka setup should not require personal cards.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from typing import Any


class ForecastTier(str, Enum):
    """Per-question spend targets for donated-credit survival."""

    A = "A"  # ~$0.12/q — MiniBench
    B = "B"  # ~$0.32/q — FutureEval / Market Pulse


@dataclass(frozen=True)
class TierConfig:
    name: ForecastTier
    target_usd_per_question: float
    clip_lo: float
    clip_hi: float
    asknews_allow_archive: bool
    ensemble_keys: tuple[str, ...]
    llms: dict[str, Any]


# Model IDs are OpenRouter litellm-style and easy to swap via env overrides.
# Defaults track Metaculus donated-lab coverage (OpenAI, Anthropic, Google).
_DEFAULT_A = {
    "openai": "openrouter/openai/gpt-5-mini",
    "anthropic": "openrouter/anthropic/claude-haiku-4.5",
    "google": "openrouter/google/gemini-2.5-flash",
    "parser": "openrouter/google/gemini-2.5-flash",
}
_DEFAULT_B = {
    "openai": "openrouter/openai/gpt-5.1",
    "anthropic": "openrouter/anthropic/claude-sonnet-4.5",
    "google": "openrouter/google/gemini-3-pro-preview",
    "parser": "openrouter/openai/gpt-5-mini",
}


_NON_DONATED_MARKERS = ("grok", "x-ai/", "/xai", "xai/")


def _env_model(key: str, default: str) -> str:
    model = os.getenv(key, default)
    flag = os.getenv("DONATED_OPENROUTER_KEY_ENABLED", "").strip().lower()
    if flag in {"1", "true", "yes"}:
        lowered = model.lower()
        if any(marker in lowered for marker in _NON_DONATED_MARKERS):
            raise RuntimeError(
                f"{key}={model} is outside the donated OpenAI, Anthropic, and Google labs"
            )
    return model


def _general_llm(model: str, temperature: float = 0.3, timeout: int = 90):
    from forecasting_tools import GeneralLlm

    return GeneralLlm(
        model=model,
        temperature=temperature,
        timeout=timeout,
        allowed_tries=2,
    )


def tier_llm_config(tier: ForecastTier) -> TierConfig:
    if tier is ForecastTier.A:
        models = {
            "openai": _env_model("TIER_A_OPENAI_MODEL", _DEFAULT_A["openai"]),
            "anthropic": _env_model("TIER_A_ANTHROPIC_MODEL", _DEFAULT_A["anthropic"]),
            "google": _env_model("TIER_A_GOOGLE_MODEL", _DEFAULT_A["google"]),
            "parser": _env_model("TIER_A_PARSER_MODEL", _DEFAULT_A["parser"]),
        }
        return TierConfig(
            name=ForecastTier.A,
            target_usd_per_question=float(os.getenv("TIER_A_USD", "0.12")),
            clip_lo=0.03,
            clip_hi=0.97,
            asknews_allow_archive=False,
            ensemble_keys=("forecaster_openai", "forecaster_anthropic", "forecaster_google"),
            llms={
                "default": _general_llm(models["openai"]),
                "forecaster_openai": _general_llm(models["openai"]),
                "forecaster_anthropic": _general_llm(models["anthropic"]),
                "forecaster_google": _general_llm(models["google"]),
                "parser": _general_llm(models["parser"], temperature=0.0, timeout=60),
                "summarizer": _general_llm(models["parser"], temperature=0.0, timeout=60),
                # Raw AskNews summaries → forecasters (no LLM-as-researcher loop).
                "researcher": "asknews/news-summaries",
            },
        )

    models = {
        "openai": _env_model("TIER_B_OPENAI_MODEL", _DEFAULT_B["openai"]),
        "anthropic": _env_model("TIER_B_ANTHROPIC_MODEL", _DEFAULT_B["anthropic"]),
        "google": _env_model("TIER_B_GOOGLE_MODEL", _DEFAULT_B["google"]),
        "parser": _env_model("TIER_B_PARSER_MODEL", _DEFAULT_B["parser"]),
    }
    return TierConfig(
        name=ForecastTier.B,
        target_usd_per_question=float(os.getenv("TIER_B_USD", "0.32")),
        clip_lo=0.02,
        clip_hi=0.98,
        asknews_allow_archive=True,
        ensemble_keys=("forecaster_openai", "forecaster_anthropic", "forecaster_google"),
        llms={
            "default": _general_llm(models["openai"], timeout=120),
            "forecaster_openai": _general_llm(models["openai"], timeout=120),
            "forecaster_anthropic": _general_llm(models["anthropic"], timeout=120),
            "forecaster_google": _general_llm(models["google"], timeout=120),
            "parser": _general_llm(models["parser"], temperature=0.0, timeout=60),
            "summarizer": _general_llm(models["parser"], temperature=0.0, timeout=60),
            "researcher": "asknews/news-summaries",
        },
    )


def tier_from_env(default: ForecastTier = ForecastTier.A) -> ForecastTier:
    raw = os.getenv("FORECAST_TIER", default.value).strip().upper()
    if raw in {"A", "TIER_A", "MINIBENCH", "CHEAP"}:
        return ForecastTier.A
    if raw in {"B", "TIER_B", "FUTUREEVAL", "MARKET_PULSE", "FULL"}:
        return ForecastTier.B
    return default


def default_tier_for_mode(mode: str) -> ForecastTier:
    if mode in {"minibench", "test_questions"}:
        return ForecastTier.A
    return ForecastTier.B
