"""
Dhaka lean Metaculus bot — MIT-licensed, $0-upfront-capital stack.

Synthesizes Metaculus metac-bot-template (forecasting-tools API/cost wrappers)
with nostreambot-inspired practices: AskNews-first research (no LLM researcher
loop), 3-lab OpenAI/Anthropic/Google ensemble, hard probability clipping, and
Tier A/B spend routing for donated OpenRouter credit survival.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Literal

import dotenv

from bot_helpers import (
    check_environment,
    print_run_summary_banner,
    print_startup_banner,
    silence_noisy_dependencies,
)

silence_noisy_dependencies()

from forecasting_tools import (  # noqa: E402
    AskNewsSearcher,
    BinaryPrediction,
    BinaryQuestion,
    GeneralLlm,
    MetaculusClient,
    MetaculusQuestion,
    MultipleChoiceQuestion,
    PredictedOptionList,
    ReasonedPrediction,
    clean_indents,
    structure_output,
)

from dhaka_bot.calibration import clip_binary, clip_mc_probs, trimmed_median  # noqa: E402
from dhaka_bot.cost_guard import (  # noqa: E402
    budget_banner,
    choose_tier,
    openrouter_limit_remaining,
    wrap_monetary_cost_manager,
)
from dhaka_bot.tiers import (  # noqa: E402
    ForecastTier,
    default_tier_for_mode,
    tier_from_env,
    tier_llm_config,
)
from template_bot import FallTemplateBot2026  # noqa: E402

dotenv.load_dotenv()
logger = logging.getLogger(__name__)

RunMode = Literal[
    "tournament",
    "minibench",
    "metaculus_cup",
    "market_pulse",
    "test_questions",
]


class DhakaLeanBot(FallTemplateBot2026):
    """AskNews + 3-lab median ensemble with hard caps and tiered spend."""

    _max_concurrent_questions = 1

    def __init__(self, tier_config, *args, **kwargs):
        self.tier_config = tier_config
        self.ensemble_keys = tier_config.ensemble_keys
        self.clip_lo = tier_config.clip_lo
        self.clip_hi = tier_config.clip_hi
        kwargs.setdefault("llms", tier_config.llms)
        # One research report; ensemble happens across forecaster_* models.
        kwargs.setdefault("research_reports_per_question", 1)
        kwargs.setdefault("predictions_per_research_report", 1)
        kwargs.setdefault("use_research_summary_to_forecast", False)
        kwargs.setdefault("skip_previously_forecasted_questions", True)
        kwargs.setdefault("extra_metadata_in_explanation", True)
        super().__init__(*args, **kwargs)

    async def run_research(self, question: MetaculusQuestion) -> str:
        """Feed raw AskNews (or cheap fallback) straight to forecasters."""
        async with self._concurrency_limiter:
            researcher = self.get_llm("researcher")
            prompt = question.question_text
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

            if (
                researcher == "asknews/news-summaries"
                or str(researcher).startswith("asknews/")
            ):
                try:
                    research = await AskNewsSearcher().call_preconfigured_version(
                        "asknews/news-summaries", prompt
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("AskNews failed (%s); falling back to empty research", exc)
                    research = ""
            elif isinstance(researcher, GeneralLlm):
                research = await researcher.invoke(
                    clean_indents(
                        f"""
                        You assist a superforecaster. Summarize only dated, sourceable facts.
                        Do not forecast. Current time: {now}.
                        Question: {question.question_text}
                        Resolution criteria: {question.resolution_criteria}
                        Fine print: {question.fine_print}
                        """
                    )
                )
            else:
                research = ""

            header = (
                f"Current UTC timestamp: {now}\n"
                f"Resolution criteria (assume unresolved unless clearly already decided):\n"
                f"{question.resolution_criteria}\n"
                f"Fine print:\n{question.fine_print}\n"
            )
            combined = f"{header}\n---\nResearch:\n{research or '(no research retrieved)'}"
            logger.info("Research for %s (%d chars)", question.page_url, len(combined))
            return combined

    async def _ensemble_reasonings(self, prompt: str) -> tuple[list[str], list[str]]:
        reasonings: list[str] = []
        labels: list[str] = []
        for key in self.ensemble_keys:
            try:
                text = await self.get_llm(key, "llm").invoke(prompt)
                reasonings.append(text)
                labels.append(key)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Ensemble member %s failed: %s", key, exc)
        if not reasonings:
            # Last resort: single default model (still never hard-code 0.50).
            text = await self.get_llm("default", "llm").invoke(prompt)
            reasonings.append(text)
            labels.append("default")
        return reasonings, labels

    async def _binary_prompt_to_forecast(
        self,
        question: BinaryQuestion,
        prompt: str,
    ) -> ReasonedPrediction[float]:
        reasonings, labels = await self._ensemble_reasonings(prompt)
        preds: list[float] = []
        parsing_instructions = clean_indents(
            f"""
            The text given to you is trying to give a probability forecast for a binary question.
            {self._create_resolved_question_parsing_message()}
            """
        )
        for reasoning in reasonings:
            binary_prediction: BinaryPrediction = await structure_output(
                reasoning,
                BinaryPrediction,
                model=self.get_llm("parser", "llm"),
                num_validation_samples=self._structure_output_validation_samples,
                additional_instructions=parsing_instructions,
            )
            preds.append(
                clip_binary(
                    binary_prediction.prediction_in_decimal,
                    self.clip_lo,
                    self.clip_hi,
                )
            )

        decimal_pred = clip_binary(trimmed_median(preds), self.clip_lo, self.clip_hi)
        per_model = ", ".join(
            f"{lab}={p:.3f}" for lab, p in zip(labels, preds, strict=False)
        )
        combined_reasoning = (
            f"Tier {self.tier_config.name.value} ensemble median={decimal_pred:.3f} "
            f"[{per_model}]\n\n" + "\n\n---\n\n".join(reasonings)
        )
        logger.info(
            "Forecasted %s binary=%s (%s)",
            question.page_url,
            decimal_pred,
            per_model,
        )
        return ReasonedPrediction(
            prediction_value=decimal_pred, reasoning=combined_reasoning
        )

    async def _multiple_choice_prompt_to_forecast(
        self,
        question: MultipleChoiceQuestion,
        prompt: str,
    ) -> ReasonedPrediction[PredictedOptionList]:
        # Keep template parsing; clip option floors after a single strong call.
        # Full MC ensembling across labs is a Phase-4 enhancement.
        result = await super()._multiple_choice_prompt_to_forecast(question, prompt)
        option_list = result.prediction_value
        try:
            probs = [opt.probability for opt in option_list.predicted_options]
            clipped = clip_mc_probs(probs, floor=self.clip_lo / max(len(probs), 1))
            for opt, p in zip(option_list.predicted_options, clipped, strict=False):
                opt.probability = p
        except Exception as exc:  # noqa: BLE001
            logger.warning("MC clip skipped: %s", exc)
        return result


def build_bot(tier: ForecastTier, *, publish: bool) -> DhakaLeanBot:
    cfg = tier_llm_config(tier)
    return DhakaLeanBot(
        cfg,
        publish_reports_to_metaculus=publish,
        folder_to_save_reports_to=None,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Dhaka lean Metaculus bot")
    parser.add_argument(
        "--mode",
        type=str,
        choices=[
            "tournament",
            "minibench",
            "metaculus_cup",
            "market_pulse",
            "test_questions",
        ],
        default=os.getenv("RUN_MODE", "tournament"),
        help="What to forecast on (default: tournament = seasonal FutureEval + MiniBench)",
    )
    parser.add_argument(
        "--tier",
        type=str,
        choices=["A", "B", "auto"],
        default=os.getenv("FORECAST_TIER", "auto"),
        help="Spend tier (auto picks A for MiniBench/test, B otherwise)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not publish forecasts to Metaculus",
    )
    return parser.parse_args()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    args = parse_args()
    run_mode: RunMode = args.mode  # type: ignore[assignment]

    check_environment(strict=True)
    publish_to_metaculus = not args.dry_run and os.getenv("DRY_RUN", "").lower() not in {
        "1",
        "true",
        "yes",
    }
    print_startup_banner(run_mode, will_publish=publish_to_metaculus)

    if args.tier == "A":
        preferred = ForecastTier.A
    elif args.tier == "B":
        preferred = ForecastTier.B
    else:
        preferred = default_tier_for_mode(run_mode)
        env_tier = os.getenv("FORECAST_TIER", "").strip().upper()
        if env_tier and env_tier not in {"AUTO", ""}:
            preferred = tier_from_env(preferred)

    remaining = openrouter_limit_remaining()
    tier = choose_tier(preferred, remaining_usd=remaining)
    print(f"💳 {budget_banner(tier, remaining)}")

    bot = build_bot(tier, publish=publish_to_metaculus)

    TOURNAMENT_URLS = {
        "tournament": "https://www.metaculus.com/tournament/fall-futureeval-2026/",
        "minibench": "https://www.metaculus.com/tournament/minibench/",
        "metaculus_cup": "https://www.metaculus.com/tournament/metaculus-cup-fall-2026/",
        "market_pulse": "https://www.metaculus.com/tournament/market-pulse-26q4/",
        "test_questions": "https://www.metaculus.com/tournament/bot-testing-area/",
    }

    client = MetaculusClient()
    max_batch_cost = bot.tier_config.target_usd_per_question * 10

    with wrap_monetary_cost_manager(max_batch_cost):
        if run_mode == "tournament":
            seasonal = asyncio.run(
                bot.forecast_on_tournament(
                    client.CURRENT_AI_COMPETITION_ID, return_exceptions=True
                )
            )
            # Protect first MiniBench evaluation: only join MiniBench when enabled.
            if os.getenv("ENABLE_MINIBENCH", "0") in {"1", "true", "yes"}:
                mini = asyncio.run(
                    bot.forecast_on_tournament(
                        client.CURRENT_MINIBENCH_ID, return_exceptions=True
                    )
                )
                forecast_reports = seasonal + mini
            else:
                logger.info(
                    "Skipping MiniBench (set ENABLE_MINIBENCH=1 only for your "
                    "one-shot credit-evaluation round)."
                )
                forecast_reports = seasonal
        elif run_mode == "minibench":
            forecast_reports = asyncio.run(
                bot.forecast_on_tournament(
                    client.CURRENT_MINIBENCH_ID, return_exceptions=True
                )
            )
        elif run_mode == "metaculus_cup":
            bot.skip_previously_forecasted_questions = False
            forecast_reports = asyncio.run(
                bot.forecast_on_tournament(
                    client.CURRENT_METACULUS_CUP_ID, return_exceptions=True
                )
            )
        elif run_mode == "market_pulse":
            # 26Q4 schema recon / 27Q1 Day-1 — confirm slug each season.
            pulse_id = os.getenv("MARKET_PULSE_ID", "market-pulse-26q4")
            forecast_reports = asyncio.run(
                bot.forecast_on_tournament(pulse_id, return_exceptions=True)
            )
        elif run_mode == "test_questions":
            bot.skip_previously_forecasted_questions = False
            forecast_reports = asyncio.run(
                bot.forecast_on_tournament("bot-testing-area", return_exceptions=True)
            )
        else:
            raise SystemExit(f"Unknown mode: {run_mode}")

    bot.log_report_summary(forecast_reports)
    print_run_summary_banner(
        forecast_reports,
        will_publish=publish_to_metaculus,
        tournament_url=TOURNAMENT_URLS.get(run_mode),
    )
