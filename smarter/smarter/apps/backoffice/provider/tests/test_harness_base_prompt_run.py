"""Test :class:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.prompt_run.PromptRunState`."""

import secrets
import uuid

from smarter.apps.backoffice.prompt.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.apps.backoffice.prompt.models import Prompt, PromptMessage
from smarter.apps.backoffice.prompt.tests.thread_rows import store_thread
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.prompt_run import (
    PromptRunState,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.messages import user_message


class TestPromptRunState(TestAccountMixin):
    """Test the prompt run's state: its prompt, saved thread, who prompts and pays, and its Provider."""

    llmclient: LLMClient
    prompt: Prompt
    provider: Provider

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_prompt_run_{cls.hash_suffix}", user_profile=cls.user_profile, deployed=False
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
            name=f"test_prompt_run_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            base_url="https://api.example.com/v1/",
            is_active=True,
        )

    @classmethod
    def tearDownClass(cls):
        PromptMessage.objects.filter(prompt=cls.prompt).delete()
        cls.prompt.delete()
        cls.llmclient.delete()
        cls.provider.delete()
        super().tearDownClass()

    def run_state(self, **kwargs) -> PromptRunState:
        kwargs.setdefault("user_profile", self.user_profile)
        return PromptRunState(**kwargs)

    def test_ready_with_a_prompt(self):
        """The state is ready once it has a prompt, and stays ready."""
        state = self.run_state(prompt=self.prompt)
        self.assertTrue(state.ready)
        self.assertTrue(state.ready)
        self.assertEqual(state.prompt, self.prompt)

    def test_not_ready_without_a_prompt(self):
        """Without a prompt, the state isn't ready, and has no saved thread or Provider."""
        state = self.run_state()
        self.assertFalse(state.ready)
        self.assertIsNone(state.saved_thread)
        self.assertIsNone(state.provider_name)

    def test_prompt_from_the_session_key(self):
        """A session key loads the prompt."""
        state = self.run_state(**{SMARTER_CHAT_SESSION_KEY_NAME: self.prompt.session_key})
        assert state.prompt is not None
        self.assertEqual(state.prompt.pk, self.prompt.pk)

    def test_prompt_setter_rejects_other_types(self):
        """The prompt setter only accepts a Prompt or None."""
        state = self.run_state(prompt=self.prompt)
        with self.assertRaises(SmarterValueError):
            state.prompt = "not a prompt"  # type: ignore[assignment]
        state.prompt = None
        self.assertIsNone(state.prompt)

    def test_saved_thread(self):
        """The saved thread comes from the session's stored messages, is loaded once, and is forgotten with the prompt."""
        messages = [user_message("hello")]
        store_thread(self.prompt, messages)
        self.addCleanup(PromptMessage.objects.filter(prompt=self.prompt).delete)
        state = self.run_state(prompt=self.prompt)
        self.assertEqual(state.saved_thread, messages)
        self.assertIs(state.saved_thread, state.saved_thread)
        state.prompt = None
        self.assertIsNone(state.saved_thread)

    def test_save_thread_changes_without_a_prompt(self):
        """Nothing is saved without a prompt."""
        state = self.run_state()
        state.save_thread_changes([user_message("hello")])
        self.assertFalse(PromptMessage.objects.filter(prompt=self.prompt).exists())

    def test_provider_given(self):
        """A Provider passed in is used as is."""
        state = self.run_state(prompt=self.prompt, provider=self.provider)
        self.assertEqual(state.provider, self.provider)
        self.assertEqual(state.provider_name, self.provider.name)

    def test_provider_by_name(self):
        """The Provider is looked up by name among the active Providers that the user can read."""
        state = self.run_state(prompt=self.prompt, provider_name=self.provider.name)
        self.assertEqual(state.provider, self.provider)
        self.assertEqual(state.provider_name, self.provider.name)
        missing = self.run_state(prompt=self.prompt, provider_name=f"no_such_provider_{self.hash_suffix}")
        self.assertIsNone(missing.provider)

    def test_prompting_user_profile(self):
        """The workbench user is a UserProfile, or None for any other prompt, which the owner pays for."""
        state = self.run_state(prompt=self.prompt)
        self.assertIsNone(state.prompting_user_profile)
        self.assertEqual(state.billed_user_profile, self.user_profile)
        state.prompting_user_profile = self.non_admin_user_profile
        self.assertEqual(state.billed_user_profile, self.non_admin_user_profile)
        state.prompting_user_profile = None
        self.assertEqual(state.billed_user_profile, self.user_profile)
        with self.assertRaises(SmarterValueError):
            state.prompting_user_profile = "not a profile"  # type: ignore[assignment]

    def test_prompting_user_profile_from_the_constructor(self):
        """In the workbench, the person who is prompting pays, not the LLMClient's owner."""
        state = self.run_state(prompt=self.prompt, prompting_user_profile=self.non_admin_user_profile)
        self.assertEqual(state.prompting_user_profile, self.non_admin_user_profile)
        self.assertEqual(state.billed_user_profile, self.non_admin_user_profile)

    def test_smarter_api_key(self):
        """The prompt's API key is a SmarterAuthToken, or None."""
        state = self.run_state(prompt=self.prompt)
        self.assertIsNone(state.smarter_api_key)
        api_key = SmarterAuthToken(key_id=uuid.uuid4())
        state.smarter_api_key = api_key
        self.assertEqual(state.smarter_api_key, api_key)
        state.smarter_api_key = None
        self.assertIsNone(state.smarter_api_key)
        with self.assertRaises(SmarterValueError):
            state.smarter_api_key = "not a key"  # type: ignore[assignment]
