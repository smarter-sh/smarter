"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.context_overflow`."""

from unittest import TestCase

from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.context_overflow import (
    ContextOverflow,
    context_overflow_of,
    window_in,
)


class TestContextOverflow(TestCase):
    """Each vendor's words for a request that is too long are recognized, with the window when they name it."""

    def test_openai(self):
        message = (
            "This model's maximum context length is 128000 tokens. However, your messages resulted in 131072 tokens. "
            "Please reduce the length of the messages."
        )
        self.assertEqual(context_overflow_of(400, message, "context_length_exceeded"), ContextOverflow(128_000))

    def test_openai_code_alone(self):
        self.assertEqual(context_overflow_of(400, "too long", "context_length_exceeded"), ContextOverflow(None))

    def test_anthropic(self):
        message = "prompt is too long: 214523 tokens > 200000 maximum"
        self.assertEqual(context_overflow_of(400, message), ContextOverflow(200_000))

    def test_anthropic_with_max_tokens(self):
        message = "input length and `max_tokens` exceed context limit: 188240 + 21333 > 200000, decrease input length"
        self.assertEqual(context_overflow_of(400, message), ContextOverflow(200_000))

    def test_gemini(self):
        message = "The input token count (1210000) exceeds the maximum number of tokens allowed (1048576)."
        self.assertEqual(context_overflow_of(400, message), ContextOverflow(1_048_576))

    def test_a_window_with_separators(self):
        self.assertEqual(window_in("maximum context length is 200,000 tokens"), 200_000)

    def test_a_phrase_without_a_window(self):
        self.assertEqual(context_overflow_of(413, "Input is too long for requested model."), ContextOverflow(None))

    def test_other_errors(self):
        self.assertIsNone(context_overflow_of(400, "temperature is not supported"))
        self.assertIsNone(context_overflow_of(429, "Request too large for gpt-5: tokens per min limit"))
        self.assertIsNone(context_overflow_of(500, "maximum context length is 8192 tokens"))
        self.assertIsNone(window_in("context window is 0"))
