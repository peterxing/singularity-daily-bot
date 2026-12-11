"""
The Singularity Daily's forecasting bot for Metaculus's FutureEval tournaments (the $50k seasonal Bot Tournament and the
bi-weekly $1k MiniBench), built on Metaculus's template bot (main.py, left unchanged so upstream updates merge cleanly).

What it adds to the template:
- An ensemble: by default three Claude Opus 5.5 forecasts and one GPT-6.2 Sol forecast per question, all with high
  reasoning, through OpenRouter (Metaculus's donated credits cover OpenAI, Anthropic and Google). Anthropic's Opus models
  lead FutureEval's model leaderboard (Dec 2026), so they carry three of the four votes. Binary forecasts are the plain mean,
  clamped to 3-97%.
- Research: AskNews when its keys are set (free for registered bot makers), otherwise GPT-6.2 Sol with OpenRouter's native
  web search; if AskNews fails, the online model is tried before the question is skipped (it's retried next run).
  Then the stories The Singularity Daily and The Transhuman Daily have verified, and the public prediction-market prices the
  Daily tracks, when they bear on the question (daily_evidence.py). Never Peter Xing's own forecasts: FutureEval's rules
  say a bot's forecast must not be influenced by its owner's.
- Binary questions: the forecaster writes a reference-class base rate before it reads the research, so recent news isn't
  counted twice.
- A credit reserve: a run is skipped when the OpenRouter key is nearly empty, so a burst of questions can't leave
  forecasts half-made.

Run it like main.py:
    uv run python singularity_bot.py --mode test_questions            # the unscored bot testing area
    uv run python singularity_bot.py --mode tournament                # the seasonal tournament and MiniBench
    uv run python singularity_bot.py --mode test_questions --dry-run  # forecast without publishing
Settings are environment variables; see bot_settings.py.
"""
from __future__ import annotations

import argparse
import asyncio
import contextvars
import logging
import os
import sys
from datetime import datetime
from typing import Literal

import bot_settings as settings
from bot_helpers import check_environment, print_run_summary_banner, print_startup_banner
from daily_evidence import DailyEvidence

# Importing main silences noisy dependencies and loads .env before forecasting_tools is used.
from main import FallTemplateBot2026  # noqa: E402  (must come after the helpers above)

from forecasting_tools import (  # noqa: E402
    BinaryQuestion,
    GeneralLlm,
    MetaculusClient,
    MetaculusQuestion,
    ReasonedPrediction,
    clean_indents,
)

logger = logging.getLogger(__name__)

# The forecaster assigned to the prediction currently being made (each prediction runs in its own task)
_FORECASTER: contextvars.ContextVar[GeneralLlm | None] = contextvars.ContextVar("forecaster", default=None)


def make_llm(model: str, role: Literal["forecaster", "researcher", "helper"]) -> GeneralLlm:
    if role == "forecaster":
        kwargs: dict = {
            "temperature": None,
            "timeout": 600,
            "allowed_tries": 3,
            "max_tokens": settings.env_int("BOT_MAX_TOKENS", 16000),
        }
        effort = settings.env("BOT_REASONING_EFFORT", "high").lower()
        if effort in ("low", "medium", "high"):
            if model.startswith("openrouter/"):
                kwargs["extra_body"] = {"reasoning": {"effort": effort}}
            else:
                kwargs["reasoning_effort"] = effort
        return GeneralLlm(model=model, **kwargs)
    if role == "researcher":
        return GeneralLlm(model=model, temperature=None, timeout=300, allowed_tries=2, max_tokens=8000)
    return GeneralLlm(model=model, temperature=0.3, timeout=120, allowed_tries=3)


def _asknews_configured() -> bool:
    return bool(
        (os.getenv("ASKNEWS_CLIENT_ID") and os.getenv("ASKNEWS_SECRET")) or os.getenv("ASKNEWS_API_KEY")
    )


class SingularityDailyBot(FallTemplateBot2026):
    _evidence: DailyEvidence | None = None

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._forecasters = [make_llm(m, "forecaster") for m in settings.forecasters()]
        self._slots: dict[object, int] = {}

    @classmethod
    def _llm_config_defaults(cls) -> dict[str, str | GeneralLlm | None]:
        defaults = dict(super()._llm_config_defaults())
        models = settings.forecasters()
        defaults["default"] = make_llm(models[0], "forecaster")
        if _asknews_configured():
            defaults["researcher"] = "asknews/news-summaries"
        elif os.getenv("OPENROUTER_API_KEY"):
            defaults["researcher"] = make_llm(settings.env("BOT_RESEARCHER", settings.DEFAULT_RESEARCHER), "researcher")
        if os.getenv("OPENROUTER_API_KEY"):
            defaults["parser"] = make_llm(settings.env("BOT_PARSER", settings.DEFAULT_PARSER), "helper")
            defaults["summarizer"] = make_llm(settings.env("BOT_SUMMARIZER", settings.DEFAULT_SUMMARIZER), "helper")
        return defaults

    # ------------------------------------------------------------------ the ensemble
    def _next_forecaster(self, question: MetaculusQuestion) -> GeneralLlm:
        key = getattr(question, "id_of_question", None) or getattr(question, "page_url", None) or id(question)
        i = self._slots.get(key, 0)
        self._slots[key] = i + 1
        return self._forecasters[i % len(self._forecasters)]

    async def _make_prediction(self, question: MetaculusQuestion, research: str):
        token = _FORECASTER.set(self._next_forecaster(question))
        try:
            return await super()._make_prediction(question, research)
        finally:
            _FORECASTER.reset(token)

    def get_llm(self, purpose: str = "default", guarantee_type=None):  # type: ignore[override]
        if purpose == "default":
            llm = _FORECASTER.get()
            if llm is not None:
                return llm.model if guarantee_type == "string_name" else llm
        return super().get_llm(purpose, guarantee_type)

    async def _aggregate_predictions(self, predictions, question: MetaculusQuestion):
        if isinstance(question, BinaryQuestion):
            floor, ceiling = settings.binary_floor_and_ceiling()
            return settings.aggregate_binary([float(p) for p in predictions], floor, ceiling)
        return await super()._aggregate_predictions(predictions, question)

    # ------------------------------------------------------------------ research
    @classmethod
    def _daily_evidence(cls) -> DailyEvidence:
        if cls._evidence is None:
            cls._evidence = DailyEvidence()
        return cls._evidence

    async def run_research(self, question: MetaculusQuestion) -> str:
        try:
            research = await super().run_research(question)
        except Exception as first_error:
            fallback = self._fallback_researcher()
            if fallback is None:
                raise
            logger.warning(f"Research failed for {question.page_url} ({first_error}); trying {fallback.model}")
            research = await fallback.invoke(self._get_research_prompt(question, fallback))
        if settings.daily_evidence_enabled():
            try:
                extra = await asyncio.to_thread(
                    self._daily_evidence().research_for,
                    question.question_text or "",
                    question.resolution_criteria or "",
                )
            except Exception as e:  # the shows' archive is a bonus, never a reason to miss a question
                logger.warning(f"Daily evidence skipped for {question.page_url}: {e}")
                extra = ""
            if extra:
                logger.info(f"Daily evidence for {question.page_url}:\n{extra}")
                research = f"{research}\n\n{extra}" if research else extra
        return research

    def _fallback_researcher(self) -> GeneralLlm | None:
        """The online model, when AskNews was the researcher and failed (if the online model fails, there's no other)."""
        if not os.getenv("OPENROUTER_API_KEY"):
            return None
        current = self.get_llm("researcher")
        if isinstance(current, GeneralLlm):
            return None  # the online model itself failed; AskNews is a searcher, not an LLM, so there's no LLM fallback
        return make_llm(settings.env("BOT_RESEARCHER", settings.DEFAULT_RESEARCHER), "researcher")

    # ------------------------------------------------------------------ binary questions: base rate first
    async def _run_forecast_on_binary(self, question: BinaryQuestion, research: str) -> ReasonedPrediction[float]:
        prompt = clean_indents(
            f"""
            You are a professional forecaster.

            The question you are forecasting:
            {question.question_text}

            Question background:
            {question.background_info}

            This question's outcome will be determined by the specific criteria below. These criteria have not yet been satisfied:
            {question.resolution_criteria}

            {question.fine_print}

            Today is {datetime.now().strftime("%Y-%m-%d")}.

            Step 1. Before you read the research below, write down a reference class for this question and its base rate:
            how often do events like this one happen in a window this long? Call it P0.

            Your research assistants found:
            {research}

            Step 2. Now use the research. Write:
            (a) The time left until the outcome to the question is known.
            (b) The status quo outcome if nothing changed.
            (c) The strongest evidence for Yes and for No, and how far each should move you from P0. P0 already reflects how
                often things like this happen, so don't count the same news twice.
            (d) A brief description of a scenario that results in a No outcome.
            (e) A brief description of a scenario that results in a Yes outcome.

            You write your rationale remembering that good forecasters put extra weight on the status quo outcome since the
            world changes slowly most of the time, and that they avoid extreme probabilities unless the outcome is all but
            settled.
            {self._get_conditional_disclaimer_if_necessary(question)}

            The last thing you write is your final answer as: "Probability: ZZ%", 0-100
            """
        )
        return await self._binary_prompt_to_forecast(question, prompt)


def _tournament(value: str, default):
    value = (value or "").strip()
    if not value:
        return default
    return int(value) if value.isdigit() else value


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description="Run The Singularity Daily's forecasting bot")
    parser.add_argument(
        "--mode",
        choices=["tournament", "metaculus_cup", "test_questions"],
        default="tournament",
        help="What to forecast on (default: tournament, i.e. the seasonal FutureEval tournament and MiniBench)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Forecast without publishing. Use only on the bot testing area or closed questions: previewing forecasts on "
        "open tournament questions and changing the bot because of them breaks FutureEval's no-human-in-the-loop rule.",
    )
    args = parser.parse_args()

    check_environment(strict=True)
    remaining = settings.openrouter_credit_remaining(os.getenv("OPENROUTER_API_KEY", ""))
    reserve = settings.env_float("BOT_CREDIT_RESERVE", 3.0)
    if remaining is not None:
        print(f"💳  OpenRouter credit left: ${remaining:.2f}")
        settings.github_output("credit_remaining", f"{remaining:.2f}")
        if remaining < reserve:
            print(
                f"::warning::OpenRouter credit is ${remaining:.2f}, below the ${reserve:.2f} reserve, so this run is skipped "
                "and no forecast is left half-made. Add credits (or apply again on Metaculus's form) to resume."
            )
            settings.github_output("low_credit", "true")
            return 0

    publish = not args.dry_run
    print_startup_banner(args.mode, will_publish=publish)
    models = settings.forecasters()
    print(f"🧠  Forecasters: {', '.join(models)}")
    bot = SingularityDailyBot(
        research_reports_per_question=1,
        predictions_per_research_report=len(models),
        use_research_summary_to_forecast=False,
        publish_reports_to_metaculus=publish,
        folder_to_save_reports_to=None,
        skip_previously_forecasted_questions=True,
        extra_metadata_in_explanation=True,
    )

    client = MetaculusClient()
    seasonal = _tournament(settings.env("TOURNAMENT_ID"), client.CURRENT_AI_COMPETITION_ID)
    minibench = _tournament(settings.env("MINIBENCH_ID"), client.CURRENT_MINIBENCH_ID)
    if args.mode == "tournament":
        reports = asyncio.run(bot.forecast_on_tournament(seasonal, return_exceptions=True))
        reports += asyncio.run(bot.forecast_on_tournament(minibench, return_exceptions=True))
        url = f"https://www.metaculus.com/tournament/{seasonal}/"
    elif args.mode == "metaculus_cup":
        bot.skip_previously_forecasted_questions = False
        cup = client.CURRENT_METACULUS_CUP_ID
        reports = asyncio.run(bot.forecast_on_tournament(cup, return_exceptions=True))
        url = f"https://www.metaculus.com/tournament/{cup}/"
    else:
        bot.skip_previously_forecasted_questions = False
        reports = asyncio.run(bot.forecast_on_tournament("bot-testing-area", return_exceptions=True))
        url = "https://www.metaculus.com/tournament/bot-testing-area/"

    bot.log_report_summary(reports)
    print_run_summary_banner(reports, will_publish=publish, tournament_url=url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
