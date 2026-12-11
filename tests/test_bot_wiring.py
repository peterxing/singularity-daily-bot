"""Checks that the bot's wiring works with the real forecasting-tools (skipped where it isn't installed; CI installs it)."""
import importlib.util
import os
import types
import unittest
from unittest import mock

HAS_FRAMEWORK = importlib.util.find_spec("forecasting_tools") is not None

ENV = {
    "METACULUS_TOKEN": "test-token",
    "OPENROUTER_API_KEY": "sk-or-test",
    "ASKNEWS_CLIENT_ID": "",
    "ASKNEWS_SECRET": "",
    "ASKNEWS_API_KEY": "",
    "BOT_FORECASTERS": "",
}


@unittest.skipUnless(HAS_FRAMEWORK, "forecasting-tools isn't installed (uv sync installs it)")
class TestWiring(unittest.TestCase):
    def make_bot(self, **env):
        import singularity_bot as sb

        with mock.patch.dict(os.environ, {**ENV, **env}):
            return sb, sb.SingularityDailyBot(
                predictions_per_research_report=4,
                publish_reports_to_metaculus=False,
                skip_previously_forecasted_questions=True,
            )

    def test_models_and_researcher_without_asknews(self):
        sb, bot = self.make_bot()
        self.assertEqual(
            ["openrouter/anthropic/claude-opus-5.5"] * 3 + ["openrouter/openai/gpt-6.2-sol"],
            [llm.model for llm in bot._forecasters],
        )
        self.assertEqual("openrouter/openai/gpt-6.2-sol:online", bot.get_llm("researcher", "llm").model)
        self.assertEqual("openrouter/anthropic/claude-haiku-5.5", bot.get_llm("parser", "llm").model)
        self.assertEqual({"reasoning": {"effort": "high"}}, bot._forecasters[0].litellm_kwargs["extra_body"])
        self.assertEqual(16000, bot._forecasters[0].litellm_kwargs["max_tokens"])

    def test_asknews_is_the_researcher_when_configured(self):
        asknews = {"ASKNEWS_CLIENT_ID": "id", "ASKNEWS_SECRET": "secret"}
        sb, bot = self.make_bot(**asknews)
        self.assertEqual("asknews/news-summaries", bot.get_llm("researcher"))
        with mock.patch.dict(os.environ, {**ENV, **asknews}):
            self.assertEqual("openrouter/openai/gpt-6.2-sol:online", bot._fallback_researcher().model)

    def test_each_question_gets_the_whole_ensemble(self):
        sb, bot = self.make_bot()
        q1 = types.SimpleNamespace(id_of_question=1, page_url="q1")
        q2 = types.SimpleNamespace(id_of_question=2, page_url="q2")
        first = [bot._next_forecaster(q1).model for _ in range(4)]
        bot._next_forecaster(q2)
        self.assertEqual([llm.model for llm in bot._forecasters], first)
        self.assertEqual(bot._forecasters[1].model, bot._next_forecaster(q2).model)

    def test_default_llm_follows_the_assigned_forecaster(self):
        sb, bot = self.make_bot()
        gpt = bot._forecasters[3]
        token = sb._FORECASTER.set(gpt)
        try:
            self.assertIs(gpt, bot.get_llm("default", "llm"))
            self.assertEqual(gpt.model, bot.get_llm("default", "string_name"))
        finally:
            sb._FORECASTER.reset(token)
        self.assertEqual(bot._forecasters[0].model, bot.get_llm("default", "llm").model)


if __name__ == "__main__":
    unittest.main()
