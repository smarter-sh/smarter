"""
Test that the variant of an LLMClient's split A/B test answers its chat sessions.

This tests the harness's side of :mod:`smarter.apps.backoffice.prompt.experiments`: the settings that
:meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.client.OpenAICompatibleHarness.prepare_settings`
reads, and the ``smarter_experiment`` key of the completion, which the journal records.
"""

import secrets
from unittest.mock import patch

from pydantic import SecretStr

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness import (
    OpenAICompatibleHarness,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.openai.messages import user_message
from smarter.lib.typing import SmarterDictType

SPLIT: SmarterDictType = {
    "name": "models",
    "mode": "split",
    "variants": [
        {"name": "b", "weight": 50, "prompt": {"defaultModel": "gpt-4o", "defaultTemperature": 0.0}},
    ],
}

COMPLETION: SmarterDictType = {
    "id": "chatcmpl-1",
    "object": "chat.completion",
    "created": 0,
    "model": "gpt-4o",
    "choices": [],
}


class TestExperimentsInTheHarness(TestAccountMixin):
    """Test the harness's settings and completion for a session of a split A/B test."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_experiments_prompt_{self.hash_suffix}",
            user_profile=self.user_profile,
            provider="openai",
            default_model="gpt-6-luna",
            default_temperature=0.5,
            default_max_tokens=1000,
            experiment=SPLIT,
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)

    def harness(self, number: int) -> OpenAICompatibleHarness:
        """A harness of a new session, assigned to a variant by this roll, with its settings read."""
        provider_orm = Provider.objects.filter(name="openai").first()
        if provider_orm is None:
            self.skipTest("the platform's openai Provider does not exist.")
        prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.addCleanup(Prompt.objects.filter(pk=prompt.pk).delete)
        harness = OpenAICompatibleHarness(
            provider=provider_orm,
            provider_name="openai",
            base_url="https://api.example.com/v1/",
            api_key=SecretStr("sk-test"),
            default_model="gpt-6-luna",
        )
        harness.prompt = prompt
        harness.data = {"messages": [user_message("Hello")]}
        with (
            patch("smarter.apps.backoffice.prompt.experiments.roll", return_value=number),
            patch.object(OpenAICompatibleHarness, "validate"),
            patch.object(OpenAICompatibleHarness, "authorize_budgets"),
        ):
            harness.prepare_settings()
        return harness

    def completion(self, harness: OpenAICompatibleHarness) -> SmarterDictType:
        """The harness's completion of a first request that answered at once."""
        harness.first_iteration = {_InternalKeys.REQUEST_KEY: {}, _InternalKeys.RESPONSE_KEY: dict(COMPLETION)}
        harness.second_iteration = {}
        harness.request_meta_data = {}
        harness.serialized_tool_calls = []
        completion = harness.handle_completion()
        return completion

    def test_a_variant_answers_with_its_settings(self):
        harness = self.harness(50)
        self.assertEqual((harness.model, harness.temperature, harness.max_completion_tokens), ("gpt-4o", 0.0, 1000))
        smarter = self.completion(harness)[_InternalKeys.SMARTER_RESPONSE_KEY]
        expected = {"experiment": "models", "variant": "b", "model": "gpt-4o", "temperature": 0.0}
        self.assertEqual(smarter[_InternalKeys.SMARTER_EXPERIMENT_KEY], expected)

    def test_the_control_answers_with_the_llmclients_settings(self):
        harness = self.harness(0)
        self.assertEqual((harness.model, harness.temperature), ("gpt-6-luna", 0.5))
        smarter = self.completion(harness)[_InternalKeys.SMARTER_RESPONSE_KEY]
        expected = {"experiment": "models", "variant": "a", "model": "gpt-4o", "temperature": 0.5}
        self.assertEqual(smarter[_InternalKeys.SMARTER_EXPERIMENT_KEY], expected)

    def test_without_an_experiment(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(experiment=None)
        self.llmclient.refresh_from_db()
        harness = self.harness(0)
        self.assertEqual(harness.model, "gpt-6-luna")
        smarter = self.completion(harness)[_InternalKeys.SMARTER_RESPONSE_KEY]
        self.assertNotIn(_InternalKeys.SMARTER_EXPERIMENT_KEY, smarter)
