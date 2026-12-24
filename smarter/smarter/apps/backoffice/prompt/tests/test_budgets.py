"""Test :mod:`smarter.apps.backoffice.prompt.budgets`: what a prompt is charged to, in the order of its checks."""

from typing import cast
from unittest.mock import MagicMock

from smarter.apps.backoffice.prompt.budgets import prompt_budget_resources
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib.django.models import TimestampedModel


class TestPromptBudgetResources(TestAccountMixin):
    """A prompt is charged to its Provider, LLMClient, paying user, their account and its api key, in that order."""

    def resource(self, name: str) -> TimestampedModel:
        """A stand-in for a Provider, an LLMClient or an api key: the function only orders them."""
        stand_in = cast(TimestampedModel, MagicMock(name=name))
        return stand_in

    def test_every_resource_in_order(self):
        """The account follows the user who pays, and the Smarter API key comes last."""
        provider = self.resource("provider")
        llmclient = self.resource("llmclient")
        api_key = self.resource("api_key")
        resources = prompt_budget_resources(provider, llmclient, self.user_profile, smarter_api_key=api_key)
        self.assertEqual(resources, [provider, llmclient, self.user_profile, self.account, api_key])

    def test_missing_resources_are_left_out(self):
        """An unknown Provider, no paying user and no api key leave only the LLMClient: a user brings an account."""
        llmclient = self.resource("llmclient")
        resources = prompt_budget_resources(None, llmclient, None)
        self.assertEqual(resources, [llmclient])
