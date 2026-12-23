"""Test the LLMClient broker's ``spec.config.actions``: the channels of the LLM's actions, and where each goes."""

from typing import Optional

import yaml
from django.test import RequestFactory
from pydantic import ValidationError

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.actions import (
    SAMLLMClientSpecConfigActions,
    SAMLLMClientSpecConfigActionsEmail,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required


class TestLLMClientBrokerActions(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing an LLMClient's actions."""

    def setUp(self):
        super().setUp()
        self.name = f"test_actions_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def apply(self, actions: Optional[SmarterDictType]) -> tuple[LLMClient, Optional[SmarterDictType]]:
        """Apply a manifest with these settings, and return the LLMClient and the settings that describe returns."""
        config: SmarterDictType = {"prompt": {"provider": "openai"}}
        if actions is not None:
            config["actions"] = actions
        manifest = {
            "apiVersion": "smarter.sh/v1",
            "kind": "LLMClient",
            "metadata": {"name": self.name, "description": "x", "version": "1.0.0"},
            "spec": {"config": config},
        }
        data = parse_manifest(yaml.safe_dump(manifest))
        request = RequestFactory().post("/api/v1/cli/apply/", data=data, content_type="application/json")
        request.user = self.admin_user
        broker = SAMLLMClientBroker(request=request, manifest=data, user_profile=self.user_profile)
        response = broker.apply(request=request)
        self.assertEqual(response.status_code, 200, response.content[:500])
        described = required(broker.django_orm_to_manifest_dict(), "described")
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["actions"]

    def test_round_trip(self):
        """The settings are stored as applied, and describe returns them."""
        actions = {"email": {"to": ["help@example.com"], "subjectPrefix": "[Stackademy]"}, "maxPerConversation": 5}
        llmclient, described = self.apply(actions)
        self.assertEqual(described, actions)
        self.assertEqual(llmclient.actions, actions)
        settings = required(llmclient.actions_settings(), "settings")
        self.assertEqual(settings.maxPerConversation, 5)

    def test_a_manifest_without_it_takes_no_actions(self):
        llmclient, described = self.apply(None)
        self.assertIsNone(llmclient.actions)
        self.assertIsNone(described)
        self.assertIsNone(llmclient.actions_settings())

    def test_the_limits(self):
        """An email goes to at least one valid address, its prefix is short, and the limit is 1 to 20."""
        for value in (0, 21):
            with self.subTest(maxPerConversation=value):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigActions(maxPerConversation=value)
        for to in ([], ["not an address"]):
            with self.subTest(to=to):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigActionsEmail.model_validate({"to": to})
        with self.assertRaises(ValidationError):
            SAMLLMClientSpecConfigActionsEmail.model_validate({"to": ["a@example.com"], "subjectPrefix": "x" * 61})
