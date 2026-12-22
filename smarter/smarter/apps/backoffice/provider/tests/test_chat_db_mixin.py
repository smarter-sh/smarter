"""Test :class:`smarter.apps.backoffice.provider.services.text_completion.lib.mixins.ChatDbMixin` directly, with its Celery tasks patched."""

import secrets
import uuid
from unittest.mock import patch

from smarter.apps.backoffice.prompt.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.apps.backoffice.prompt.models import Prompt, PromptHistory
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.mixins import (
    ChatDbMixin,
)
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.messages import user_message

MODULE = "smarter.apps.backoffice.provider.services.text_completion.lib.mixins"


class TestChatDbMixin(TestAccountMixin, TestAccountQueuedTasksMixin, TestPromptQueuedTasksMixin):
    """Test the ChatDbMixin's prompt-backed querysets, provider lookup and record inserts."""

    llmclient: LLMClient
    prompt: Prompt
    provider: Provider

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        patcher = patch("smarter.apps.backoffice.prompt.receivers.create_prompt_history")
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        cls.llmclient = LLMClient.objects.create(
            name=f"test_chat_db_mixin_{cls.hash_suffix}", user_profile=cls.user_profile, deployed=False
        )
        cls.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=cls.user_profile,
            llmclient=cls.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.test.com",
        )
        cls.provider = Provider.objects.create(
            name=f"test_chat_db_mixin_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            base_url="https://api.example.com/v1/",
            is_active=True,
        )

    @classmethod
    def tearDownClass(cls):
        PromptHistory.objects.filter(prompt=cls.prompt).delete()
        cls.prompt.delete()
        cls.llmclient.delete()
        cls.provider.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.tasks = {}
        # the prompt app's tasks, which TestPromptQueuedTasksMixin records.
        self.tasks["create_prompt_tool_call_history"] = self.prompt_tasks["create_prompt_tool_call_history"]
        self.tasks["create_prompt_plugin_usage"] = self.prompt_tasks["create_prompt_plugin_usage"]
        # the account app's task, which TestAccountQueuedTasksMixin records.
        self.tasks["create_charge"] = self.account_tasks["create_charge"]

    def mixin(self, **kwargs) -> ChatDbMixin:
        kwargs.setdefault("user_profile", self.user_profile)
        return ChatDbMixin(**kwargs)

    def test_ready_with_a_prompt(self):
        """The mixin is ready once it has a prompt, and stays ready."""
        mixin = self.mixin(prompt=self.prompt)
        self.assertTrue(mixin.ready)
        self.assertTrue(mixin.ready)
        self.assertEqual(mixin.prompt, self.prompt)

    def test_not_ready_without_a_prompt(self):
        """Without a prompt, the mixin isn't ready and its querysets are empty."""
        mixin = self.mixin()
        self.assertFalse(mixin.ready)
        self.assertFalse(mixin.db_chat_tool_call.exists())
        self.assertFalse(mixin.db_chat_plugin_usage.exists())
        self.assertIsNone(mixin.provider_name)

    def test_prompt_from_the_session_key(self):
        """A session key loads the prompt."""
        mixin = self.mixin(**{SMARTER_CHAT_SESSION_KEY_NAME: self.prompt.session_key})
        assert mixin.prompt is not None
        self.assertEqual(mixin.prompt.pk, self.prompt.pk)

    def test_prompt_setter_rejects_other_types(self):
        """The prompt setter only accepts a Prompt or None."""
        mixin = self.mixin(prompt=self.prompt)
        with self.assertRaises(SmarterValueError):
            mixin.prompt = "not a prompt"  # type: ignore[assignment]
        mixin.prompt = None  # type: ignore[assignment]
        self.assertIsNone(mixin.prompt)

    def test_querysets(self):
        """The prompt's tool calls and plugin usage are queried, and db_refresh() keeps the prompt."""
        mixin = self.mixin(prompt=self.prompt)
        self.assertFalse(mixin.db_chat_tool_call.exists())
        self.assertFalse(mixin.db_chat_plugin_usage.exists())
        mixin.db_refresh()
        self.assertEqual(mixin.prompt, self.prompt)

    def test_message_history(self):
        """The message history comes from the newest prompt history record, and is cached."""
        messages = [user_message("hello")]
        history = PromptHistory.objects.create(prompt=self.prompt, request={}, response={}, messages=messages)
        self.addCleanup(history.delete)
        mixin = self.mixin(prompt=self.prompt)
        self.assertEqual(mixin.db_message_history, messages)
        self.assertIs(mixin.db_message_history, mixin.db_message_history)

    def test_provider_given(self):
        """A provider passed in is used as is."""
        mixin = self.mixin(prompt=self.prompt, provider=self.provider)
        self.assertEqual(mixin.provider, self.provider)
        self.assertEqual(mixin.provider_name, self.provider.name)

    def test_provider_by_name(self):
        """The provider is looked up by name among the active providers the user can read."""
        mixin = self.mixin(prompt=self.prompt, provider_name=self.provider.name)
        self.assertEqual(mixin.provider, self.provider)
        self.assertEqual(mixin.provider_name, self.provider.name)
        missing = self.mixin(prompt=self.prompt, provider_name=f"no_such_provider_{self.hash_suffix}")
        self.assertIsNone(missing.provider)

    def test_insert_tool_call_and_plugin_usage(self):
        """Tool calls and plugin usage are queued as Celery tasks, and skipped without a prompt."""
        mixin = self.mixin(prompt=self.prompt)
        mixin.db_create_chat_tool_call_record(function_name="get_current_weather", function_args={"location": "x"})
        self.tasks["create_prompt_tool_call_history"].delay.assert_called_once()
        mixin.db_create_chat_plugin_usage_record(prompt=self.prompt, input_text="hello")
        self.tasks["create_prompt_plugin_usage"].delay.assert_called_once()

        no_prompt = self.mixin()
        no_prompt.db_create_chat_tool_call_record(function_name="get_current_weather")
        no_prompt.db_create_chat_plugin_usage_record(input_text="hello")
        self.tasks["create_prompt_tool_call_history"].delay.assert_called_once()
        self.tasks["create_prompt_plugin_usage"].delay.assert_called_once()

    def test_insert_charge(self):
        """A charge is queued for each resource locator, plus the user profile and account."""
        mixin = self.mixin(prompt=self.prompt)
        mixin.db_create_charge_record(
            resource_locators=["llmclient:test"],
            charge_type="completion",
            completion_tokens=1,
            prompt_tokens=2,
            total_tokens=3,
        )
        self.assertEqual(self.tasks["create_charge"].delay.call_count, 3)
        charged = [call.kwargs["resource_locator"] for call in self.tasks["create_charge"].delay.call_args_list]
        # it isn't a workbench prompt, so the LLMClient's owner is charged.
        self.assertEqual(charged, ["llmclient:test", self.user_profile.record_locator, self.account.record_locator])

    def test_insert_charge_to_the_prompting_user(self):
        """In the workbench, the person who is prompting is charged, not the LLMClient's owner."""
        mixin = self.mixin(prompt=self.prompt, prompting_user_profile=self.non_admin_user_profile)
        self.assertEqual(mixin.prompting_user_profile, self.non_admin_user_profile)
        self.assertEqual(mixin.billed_user_profile, self.non_admin_user_profile)
        mixin.db_create_charge_record(
            resource_locators=["llmclient:test"],
            charge_type="completion",
            completion_tokens=1,
            prompt_tokens=2,
            total_tokens=3,
        )
        charged = [call.kwargs["resource_locator"] for call in self.tasks["create_charge"].delay.call_args_list]
        expected = [
            "llmclient:test",
            self.non_admin_user_profile.record_locator,
            self.non_admin_user_profile.account.record_locator,
        ]
        self.assertEqual(charged, expected)
        self.assertNotIn(self.user_profile.record_locator, charged)

    def test_prompting_user_profile_setter(self):
        """The workbench user is a UserProfile, or None for any other prompt, which the owner pays for."""
        mixin = self.mixin(prompt=self.prompt)
        self.assertIsNone(mixin.prompting_user_profile)
        self.assertEqual(mixin.billed_user_profile, self.user_profile)
        mixin.prompting_user_profile = self.non_admin_user_profile
        self.assertEqual(mixin.billed_user_profile, self.non_admin_user_profile)
        mixin.prompting_user_profile = None
        self.assertEqual(mixin.billed_user_profile, self.user_profile)
        with self.assertRaises(SmarterValueError):
            mixin.prompting_user_profile = "not a profile"  # type: ignore[assignment]

    def test_insert_charge_to_the_api_key(self):
        """A prompt that a Smarter API key authenticated is charged to the key too, with the user."""
        api_key = SmarterAuthToken(key_id=uuid.uuid4())
        mixin = self.mixin(prompt=self.prompt, smarter_api_key=api_key)
        self.assertEqual(mixin.smarter_api_key, api_key)
        mixin.db_create_charge_record(
            resource_locators=["llmclient:test"],
            charge_type="completion",
            completion_tokens=1,
            prompt_tokens=2,
            total_tokens=3,
        )
        charged = [call.kwargs["resource_locator"] for call in self.tasks["create_charge"].delay.call_args_list]
        self.assertEqual(charged[-1], api_key.record_locator)

    def test_smarter_api_key_setter(self):
        """The prompt's API key is a SmarterAuthToken, or None."""
        mixin = self.mixin(prompt=self.prompt)
        self.assertIsNone(mixin.smarter_api_key)
        api_key = SmarterAuthToken(key_id=uuid.uuid4())
        mixin.smarter_api_key = api_key
        self.assertEqual(mixin.smarter_api_key, api_key)
        mixin.smarter_api_key = None
        self.assertIsNone(mixin.smarter_api_key)
        with self.assertRaises(SmarterValueError):
            mixin.smarter_api_key = "not a key"  # type: ignore[assignment]

    def test_insert_charge_without_the_owner(self):
        """A plugin's or a tool's charge, charge_user=False, is queued for its own resources only."""
        mixin = self.mixin(prompt=self.prompt)
        mixin.db_create_charge_record(
            resource_locators=["pluginmeta:test", "apiconnection:test"],
            charge_type="plugin",
            completion_tokens=1,
            prompt_tokens=2,
            total_tokens=3,
            charge_user=False,
        )
        charged = [call.kwargs["resource_locator"] for call in self.tasks["create_charge"].delay.call_args_list]
        self.assertEqual(charged, ["pluginmeta:test", "apiconnection:test"])

    def test_insert_charge_errors(self):
        """A charge needs resource locators and a prompt."""
        with self.assertRaises(SmarterValueError):
            self.mixin(prompt=self.prompt).db_create_charge_record(
                resource_locators=[], charge_type="completion", completion_tokens=1, prompt_tokens=2, total_tokens=3
            )
        with self.assertRaises(SmarterValueError):
            self.mixin().db_create_charge_record(
                resource_locators=["llmclient:test"],
                charge_type="completion",
                completion_tokens=1,
                prompt_tokens=2,
                total_tokens=3,
            )
        self.tasks["create_charge"].delay.assert_not_called()
