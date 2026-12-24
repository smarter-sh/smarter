"""
Test :class:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.charges.ProviderCharges`, with its Celery task patched.

The tests build the whole base class, :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.SmarterHarnessBase`,
because the provider announces itself when it is built, and the prompt app's receiver of that signal reads settings that
ProviderCharges alone doesn't have, e.g. its base url.
"""

import secrets
import uuid
from typing import Optional

from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base import (
    SmarterHarnessBase,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError


class TestProviderCharges(TestAccountMixin, TestAccountQueuedTasksMixin):
    """A response's tokens are charged to each resource, and to the user, their account and the API key."""

    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_provider_charges_{cls.hash_suffix}", user_profile=cls.user_profile, deployed=False
        )
        cls.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=cls.user_profile,
            llmclient=cls.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.test.com",
        )

    @classmethod
    def tearDownClass(cls):
        cls.prompt.delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def charges(
        self,
        prompt: Optional[Prompt] = None,
        prompting_user_profile: Optional[UserProfile] = None,
        smarter_api_key: Optional[SmarterAuthToken] = None,
    ) -> SmarterHarnessBase:
        provider = SmarterHarnessBase(
            provider=None,
            provider_name=None,
            base_url=None,
            api_key=None,
            default_model=None,
            user_profile=self.user_profile,
            prompt=prompt,
            prompting_user_profile=prompting_user_profile,
            smarter_api_key=smarter_api_key,
        )
        provider.completion_tokens = 1
        provider.prompt_tokens = 2
        provider.total_tokens = 3
        return provider

    def charged(self) -> list[str]:
        calls = self.account_tasks["create_charge"].delay.call_args_list
        return [call.kwargs["resource_locator"] for call in calls]

    def test_the_owner_and_account_are_charged(self):
        """Outside the workbench, the LLMClient's owner and their account are charged with the resources."""
        self.charges(self.prompt)._create_charge_by_type(["llmclient:test"], "completion")
        self.assertEqual(
            self.charged(), ["llmclient:test", self.user_profile.record_locator, self.account.record_locator]
        )

    def test_the_prompting_user_is_charged(self):
        """In the workbench, the person who is prompting is charged, not the LLMClient's owner."""
        provider = self.charges(self.prompt, prompting_user_profile=self.non_admin_user_profile)
        provider._create_charge_by_type(["llmclient:test"], "completion")
        expected = [
            "llmclient:test",
            self.non_admin_user_profile.record_locator,
            self.non_admin_user_profile.account.record_locator,
        ]
        self.assertEqual(self.charged(), expected)

    def test_the_api_key_is_charged(self):
        """A prompt that a Smarter API key authenticated is charged to the key too, with the user."""
        api_key = SmarterAuthToken(key_id=uuid.uuid4())
        self.charges(self.prompt, smarter_api_key=api_key)._create_charge_by_type(["llmclient:test"], "completion")
        self.assertEqual(self.charged()[-1], api_key.record_locator)

    def test_a_tools_charge_skips_the_user(self):
        """A plugin's or a tool's charge, charge_user=False, goes to its own resources only."""
        locators = ["pluginmeta:test", "apiconnection:test"]
        self.charges(self.prompt)._create_charge_by_type(locators, "plugin", charge_user=False)
        self.assertEqual(self.charged(), locators)
        self.assertEqual(locators, ["pluginmeta:test", "apiconnection:test"])

    def test_another_model_calls_tokens(self):
        """A summary's charge is of its own tokens and model, not of the prompt's last response."""
        usage = CompletionUsage(prompt_tokens=40, completion_tokens=2, total_tokens=42)
        provider = self.charges(self.prompt)
        provider._create_charge_by_type(["llmclient:test"], "compaction", usage=usage, model="gpt-small")
        kwargs = self.account_tasks["create_charge"].delay.call_args.kwargs
        self.assertEqual(kwargs["total_tokens"], 42)
        self.assertEqual(kwargs["prompt_tokens"], 40)
        self.assertEqual(kwargs["model"], "gpt-small")

    def test_errors(self):
        """A charge needs resources, tokens and a prompt, and queues nothing without them."""
        with self.assertRaises(SmarterValueError):
            self.charges(self.prompt)._create_charge_by_type([], "completion")
        with self.assertRaises(SmarterValueError):
            self.charges()._create_charge_by_type(["llmclient:test"], "completion")
        no_tokens = self.charges(self.prompt)
        no_tokens.total_tokens = None
        with self.assertRaises(SmarterValueError):
            no_tokens._create_charge_by_type(["llmclient:test"], "completion")
        self.account_tasks["create_charge"].delay.assert_not_called()
