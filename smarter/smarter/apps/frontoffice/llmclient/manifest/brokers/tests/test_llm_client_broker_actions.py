"""Test the LLMClient broker's ``spec.config.actions``: the channels of the LLM's actions, and where each goes."""

from typing import Optional
from unittest.mock import patch

import yaml
from django.test import RequestFactory
from pydantic import ValidationError

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.common import (
    SAMLLMClientBrokerError,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.actions import (
    SAMLLMClientSpecConfigActions,
    SAMLLMClientSpecConfigActionsEmail,
    SAMLLMClientSpecConfigActionsSlack,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.common.conf import smarter_settings
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required

SETTINGS = "smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.conversion.smarter_settings"
"""The platform's settings, as the broker reads them."""


class TestLLMClientBrokerActions(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing an LLMClient's actions."""

    def setUp(self):
        super().setUp()
        self.name = f"test_actions_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def broker(self, actions: Optional[SmarterDictType]) -> SAMLLMClientBroker:
        """Return a broker of a manifest with these settings."""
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
        self.request = request
        broker = SAMLLMClientBroker(request=request, manifest=data, user_profile=self.user_profile)
        return broker

    def apply(self, actions: Optional[SmarterDictType]) -> tuple[LLMClient, Optional[SmarterDictType]]:
        """Apply a manifest with these settings, and return the LLMClient and the settings that describe returns."""
        broker = self.broker(actions)
        response = broker.apply(request=self.request)
        self.assertEqual(response.status_code, 200, response.content[:500])
        described = required(broker.django_orm_to_manifest_dict(), "described")
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["actions"]

    def test_round_trip(self):
        """The settings are stored as applied, and describe returns them."""
        actions = {"email": {"to": ["help@example.com"], "subjectPrefix": "[Stackademy]"}, "maxPerConversation": 5}
        llmclient, described = self.apply(actions)
        # describe dumps the whole manifest model, so an action that isn't set up is there as None.
        self.assertEqual(described, {**actions, "slack": None})
        self.assertEqual(llmclient.actions, actions)
        settings = required(llmclient.actions_settings(), "settings")
        self.assertEqual(settings.maxPerConversation, 5)

    def test_a_slack_channel_that_the_platform_allows(self):
        """The channel is stored as Slack writes it, without its # and in lower case."""
        allowed = smarter_settings.model_copy(update={"subsystem_slack_action_channels": ["registrar"]})
        with patch(SETTINGS, allowed):
            llmclient, described = self.apply({"slack": {"channel": "#Registrar"}})
        self.assertEqual(required(described, "described")["slack"], {"channel": "registrar"})
        settings = required(llmclient.actions_settings(), "settings")
        self.assertEqual(required(settings.slack, "slack").channel, "registrar")

    def test_a_slack_channel_that_the_platform_doesnt_allow(self):
        """A manifest can't choose where the platform's bot posts."""
        allowed = smarter_settings.model_copy(update={"subsystem_slack_action_channels": ["registrar"]})
        broker = self.broker({"slack": {"channel": "general"}})
        with patch(SETTINGS, allowed):
            with self.assertRaises(SAMLLMClientBrokerError) as raised:
                broker.actions_to_django_orm()
        self.assertIn("general", str(raised.exception))
        self.assertIn("SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS", str(raised.exception))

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
        for channel in ("", "#", " # ", "x" * 81):
            with self.subTest(channel=channel):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigActionsSlack(channel=channel)
