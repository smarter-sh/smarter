"""
Test that an exceeded budget stops a prompt, and that its message is the reply, without a call to the LLM.

The module tests :meth:`SmarterHarness.authorize_budgets` and :meth:`SmarterHarness.tool_budget_refusal`. The LLM is a
mock.
"""

import secrets
import time
from decimal import Decimal
from unittest import mock

from openai.types.chat.chat_completion import ChatCompletion, Choice
from openai.types.chat.chat_completion_message import ChatCompletionMessage
from openai.types.completion_usage import CompletionUsage
from pydantic import SecretStr

from smarter.apps.backoffice.harness.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.account.models import Budget, Charge, ChargeTypes
from smarter.apps.core.account.models.budget import get_resource_lock_message
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.openai.messages import system_message, user_message
from smarter.lib.typing import SmarterDictType

from .base_classes import TestAccountQueuedTasksMixin
from .mixins import TestAccountMixin

SYSTEM_ROLE = "You are a helpful assistant."
CREATE_PATCH = "smarter.apps.backoffice.provider.services.text_completion.apis.openai.openai.chat.completions.create"


def completion(content: str) -> ChatCompletion:
    """Return a chat completion of an LLM, with the reply."""
    return ChatCompletion(
        id="test",
        model="gpt-6-luna",
        choices=[
            Choice(message=ChatCompletionMessage(role="assistant", content=content), finish_reason="stop", index=0)
        ],
        usage=CompletionUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
        created=int(time.time()),
        object="chat.completion",
    )


class TestBudgetPromptIntegration(TestAccountMixin, TestAccountQueuedTasksMixin, TestPromptQueuedTasksMixin):
    """
    Test whose budgets stop a prompt, and who pays for it.

    The budgets of the LLMClient and of the person who prompts apply; in the workbench, the budget of the LLMClient's
    owner doesn't. An exceeded budget of a plugin stops only the plugin's call, and the LLM receives the reason. The
    class creates an LLMClient and a prompt session, :meth:`exceed` attaches a budget and spends more than its limit,
    and :meth:`provider` returns the chat provider under test. The call to the LLM is patched, and the mixins keep the
    charge and prompt tasks from reaching a worker.
    """

    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name="test_budget_prompt_llmclient", user_profile=cls.user_profile, deployed=False, app_name="Smarter"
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

    def setUp(self):
        super().setUp()
        self.budget = Budget.objects.create(
            name=f"test_budget_prompt_{self.hash_suffix}",
            periodic_limit=Decimal("1.00"),
            message="This assistant has used its budget for the month.",
        )

    def tearDown(self):
        locators = list(self.budget.constraints.values_list("resource_locator", flat=True))  # type: ignore[attr-defined]
        self.budget.delete()
        Charge.objects.filter(resource_locator__in=locators, total_cost=Decimal("5.00")).delete()
        for locator in locators:
            get_resource_lock_message.invalidate(locator)
        super().tearDown()

    def exceed(self, resource):
        """Attach the budget to a resource, and charge the resource more than the budget's limit."""
        self.budget.attach(resource)
        Charge.objects.create(
            resource_locator=resource.record_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            total_cost=Decimal("5.00"),
        )

    def provider(self) -> SmarterHarness:
        """Return a chat provider for the test prompt."""
        provider_orm = Provider.objects.filter(name="openai").first()
        if provider_orm is None:
            self.skipTest("the platform's openai Provider does not exist.")
        return SmarterHarness(
            provider=provider_orm,
            provider_name="openai",
            base_url="https://api.example.com/v1/",
            api_key=SecretStr("sk-test"),
            default_model="gpt-6-luna",
        )

    def data(self) -> SmarterDictType:
        return {
            "session_key": self.prompt.session_key,
            "messages": [system_message(SYSTEM_ROLE), user_message("Hello")],
        }

    def test_exceeded_llmclient_budget_is_answered_in_the_chat(self):
        """The reply is the budget's message, and the LLM isn't called."""
        self.exceed(self.llmclient)
        provider = self.provider()
        with mock.patch(CREATE_PATCH) as create:
            response = provider.harness(self.user_profile, self.prompt, self.data())
        create.assert_not_called()
        self.assertIn("This assistant has used its budget for the month.", str(response))
        self.assertIn("budget_exceeded", str(response))

    def test_exceeded_user_budget_is_answered_in_the_chat(self):
        """A budget of the person who is chatting also stops the prompt."""
        self.exceed(self.user_profile)
        provider = self.provider()
        with mock.patch(CREATE_PATCH) as create:
            response = provider.harness(self.user_profile, self.prompt, self.data())
        create.assert_not_called()
        self.assertIn("This assistant has used its budget for the month.", str(response))

    def test_exceeded_budget_of_the_prompting_user_is_answered_in_the_chat(self):
        """Test that in the workbench, the budget of the person who is prompting stops the prompt."""
        self.exceed(self.non_admin_user_profile)
        provider = self.provider()
        with mock.patch(CREATE_PATCH) as create:
            response = provider.harness(
                self.user_profile, self.prompt, self.data(), prompting_user_profile=self.non_admin_user_profile
            )
        create.assert_not_called()
        self.assertIn("This assistant has used its budget for the month.", str(response))

    def test_the_prompting_user_is_charged_not_the_owner(self):
        """In the workbench, the owner's budget doesn't stop the prompt, and the person who prompts is charged."""
        self.exceed(self.user_profile)
        provider = self.provider()
        with mock.patch(CREATE_PATCH, return_value=completion("Hi there.")) as create:
            response = provider.harness(
                self.user_profile, self.prompt, self.data(), prompting_user_profile=self.non_admin_user_profile
            )
        create.assert_called_once()
        self.assertIn("Hi there.", str(response))
        charged = [call.kwargs["resource_locator"] for call in self.account_tasks["create_charge"].delay.call_args_list]
        self.assertIn(self.non_admin_user_profile.record_locator, charged)
        self.assertIn(self.llmclient.record_locator, charged)
        self.assertNotIn(self.user_profile.record_locator, charged)

    def test_within_budget_calls_the_llm(self):
        """Test that a budget that is not exceeded does not stop the prompt."""
        self.budget.attach(self.llmclient)
        provider = self.provider()
        with mock.patch(CREATE_PATCH, return_value=completion("Hi there.")) as create:
            response = provider.harness(self.user_profile, self.prompt, self.data())
        create.assert_called_once()
        self.assertIn("Hi there.", str(response))

    def test_tool_budget_refusal(self):
        """A plugin whose budget is exceeded isn't called, and the LLM is given the reason."""
        plugin_meta = PluginMeta.objects.filter(user_profile=self.user_profile).first() or PluginMeta.objects.first()
        if plugin_meta is None:
            self.skipTest("no plugin exists.")
        function_name = f"{smarter_settings.function_calling_identifier_prefix}_{str(plugin_meta.id).zfill(10)}"  # type: ignore[attr-defined]
        provider = self.provider()
        self.assertIsNone(provider.tool_budget_refusal(function_name))
        self.exceed(plugin_meta)
        refusal = json.loads(provider.tool_budget_refusal(function_name))  # type: ignore[arg-type]
        self.assertEqual(refusal["error"], "budget_exceeded")
        self.assertEqual(refusal["message"], "This assistant has used its budget for the month.")
        self.assertIsNone(provider.tool_budget_refusal("calculator"))
