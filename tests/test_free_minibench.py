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
            request.return_value = mock.Mock(choices=[mock.Mock(finish_reason="stop", message=mock.Mock(content="final"))])
            await llm._call_litellm("test")
            request.assert_awaited_once_with("test")

    async def test_sdk_sends_only_free_model_and_no_paid_tools(self):
        import free_minibench as free
        from forecasting_tools.ai_models import general_llm
        from litellm.types.utils import ModelResponse, Choices, Message

        llm = free.FreeOnlyLlm()
        with mock.patch.object(general_llm, "acompletion", new_callable=mock.AsyncMock) as request:
            request.return_value = ModelResponse(choices=[Choices(index=0, finish_reason="stop", message=Message(content="final"))])
            await llm._call_litellm("Test question")
            sent = request.await_args.kwargs
            self.assertEqual(sent["model"], free.FREE_MODEL)
            self.assertEqual(sent["extra_body"], {"provider": {"max_price": free.ZERO_PRICE}})
            self.assertNotIn("plugins", sent)
            self.assertNotIn("fallbacks", sent)

    async def test_reasoning_only_and_truncated_responses_fail_closed(self):
        import free_minibench as free
        from litellm.types.utils import ModelResponse, Choices, Message
        llm = free.FreeOnlyLlm()
        for content, finish in ((None, "stop"), ("", "stop"), ("partial", "length")):
            response = ModelResponse(choices=[Choices(index=0, finish_reason=finish,
                                     message=Message(content=content, reasoning_content="draft thinking"))])
            with mock.patch.object(free.GeneralLlm, "_call_litellm", new_callable=mock.AsyncMock, return_value=response):
                with self.assertRaisesRegex(RuntimeError, "final answer"):
                    await llm._call_litellm("synthetic format fixture")

    async def test_completed_json_response_passes_without_rewriting(self):
        import free_minibench as free
        from litellm.types.utils import ModelResponse, Choices, Message
        llm = free.FreeOnlyLlm()
        response = ModelResponse(choices=[Choices(index=0, finish_reason="stop",
                                 message=Message(content='[{"percentile":0.5,"value":17}]'))])
        with mock.patch.object(free.GeneralLlm, "_call_litellm", new_callable=mock.AsyncMock, return_value=response):
            self.assertIs(await llm._call_litellm("synthetic format fixture"), response)
        self.assertEqual(llm.litellm_kwargs["max_tokens"], 8192)

    def test_aggregate_failures_do_not_print_raw_payloads(self):
        import free_minibench as free
        from contextlib import redirect_stdout
        from io import StringIO
        buf = StringIO()
        with redirect_stdout(buf):
            status = free.summarize_free_reports([ValueError("private prompt data")], publish=True)
        self.assertEqual(status, 1)
        self.assertIn("0 succeeded, 1 failed", buf.getvalue())
        self.assertNotIn("private prompt data", buf.getvalue())

    def test_receipt_log_filter_drops_nonreceipt_payload(self):
        import free_minibench as free
        import logging
        filt = free._ReceiptLogFilter()
        for message in ("Returning 4 questions matching the Metaculus API filter",
                        "Posted prediction on question 1", "Posted comment on post 1"):
            self.assertTrue(filt.filter(logging.LogRecord("client", logging.INFO, "", 1, message, (), None)))
        for message in ("Posted prediction on question 1; private details", "invalid response: private draft"):
            self.assertFalse(filt.filter(logging.LogRecord("client", logging.INFO, "", 1, message, (), None)))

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
