"""Zero-cost MiniBench mode for Peter's existing prize-eligible bot.

The original frontier ensemble remains untouched. Every LLM request in this
entry point must go to the OpenRouter *free-only* router with a zero maximum
price and no paid tools. We use the existing Daily evidence retrieval as local
research, never paid web search, and never the owner's own forecast odds.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
import urllib.request

# Avoid an unnecessary model-price map download on import; the provider's
# free router and max_price constraint, not this table, enforce the price.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

from bot_helpers import print_startup_banner
from main import FallTemplateBot2026
from singularity_bot import SingularityDailyBot
from forecasting_tools import ForecastReport, GeneralLlm, MetaculusClient, MetaculusQuestion

logger = logging.getLogger(__name__)
EXPECTED_BOT_ID = 315906  # public profile of peterxingbot; never a human account
FREE_MODEL = "openrouter/openrouter/free"
ZERO_PRICE = {"prompt": 0, "completion": 0, "request": 0, "image": 0}


class FreeOnlyLlm(GeneralLlm):
    """Fail closed before every transport call if the model or route changes."""

    def __init__(self, *, max_tokens: int = 8192):
        super().__init__(
            model=FREE_MODEL,
            temperature=None,
            timeout=150,
            allowed_tries=1,
            max_tokens=max_tokens,
            populate_citations=False,
            extra_body={"provider": {"max_price": ZERO_PRICE.copy()}},
        )

    async def _call_litellm(self, prompt):
        kwargs = self.litellm_kwargs
        allowable = {"model", "max_tokens", "temperature", "timeout", "extra_body"}
        if (
            self.model != FREE_MODEL
            or kwargs.get("model") != FREE_MODEL
            or self.responses_api
            or not set(kwargs).issubset(allowable)
            or kwargs.get("extra_body") != {"provider": {"max_price": ZERO_PRICE}}
        ):
            raise RuntimeError("Free-only transport blocked an unapproved route or tool")
        response = await super()._call_litellm(prompt)
        # The SDK falls back to reasoning_content when message.content is
        # absent. A reasoning-only or truncated result is not a final answer.
        # Never feed it into the parser or publish it as a forecast.
        choices = response.choices
        if not choices or getattr(choices[0], "finish_reason", None) == "length":
            raise RuntimeError("Free model did not complete a final answer")
        content = getattr(getattr(choices[0], "message", None), "content", None)
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("Free model returned no final answer")
        return response


class FreeMiniBenchBot(SingularityDailyBot):
    """Same calibration and publication machinery, with no paid LLM routes."""

    _structure_output_validation_samples = 1

    @classmethod
    def _llm_config_defaults(cls):
        return {
            "default": FreeOnlyLlm(),
            "parser": FreeOnlyLlm(),
            "summarizer": FreeOnlyLlm(),
            "researcher": "no_research",
        }

    def __init__(self, *, metaculus_client, publish: bool):
        # Skip the paid-ensemble constructor but reuse the original forecast,
        # parsing and aggregation implementations. No arbitrary LLM overrides.
        FallTemplateBot2026.__init__(
            self,
            metaculus_client=metaculus_client,
            research_reports_per_question=1,
            predictions_per_research_report=1,
            enable_summarize_research=False,
            use_research_summary_to_forecast=False,
            publish_reports_to_metaculus=publish,
            skip_previously_forecasted_questions=True,
            folder_to_save_reports_to=None,
            extra_metadata_in_explanation=True,
            required_successful_predictions=1.0,
        )
        self._forecasters = [self.get_llm("default", "llm")]
        self._slots = {}

    async def run_research(self, question: MetaculusQuestion) -> str:
        # No external LLM search. Archive retrieval uses public, source-linked
        # records only and excludes Peter's own forecasts (existing tests).
        note = (
            "No current web-search service was used. Rely on the question's "
            "background and resolution criteria, reference classes, and any "
            "dated public evidence below. Do not invent recent events or sources. "
            "Treat missing evidence as uncertainty, not proof."
        )
        try:
            evidence = await asyncio.to_thread(
                self._daily_evidence().research_for,
                question.question_text or "",
                question.resolution_criteria or "",
            )
        except Exception:
            logger.warning("Public evidence unavailable; proceeding with uncertainty.")
            evidence = ""
        return f"{note}\n\n{evidence}" if evidence else note

    def _fallback_researcher(self):
        return None


def require_bot_identity(client: MetaculusClient) -> None:
    # A human token or another bot token must never be used to submit entries.
    if client.get_current_user_id() != EXPECTED_BOT_ID:
        raise RuntimeError("Configured Metaculus token is not for peterxingbot; no forecasts made")


def configure_private_logging() -> None:
    # The upstream template and SDK include complete open-question reasoning,
    # predictions and raw prompts in public workflow logs. Only publish the
    # aggregate result below and the API's explicit prediction/comment receipts.
    # Other modes and the paid ensemble are unaffected.
    logging.basicConfig(level=logging.WARNING)
    for name in ("main", "singularity_bot", "forecasting_tools", "litellm", "LiteLLM"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)
    client_logger = logging.getLogger("forecasting_tools.helpers.metaculus_client")
    client_logger.setLevel(logging.INFO)
    client_logger.addFilter(_ReceiptLogFilter())


class _ReceiptLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return bool(re.fullmatch(
            r"(?:Returning \d+ questions matching the Metaculus API filter|"
            r"Posted (?:prediction on question|comment on post) \d+)",
            record.getMessage(),
        ))


def summarize_free_reports(reports, *, publish: bool) -> int:
    valid = [r for r in reports if isinstance(r, ForecastReport)]
    failed = len(reports) - len(valid)
    total_cost = sum(r.price_estimate or 0 for r in valid)
    print(f"Total cost estimated: ${total_cost:.5f}")
    if not reports:
        print("No new questions to forecast on this run.")
    else:
        print(f"Forecast reports: {len(valid)} succeeded, {failed} failed; publish={publish}")
    return int(failed > 0 or total_cost > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Free-only MiniBench forecasting")
    parser.add_argument("--mode", choices=("minibench", "test_questions"), default="minibench")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--preflight", action="store_true", help="Check credentials without inference or forecasts")
    args = parser.parse_args()
    # Do not use dry-run on live questions. The organizer forbids using
    # previews of live tournament questions for bot changes.
    if args.mode == "minibench" and args.dry_run:
        parser.error("Dry-run is allowed only in the unscored testing area")
    if not os.getenv("OPENROUTER_API_KEY") or not os.getenv("METACULUS_TOKEN"):
        print("::warning::Missing required bot credentials; no API calls or submissions made")
        return 1
    # The only supported site is the official SDK's MiniBench; do not inherit
    # user-provided tournament overrides from the frontier configuration.
    client = MetaculusClient()
    require_bot_identity(client)
    if args.preflight:
        # This account metadata endpoint is read-only; never log key or data.
        req = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={
            "Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}",
            "Accept": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                if response.status != 200:
                    raise RuntimeError("OpenRouter credentials could not be verified")
        except Exception:
            print("::error::OpenRouter key verification failed; no inference was attempted")
            return 1
        print("Confirmed peterxingbot identity and OpenRouter authentication; no LLM or forecasts called")
        return 0
    target = "minibench" if args.mode == "minibench" else "bot-testing-area"
    publish = not args.dry_run
    print_startup_banner(args.mode, will_publish=publish)
    bot = FreeMiniBenchBot(metaculus_client=client, publish=publish)
    if args.mode == "test_questions":
        bot.skip_previously_forecasted_questions = False
    reports = asyncio.run(bot.forecast_on_tournament(target, return_exceptions=True))
    return summarize_free_reports(reports, publish=publish)


if __name__ == "__main__":
    configure_private_logging()
    try:
        raise SystemExit(main())
    except Exception as exc:
        # Do not print exception payloads containing live forecast text.
        print(f"Free bot failed: {type(exc).__name__}")
        raise SystemExit(1) from None
