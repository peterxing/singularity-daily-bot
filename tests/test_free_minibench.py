import importlib.util
import os
import unittest
from unittest import mock

HAS_FRAMEWORK = importlib.util.find_spec("forecasting_tools") is not None


@unittest.skipUnless(HAS_FRAMEWORK, "requires locked dependencies")
class TestFreeMiniBench(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {
            "METACULUS_TOKEN": "fake-token", "OPENROUTER_API_KEY": "fake-key",
            # Even if paid settings exist, the free entry point ignores them.
            "BOT_FORECASTERS": "openrouter/anthropic/claude-opus-5.5*5",
            "BOT_RESEARCHER": "openrouter/openai/gpt-6.2-sol:online",
            "BOT_PARSER": "openai/gpt-4o",
            "ASKNEWS_API_KEY": "fake-paid-search-key",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_all_llm_roles_are_free(self):
        import free_minibench as free
        bot = free.FreeMiniBenchBot(metaculus_client=mock.Mock(), publish=False)
        self.assertEqual(bot.get_llm("researcher"), "no_research")
        for llm in [*bot._forecasters, bot.get_llm("parser"), bot.get_llm("summarizer")]:
            self.assertIsInstance(llm, free.FreeOnlyLlm)
            self.assertEqual(llm.model, free.FREE_MODEL)
            self.assertEqual(llm.litellm_kwargs["extra_body"]["provider"]["max_price"], free.ZERO_PRICE)
        self.assertIsNone(bot._fallback_researcher())
        self.assertFalse(bot.publish_reports_to_metaculus)

    async def test_transport_rejects_paid_or_plugin_route(self):
        import free_minibench as free
        for bad in ({"model": "openrouter/openai/gpt-4o"}, {"extra_body": {"plugins": [{"id": "web"}]}}, {"fallbacks": ["openai/gpt-4o"]}):
            llm = free.FreeOnlyLlm()
            llm.litellm_kwargs.update(bad)
            with mock.patch.object(free.GeneralLlm, "_call_litellm", new_callable=mock.AsyncMock) as request:
                with self.assertRaises(RuntimeError):
                    await llm._call_litellm("test")
                request.assert_not_called()

    async def test_free_transport_passes_zero_price(self):
        import free_minibench as free
        llm = free.FreeOnlyLlm()
        with mock.patch.object(free.GeneralLlm, "_call_litellm", new_callable=mock.AsyncMock) as request:
            await llm._call_litellm("test")
            request.assert_awaited_once_with("test")

    async def test_sdk_sends_only_free_model_and_no_paid_tools(self):
        import free_minibench as free
        from forecasting_tools.ai_models import general_llm
        from litellm.types.utils import ModelResponse

        llm = free.FreeOnlyLlm()
        with mock.patch.object(general_llm, "acompletion", new_callable=mock.AsyncMock) as request:
            request.return_value = ModelResponse()
            await llm._call_litellm("Test question")
            sent = request.await_args.kwargs
            self.assertEqual(sent["model"], free.FREE_MODEL)
            self.assertEqual(sent["extra_body"], {"provider": {"max_price": free.ZERO_PRICE}})
            self.assertNotIn("plugins", sent)
            self.assertNotIn("fallbacks", sent)

    def test_wrong_identity_fails_closed(self):
        import free_minibench as free
        client = mock.Mock()
        client.get_current_user_id.return_value = 123
        with self.assertRaises(RuntimeError):
            free.require_bot_identity(client)
        client.get_current_user_id.return_value = free.EXPECTED_BOT_ID
        free.require_bot_identity(client)

    async def test_research_does_not_call_any_llm_or_search(self):
        import free_minibench as free
        bot = free.FreeMiniBenchBot(metaculus_client=mock.Mock(), publish=False)
        question = mock.Mock(question_text="Example", resolution_criteria="Example criteria")
        with mock.patch.object(bot, "_daily_evidence") as daily:
            daily.return_value.research_for.return_value = "Evidence from public archive."
            with mock.patch.object(free.FreeOnlyLlm, "invoke", side_effect=AssertionError("no inference during research")):
                result = await bot.run_research(question)
            self.assertIn("Evidence from public archive.", result)
            self.assertIn("No current web-search service was used", result)


if __name__ == "__main__":
    unittest.main()
