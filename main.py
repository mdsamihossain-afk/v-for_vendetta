"""
Dhaka lean Metaculus bot — MIT-licensed, $0-upfront-capital stack.

Synthesizes Metaculus metac-bot-template (forecasting-tools API/cost wrappers)
with nostreambot-inspired practices: AskNews-first research (no LLM researcher
loop), 3-lab OpenAI/Anthropic/Google ensemble, PCHIP numeric smoothing, hard
probability clipping, and Tier A/B spend routing for donated OpenRouter credit
survival. Reddit search fills research the planned feeds do not cover.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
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
    BinaryPrediction,
    BinaryQuestion,
    DatePercentile,
    DateQuestion,
    GeneralLlm,
    MetaculusClient,
    MetaculusQuestion,
    MultipleChoiceQuestion,
    NumericDistribution,
    NumericQuestion,
    Percentile,
    PredictedOption,
    PredictedOptionList,
    ReasonedPrediction,
    clean_indents,
    structure_output,
)

from dhaka_bot.calibration import (  # noqa: E402
    aggregate_binary,
    aggregate_mc,
    clip_binary,
    sharp_disagreement,
)
from dhaka_bot.cost_guard import (  # noqa: E402
    budget_banner,
    choose_tier,
    openrouter_limit_remaining,
    wrap_monetary_cost_manager,
)
from dhaka_bot.pchip import median_pchip_knots  # noqa: E402
from dhaka_bot.prompts import continuous_prompt  # noqa: E402
from dhaka_bot.research import archive_allowed, gather_research  # noqa: E402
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
        """AskNews plus planned free feeds. Reddit only covers what those miss."""
        async with self._concurrency_limiter:
            mode = getattr(self, "run_mode", "")
            allow_archive = archive_allowed(
                tier_allows=self.tier_config.asknews_allow_archive,
                mode=mode,
            )
            try:
                minutes = int(os.getenv("CLOSE_GATE_MINUTES", "30"))
            except ValueError:
                minutes = 30
            return await gather_research(
                question,
                allow_archive=allow_archive,
                close_gate_minutes=minutes,
            )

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
        for reasoning in reasonings:
            preds.append(await self._parse_binary(reasoning))
        if (
            self.tier_config.name is ForecastTier.A
            and sharp_disagreement(preds)
            and os.getenv("TIER_A_ADJUDICATE", "0").strip().lower() in {"1", "true", "yes"}
        ):
            adjudicator = os.getenv(
                "TIER_A_ADJUDICATOR_MODEL", "openrouter/openai/gpt-5.1"
            )
            try:
                text = await GeneralLlm(
                    model=adjudicator,
                    temperature=0.2,
                    timeout=90,
                    allowed_tries=2,
                ).invoke(
                    prompt
                    + "\n\nThe cheap panel disagrees sharply. Give your own probability."
                )
                preds.append(await self._parse_binary(text))
                labels.append("adjudicator")
            except Exception as exc:  # noqa: BLE001
                logger.warning("Tier A adjudicator failed: %s", exc)

        method = "logit" if self.tier_config.name is ForecastTier.A else "median"
        decimal_pred = clip_binary(
            aggregate_binary(preds, method=method), self.clip_lo, self.clip_hi
        )
        per_model = ", ".join(
            f"{lab}={p:.3f}" for lab, p in zip(labels, preds, strict=False)
        )
        combined_reasoning = (
            f"Tier {self.tier_config.name.value} ensemble {method}={decimal_pred:.3f} "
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

    async def _parse_binary(self, reasoning: str) -> float:
        parsing_instructions = clean_indents(
            f"""
            The text given to you is trying to give a probability forecast for a binary question.
            {self._create_resolved_question_parsing_message()}
            """
        )
        binary_prediction: BinaryPrediction = await structure_output(
            reasoning,
            BinaryPrediction,
            model=self.get_llm("parser", "llm"),
            num_validation_samples=self._structure_output_validation_samples,
            additional_instructions=parsing_instructions,
        )
        return clip_binary(
            binary_prediction.prediction_in_decimal,
            self.clip_lo,
            self.clip_hi,
        )

    async def _multiple_choice_prompt_to_forecast(
        self,
        question: MultipleChoiceQuestion,
        prompt: str,
    ) -> ReasonedPrediction[PredictedOptionList]:
        reasonings, labels = await self._ensemble_reasonings(prompt)
        parsing_instructions = clean_indents(
            f"""
            Make sure that all option names are one of the following:
            {question.options}

            The text you are parsing may prepend these options with some variation of "Option" which you should remove if not part of the option names I just gave you.
            Additionally, you may sometimes need to parse a 0% probability. Please do not skip options with 0% but rather make it an entry in your final list with 0% probability.
            {self._create_resolved_question_parsing_message()}
            """
        )
        rows: list[list[float]] = []
        kept: list[str] = []
        for reasoning, label in zip(reasonings, labels, strict=False):
            try:
                parsed: PredictedOptionList = await structure_output(
                    text_to_structure=reasoning,
                    output_type=PredictedOptionList,
                    model=self.get_llm("parser", "llm"),
                    num_validation_samples=self._structure_output_validation_samples,
                    additional_instructions=parsing_instructions,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("MC member %s failed: %s", label, exc)
                continue
            by_name = {
                option.option_name.lower(): option.probability
                for option in parsed.predicted_options
            }
            rows.append([by_name.get(name.lower(), 0.0) for name in question.options])
            kept.append(label)
        if not rows:
            raise RuntimeError(f"No multiple-choice forecast parsed for {question.page_url}")
        probs = aggregate_mc(rows, floor=self.clip_lo / max(len(question.options), 1))
        option_list = PredictedOptionList(
            predicted_options=[
                PredictedOption(option_name=name, probability=probability)
                for name, probability in zip(question.options, probs, strict=False)
            ]
        )
        combined = (
            f"Tier {self.tier_config.name.value} MC logit-average [{', '.join(kept)}]\n\n"
            + "\n\n---\n\n".join(reasonings)
        )
        return ReasonedPrediction(prediction_value=option_list, reasoning=combined)

    async def _run_forecast_on_numeric(
        self, question: NumericQuestion, research: str
    ) -> ReasonedPrediction[NumericDistribution]:
        upper_message, lower_message = self._create_upper_and_lower_bound_messages(question)
        prompt = clean_indents(
            continuous_prompt(
                kind="numeric",
                question_text=question.question_text,
                background=question.background_info or "",
                resolution=question.resolution_criteria or "",
                fine_print=question.fine_print or "",
                research=research,
                unit=question.unit_of_measure or "",
                lower_message=lower_message,
                upper_message=upper_message,
                conditional_note=self._get_conditional_disclaimer_if_necessary(question),
            )
        )
        return await self._distribution_from_ensemble(question, prompt, kind="numeric")

    async def _run_forecast_on_date(
        self, question: DateQuestion, research: str
    ) -> ReasonedPrediction[NumericDistribution]:
        upper_message, lower_message = self._create_upper_and_lower_bound_messages(question)
        prompt = clean_indents(
            continuous_prompt(
                kind="date",
                question_text=question.question_text,
                background=question.background_info or "",
                resolution=question.resolution_criteria or "",
                fine_print=question.fine_print or "",
                research=research,
                unit="",
                lower_message=lower_message,
                upper_message=upper_message,
                conditional_note=self._get_conditional_disclaimer_if_necessary(question),
            )
        )
        return await self._distribution_from_ensemble(question, prompt, kind="date")

    async def _distribution_from_ensemble(
        self,
        question: NumericQuestion | DateQuestion,
        prompt: str,
        *,
        kind: str,
    ) -> ReasonedPrediction[NumericDistribution]:
        reasonings, labels = await self._ensemble_reasonings(prompt)
        if kind == "date":
            parsing_instructions = clean_indents(
                f"""
                The text given to you is trying to give a forecast distribution for a date question.
                - This text is trying to answer the question: "{question.question_text}".
                {self._create_single_distribution_parsing_message(question)}
                {self._create_resolved_question_parsing_message()}
                - The output is given as dates/times. Format it into a valid datetime parsable string. Assume midnight UTC if no hour is given.
                - If percentiles are not explicitly given, indicate that the answer is not explicitly given in the text.
                """
            )
            output_type = list[DatePercentile]
        else:
            parsing_instructions = clean_indents(
                f"""
                The text given to you is trying to give a forecast distribution for a numeric question.
                - This text is trying to answer the numeric question: "{question.question_text}".
                {self._create_single_distribution_parsing_message(question)}
                {self._create_resolved_question_parsing_message()}
                - The units for the forecast are: {question.unit_of_measure}
                - Turn any values that are in scientific notation into regular numbers.
                - If percentiles are not explicitly given, indicate that the answer is not explicitly given in the text.
                """
            )
            output_type = list[Percentile]

        labs: list[list[tuple[float, float]]] = []
        kept: list[str] = []
        for reasoning, label in zip(reasonings, labels, strict=False):
            try:
                parsed = await structure_output(
                    reasoning,
                    output_type,
                    model=self.get_llm("parser", "llm"),
                    additional_instructions=parsing_instructions,
                    num_validation_samples=self._structure_output_validation_samples,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("%s member %s failed: %s", kind, label, exc)
                continue
            if kind == "date":
                pairs = [(item.percentile, item.value.timestamp()) for item in parsed]
            else:
                pairs = [(item.percentile, float(item.value)) for item in parsed]
            labs.append(pairs)
            kept.append(label)
        if not labs:
            raise RuntimeError(f"No {kind} percentile forecast parsed for {question.page_url}")

        if isinstance(question, DateQuestion):
            lower = question.lower_bound.timestamp()
            upper = question.upper_bound.timestamp()
        else:
            lower = float(question.lower_bound)
            upper = float(question.upper_bound)
        knots = median_pchip_knots(
            labs,
            lower=lower,
            upper=upper,
            open_lower=bool(question.open_lower_bound),
            open_upper=bool(question.open_upper_bound),
            zero_point=question.zero_point,
        )
        prediction = self._cdf_or_sparse(question, knots)
        combined = (
            f"Tier {self.tier_config.name.value} PCHIP pointwise-median CDF "
            f"[{', '.join(kept)}]\n\n" + "\n\n---\n\n".join(reasonings)
        )
        logger.info("Forecasted %s %s via PCHIP (%s)", question.page_url, kind, ", ".join(kept))
        return ReasonedPrediction(prediction_value=prediction, reasoning=combined)

    def _cdf_or_sparse(
        self,
        question: NumericQuestion | DateQuestion,
        knots: list[tuple[float, float]],
    ) -> NumericDistribution:
        def build(pairs: list[tuple[float, float]]) -> NumericDistribution:
            distribution = NumericDistribution.from_question(
                [Percentile(percentile=prob, value=value) for prob, value in pairs],
                question,
            )
            distribution.get_cdf()
            return distribution

        try:
            return build(knots)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Dense PCHIP CDF rejected (%s); using median knots", exc)
            sparse = [
                pair
                for pair in knots
                if pair[0] in {0.1, 0.2, 0.4, 0.5, 0.6, 0.8, 0.9}
            ]
            return build(sparse)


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
    bot.run_mode = run_mode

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
