"""Tests of smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache, and the provider methods that use it."""

import datetime
import secrets
from http import HTTPStatus
from typing import Optional
from unittest.mock import MagicMock, patch

from openai.types.chat import ChatCompletion
from pydantic import JsonValue, SecretStr

from smarter.apps.backoffice.llmtool.end_user import EndUser, end_user_context
from smarter.apps.backoffice.llmtool.extension.toolkit import ExtensionToolkit
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer
from smarter.apps.backoffice.llmtool.toolkit_loaders import EXTENSIONS, MCP
from smarter.apps.backoffice.mcpclient.toolkit import MCPToolkit
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.signals import prompt_cache_hit, prompt_cache_stored
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib import prompt_cache
from smarter.apps.backoffice.provider.services.text_completion.lib.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base import (
    caching as provider_module,
)
from smarter.apps.backoffice.visitor.memories import (
    VisitorMemories,
    visitor_memories_context,
)
from smarter.apps.backoffice.visitor.personalization.context import (
    Preference,
    VisitorProfile,
    visitor_profile_context,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientExtensions,
    LLMClientMCPClients,
)
from smarter.common.conf import smarter_settings
from smarter.lib.openai.messages import assistant_message, system_message, user_message
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

from .test_harness_openai import CREATE_PATCH
from .toolkits import toolkit_stand_in

ADA = EndUser(user_id="ada-1815", key="a" * 64)
GRACE = EndUser(user_id="grace-1906", key="b" * 64)


def chat_completion(content: str = "Sunny, 21 degrees.", finish_reason: str = "stop") -> ChatCompletion:
    """Return a ChatCompletion with one message, and its token usage."""
    return ChatCompletion.model_validate(
        {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 0,
            "model": "gpt-test",
            "choices": [
                {"index": 0, "finish_reason": finish_reason, "message": assistant_message(content)},
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }
    )


class TestPromptCache(SmarterTestBase):
    """Test the cache of the LLM's answers to the first message of a conversation."""

    def key(self, message: str = "What's the weather in Paris?", **fields) -> prompt_cache.PromptCacheKey:
        values: SmarterDictType = {
            "llmclient_id": 1,
            "llmclient_updated_at": "2026-10-28T00:00:00+00:00",
            "provider": "openai",
            "model": "gpt-test",
            "temperature": 0.5,
            "max_completion_tokens": 256,
            "message": prompt_cache.message_digest(message),
        }
        values.update(fields)
        return prompt_cache.PromptCacheKey(**values)

    def setUp(self):
        super().setUp()
        # every test uses its own LLMClient id, so that none sees another's cached answers.
        self.llmclient_id = abs(hash(self.id())) % 1_000_000_000

    def test_normalize_message(self):
        """Case, whitespace and trailing punctuation don't change a message."""
        self.assertEqual(
            prompt_cache.normalize_message("  What's the   Weather in PARIS?! "), "what's the weather in paris"
        )
        self.assertEqual(
            prompt_cache.message_digest("What's the weather in Paris?"),
            prompt_cache.message_digest("what's the weather in paris"),
        )
        self.assertNotEqual(
            prompt_cache.message_digest("weather in Paris"), prompt_cache.message_digest("weather in London")
        )
        self.assertEqual(len(prompt_cache.message_digest("hello")), 64)

    def test_a_miss_returns_none(self):
        """A message whose answer is not cached returns None, and stores nothing."""
        key = self.key(llmclient_id=self.llmclient_id)
        self.assertIsNone(prompt_cache.get_cached_prompt_response(key))
        self.assertIsNone(prompt_cache.get_cached_prompt_response(key))

    def test_a_cached_answer_costs_no_tokens(self):
        """A cached answer is returned with zero tokens, and an id that says it was cached."""
        key = self.key(llmclient_id=self.llmclient_id)
        prompt_cache.cache_prompt_response(key, chat_completion())
        cached = prompt_cache.get_cached_prompt_response(
            self.key("what's the weather in paris", llmclient_id=self.llmclient_id)
        )
        self.assertIsNotNone(cached)
        self.assertEqual(cached.choices[0].message.content, "Sunny, 21 degrees.")  # type: ignore[union-attr]
        self.assertEqual(cached.id, f"{prompt_cache.CACHED_RESPONSE_ID_PREFIX}chatcmpl-test")  # type: ignore[union-attr]
        self.assertEqual(cached.usage.total_tokens, 0)  # type: ignore[union-attr]
        self.assertEqual(cached.usage.prompt_tokens, 0)  # type: ignore[union-attr]

    def test_an_answer_without_usage(self):
        """An answer that reports no usage is returned without usage."""
        key = self.key(llmclient_id=self.llmclient_id)
        prompt_cache.cache_prompt_response(key, chat_completion().model_copy(update={"usage": None}))
        self.assertIsNone(prompt_cache.get_cached_prompt_response(key).usage)  # type: ignore[union-attr]

    def test_the_key_includes_everything_that_changes_the_answer(self):
        """Another LLMClient, version of it, model, temperature or message has its own answer."""
        key = self.key(llmclient_id=self.llmclient_id)
        prompt_cache.cache_prompt_response(key, chat_completion())
        for other in (
            self.key(llmclient_id=self.llmclient_id + 1),
            self.key(llmclient_id=self.llmclient_id, llmclient_updated_at="2026-10-29T00:00:00+00:00"),
            self.key(llmclient_id=self.llmclient_id, model="gpt-other"),
            self.key(llmclient_id=self.llmclient_id, temperature=0.9),
            self.key(llmclient_id=self.llmclient_id, user_key=ADA.key),
            self.key("What's the weather in London?", llmclient_id=self.llmclient_id),
        ):
            with self.subTest(other=other):
                self.assertIsNone(prompt_cache.get_cached_prompt_response(other))

    def test_a_newer_answer_replaces_the_cached_one(self):
        """Caching an answer again replaces the cached answer."""
        key = self.key(llmclient_id=self.llmclient_id)
        prompt_cache.cache_prompt_response(key, chat_completion("first"))
        prompt_cache.cache_prompt_response(key, chat_completion("second"))
        self.assertEqual(prompt_cache.get_cached_prompt_response(key).choices[0].message.content, "second")  # type: ignore[union-attr]

    def test_expiration_zero_disables_the_cache(self):
        """With cache_prompt_response_expiration 0, nothing is cached or returned."""
        key = self.key(llmclient_id=self.llmclient_id)
        with patch.object(prompt_cache, "smarter_settings", MagicMock(subsystem_cache_prompt_response_expiration=0)):
            prompt_cache.cache_prompt_response(key, chat_completion())
            self.assertIsNone(prompt_cache.get_cached_prompt_response(key))
        self.assertIsNone(prompt_cache.get_cached_prompt_response(key))

    def test_claim_first_message(self):
        """A conversation's first message is claimed once, so a later message sent before its history is saved is not."""
        self.assertTrue(prompt_cache.claim_first_message(self.llmclient_id))
        self.assertFalse(prompt_cache.claim_first_message(self.llmclient_id))
        self.assertTrue(prompt_cache.claim_first_message(self.llmclient_id + 1))

    def test_prompt_cache_hit(self):
        """PromptCacheHit carries the cached answer."""
        response = chat_completion()
        self.assertIs(prompt_cache.PromptCacheHit(response).response, response)


class TestHandlerPromptCache(TestAccountMixin, TestPromptQueuedTasksMixin):
    """Test that the handler answers a repeated first message from the cache, without calling the LLM."""

    llmclient: LLMClient

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_prompt_cache_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            deployed=False,
            default_model="gpt-test",
        )

    @classmethod
    def tearDownClass(cls):
        Prompt.objects.filter(llmclient=cls.llmclient).delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def prompt(self) -> Prompt:
        """Return a new conversation with the test LLMClient."""
        return Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.test.com",
        )

    def ask(self, prompt: Prompt, message: str) -> SmarterDictType:
        """Send a message in a conversation, and return the handler's response."""
        provider_orm = Provider.objects.filter(name="openai").first()
        if provider_orm is None:
            self.skipTest("the platform's openai Provider does not exist.")
        provider = SmarterHarness(
            provider=provider_orm,
            provider_name="openai",
            base_url="https://api.example.com/v1/",
            api_key=SecretStr("sk-test"),
            default_model="gpt-test",
        )
        provider.prompt = prompt
        data = {"session_key": prompt.session_key, "messages": [user_message(message)]}
        return provider.harness(self.user_profile, prompt, data)  # type: ignore[return-value]

    def test_a_repeated_first_message_is_answered_from_the_cache(self):
        """The second conversation that opens with the same message gets the first one's answer, without the LLM."""
        message = f"What's the weather in Paris, {self.hash_suffix}?"
        with patch(CREATE_PATCH, return_value=chat_completion()) as create:
            first = self.ask(self.prompt(), message)
            second = self.ask(self.prompt(), message.upper())
        self.assertEqual(create.call_count, 1)
        self.assertEqual(first["statusCode"], HTTPStatus.OK)
        self.assertEqual(second["statusCode"], HTTPStatus.OK)
        self.assertIn("Sunny, 21 degrees.", second["body"])
        self.assertIn(prompt_cache.CACHED_RESPONSE_ID_PREFIX, second["body"])

    def test_users_never_share_an_answer_that_may_be_about_them(self):
        """When a tool may know who the user is, two users who open with the same message each get their own answer."""
        message = f"What are my grades, {self.hash_suffix}?"
        answers = [chat_completion(text) for text in ("Anonymous", "Ada has an A.", "Grace has an A+.")]
        with (
            patch.object(LLMClientMCPClients, "mcpclients_for", return_value=[]),
            patch.object(LLMClientExtensions, "extensions_for", return_value=[MagicMock(enabled=False)]),
            patch(CREATE_PATCH, side_effect=answers) as create,
        ):
            for user, expected in (
                (None, "Anonymous"),
                (ADA, "Ada has an A."),
                (GRACE, "Grace has an A+."),
                (ADA, "Ada has an A."),
                (None, "Anonymous"),
            ):
                with self.subTest(user=user), end_user_context(user):
                    self.assertIn(expected, self.ask(self.prompt(), message)["body"])
        self.assertEqual(create.call_count, 3)

    def test_users_share_an_answer_that_is_the_same_for_everyone(self):
        """Without such a tool, everyone shares the cached answer."""
        message = f"What are your opening hours, {self.hash_suffix}?"
        with patch(CREATE_PATCH, return_value=chat_completion()) as create:
            for user in (ADA, GRACE, None):
                with end_user_context(user):
                    self.ask(self.prompt(), message)
        self.assertEqual(create.call_count, 1)

    def test_later_messages_call_the_llm(self):
        """A message that follows another in its conversation is never answered from the cache."""
        message = f"Tell me more, {self.hash_suffix}."
        conversation = self.prompt()
        with patch(CREATE_PATCH, return_value=chat_completion()) as create:
            self.ask(self.prompt(), message)
            self.ask(conversation, "Hello")
            self.ask(conversation, message)
        self.assertEqual(create.call_count, 3)

    def test_an_error_is_not_cached(self):
        """A first message whose LLM call fails is sent to the LLM again."""
        message = f"Will this fail, {self.hash_suffix}?"
        with patch(CREATE_PATCH, side_effect=RuntimeError("the provider is down")) as create:
            self.ask(self.prompt(), message)
            self.ask(self.prompt(), message)
        self.assertEqual(create.call_count, 2)


class TestProviderPromptCache(SmarterTestBase):
    """Test the provider's use of the prompt cache, on a client without its handler state."""

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        # the provider that its api sends requests to.
        self.client._base_url = "https://api.example.com/v1/"
        self.client._api_key = None
        self.client._provider = None
        self.client._provider_name = None
        self.llmclient = MagicMock(pk=abs(hash(self.id())) % 1_000_000_000)
        self.llmclient.updated_at = datetime.datetime(2026, 10, 28, tzinfo=datetime.timezone.utc)
        self.client._prompt = MagicMock(spec=Prompt, llmclient=self.llmclient, pk=self.llmclient.pk)
        self.client.input_text = "What's the weather in Paris?"
        # these tests look up one conversation's first message more than once.
        claim = patch.object(provider_module, "claim_first_message", return_value=True)
        claim.start()
        self.addCleanup(claim.stop)
        self.client.model = "gpt-test"
        self.client.temperature = 0.5
        self.client.max_completion_tokens = 256
        self.client.offered_toolkits = {}
        self.client.offered_functions = {}
        self.client._messages = [
            system_message("You are a test."),
            assistant_message("Welcome!"),
            user_message("What's the weather in Paris?"),
        ]
        patcher = patch.object(SmarterHarness, "provider_name", "openai")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_first_message_cache_key(self):
        """The first message of a conversation has a cache key."""
        key = self.client.first_message_cache_key()
        self.assertEqual(key.llmclient_id, self.llmclient.pk)  # type: ignore[union-attr]
        self.assertEqual(key.provider, "openai")  # type: ignore[union-attr]
        self.assertEqual(key.message, prompt_cache.message_digest("what's the weather in paris"))  # type: ignore[union-attr]

    def test_the_key_names_the_user_only_when_a_tool_may_know_them(self):
        """A plugin that uses the id, an MCPClient that sends it, or any Extension makes the answer the user's own."""
        plugin, other_plugin = MagicMock(uses_end_user=True), MagicMock(uses_end_user=False)
        mcpclient, other_mcpclient = MagicMock(send_user_id=True), MagicMock(send_user_id=False)
        cases = [
            ([], [], [], ""),
            ([other_plugin], [other_mcpclient], [], ""),
            ([other_plugin, plugin], [], [], ADA.key),
            ([], [mcpclient], [], ADA.key),
            ([], [], [MagicMock()], ADA.key),
        ]
        for plugins, mcpclients, extensions, expected in cases:
            self.client.plugins = plugins  # type: ignore[assignment]
            with (
                self.subTest(plugins=plugins, mcpclients=mcpclients, extensions=extensions),
                patch.object(LLMClientMCPClients, "mcpclients_for", return_value=mcpclients),
                patch.object(LLMClientExtensions, "extensions_for", return_value=extensions),
            ):
                with end_user_context(ADA):
                    self.assertEqual(self.client.prompt_cache_user_key(self.llmclient), expected)
                self.assertEqual(self.client.prompt_cache_user_key(self.llmclient), "")

    def test_later_messages_have_no_cache_key(self):
        """A message that follows another in the conversation is never cached."""
        assert self.client._messages is not None
        self.client._messages = self.client._messages + [
            assistant_message("Sunny."),
            user_message("And in London?"),
        ]
        self.assertIsNone(self.client.first_message_cache_key())

    def test_no_cache_key_without_an_llmclient_or_when_disabled(self):
        """Without an LLMClient, a message or the cache, there is no key."""
        with patch.object(provider_module, "smarter_settings", MagicMock(subsystem_cache_prompt_response_expiration=0)):
            self.assertIsNone(self.client.first_message_cache_key())
        self.client._prompt = MagicMock(spec=Prompt, llmclient=None)
        self.assertIsNone(self.client.first_message_cache_key())
        self.client.input_text = ""
        self.assertIsNone(self.client.first_message_cache_key())

    def test_a_profiled_visitor_skips_the_cache(self):
        """The answer to a visitor whose profile has learned something is theirs alone, so it isn't cached."""
        learned = VisitorProfile(
            llmclient_id=1, visitor_id=2, preferences=(Preference(trait="tone", value="warm", likes=1, dislikes=0),)
        )
        with visitor_profile_context(learned):
            self.assertIsNone(self.client.first_message_cache_key())
        with visitor_profile_context(VisitorProfile(llmclient_id=1, visitor_id=2)):
            self.assertIsNotNone(self.client.first_message_cache_key())

    def test_a_remembered_visitor_skips_the_cache(self):
        """The LLM may save a fact from a remembered visitor's first message, or answer it from their facts."""
        with visitor_memories_context(VisitorMemories(visitor_id=2, prompt_id=None, max_memories=50)):
            self.assertIsNone(self.client.first_message_cache_key())

    def test_lookup_and_store(self):
        """A first message's answer is stored, and the next identical first message is a hit, each with its signal."""
        with (
            patch.object(prompt_cache_hit, "send") as hit_sent,
            patch.object(prompt_cache_stored, "send") as stored_sent,
        ):
            self.client.handle_prompt_cache_lookup()
            hit_sent.assert_not_called()
            self.assertTrue(self.client.prompt_cacheable)
            self.client.handle_prompt_cache_store(chat_completion())
            stored_sent.assert_called_once_with(sender=self.client.handle_prompt_cache_store, prompt=self.client.prompt)
            with self.assertRaises(prompt_cache.PromptCacheHit) as hit:
                self.client.handle_prompt_cache_lookup()
            hit_sent.assert_called_once_with(sender=self.client.handle_prompt_cache_lookup, prompt=self.client.prompt)
        self.assertEqual(hit.exception.response.choices[0].message.content, "Sunny, 21 degrees.")

    def test_lookup_of_a_later_message(self):
        """A later message is neither looked up nor cacheable."""
        assert self.client._messages is not None
        self.client._messages = self.client._messages + [user_message("And in London?")]
        self.client.handle_prompt_cache_lookup()
        self.assertFalse(self.client.prompt_cacheable)
        self.assertIsNone(self.client.prompt_cache_key)

    def test_store_skips_uncacheable_and_unfinished_answers(self):
        """An answer is not stored when a tool made the prompt uncacheable, or the LLM did not finish."""
        self.client.handle_prompt_cache_lookup()
        with patch.object(prompt_cache_stored, "send") as stored_sent:
            self.client.handle_prompt_cache_store(chat_completion(finish_reason="length"))
            self.client.handle_prompt_cache_store(None)
            self.client.prompt_cacheable = False
            self.client.handle_prompt_cache_store(chat_completion())
        stored_sent.assert_not_called()
        self.assertIsNone(prompt_cache.get_cached_prompt_response(self.client.prompt_cache_key))  # type: ignore[arg-type]

    def test_tool_call_is_cacheable(self):
        """Cacheable MCP tools, extension tools with cache_ttl and GET plugins keep the answer cacheable."""
        mcp_toolkit = toolkit_stand_in(MCPToolkit)
        self.client.offered_toolkits[MCP] = mcp_toolkit
        mcp_toolkit.functions = {
            "mcp1_read": MagicMock(read_only=True, cacheable=True, mcpclient=MagicMock(cache_ttl=3600)),
            "mcp1_write": MagicMock(read_only=False, cacheable=False, mcpclient=MagicMock(cache_ttl=3600)),
            "mcp2_read": MagicMock(read_only=True, cacheable=True, mcpclient=MagicMock(cache_ttl=0)),
            # a read-only staff-only tool of the platform's MCPServer, which answers for the user who is chatting.
            "mcp3_read": MagicMock(read_only=True, cacheable=False, mcpclient=MagicMock(cache_ttl=3600)),
        }
        extension_toolkit = toolkit_stand_in(ExtensionToolkit)
        self.client.offered_toolkits[EXTENSIONS] = extension_toolkit
        extension_toolkit.functions = {
            "ext_cached": MagicMock(tool=MagicMock(cache_ttl=60)),
            "ext_uncached": MagicMock(tool=MagicMock(cache_ttl=0)),
        }
        get_plugin = MagicMock(plugin_data=MagicMock(method="GET"))
        post_plugin = MagicMock(plugin_data=MagicMock(method="POST"))
        sql_plugin = MagicMock(plugin_data=MagicMock(spec=[]))
        # a FileLibraryPlugin, whose links name the chat session, and whose files are recorded in it.
        file_library_plugin = MagicMock(answer_is_cacheable=False, plugin_data=MagicMock(spec=[]))
        # a plugin's function name starts with the platform's prefix, <platform name>_plugin, which comes from the
        # root domain: smarter_plugin on smarter.sh, example_plugin on CI's example.com.
        plugin_function = f"{smarter_settings.function_calling_identifier_prefix}_1"
        cases: list[tuple[str, JsonValue, Optional[MagicMock], bool]] = [
            ("mcp1_read", "result", None, True),
            ("mcp1_write", "result", None, False),
            ("mcp2_read", "result", None, False),
            ("mcp3_read", "result", None, False),
            ("mcp1_read", "Error: the server is down", None, False),
            ("ext_cached", {"forecast": "sunny"}, None, True),
            ("ext_cached", {"error": "no such city"}, None, False),
            ("ext_uncached", {"forecast": "sunny"}, None, False),
            (plugin_function, "rows", get_plugin, True),
            (plugin_function, "rows", sql_plugin, True),
            (plugin_function, "rows", post_plugin, False),
            (plugin_function, "[files]", file_library_plugin, False),
            (plugin_function, "", get_plugin, False),
            (plugin_function, '{"error": "budget_exceeded"}', get_plugin, False),
            ("unknown", "result", None, False),
        ]
        for function_name, response, plugin, expected in cases:
            with self.subTest(function_name=function_name, response=response):
                result = ToolCallAnswer(output=response, plugin=plugin)
                self.assertEqual(self.client.tool_call_is_cacheable(function_name, result), expected)
