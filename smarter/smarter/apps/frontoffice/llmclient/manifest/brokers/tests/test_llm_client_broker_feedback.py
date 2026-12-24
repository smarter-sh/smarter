"""Test the LLMClient broker's ``spec.config.feedback``."""

from typing import Optional

import yaml
from django.test import RequestFactory

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required


class TestLLMClientBrokerFeedback(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing how an LLMClient's chat asks for feedback."""

    def setUp(self):
        super().setUp()
        self.name = f"test_feedback_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def apply(self, feedback: Optional[SmarterDictType]) -> tuple[LLMClient, Optional[SmarterDictType]]:
        """Apply a manifest with these settings, and return the LLMClient and the settings that describe returns."""
        config: SmarterDictType = {"prompt": {"provider": "openai"}}
        if feedback is not None:
            config["feedback"] = feedback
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
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["feedback"]

    def test_each_setting(self):
        for settings in ({"buttons": True, "swipe": False}, {"buttons": False, "swipe": True}):
            with self.subTest(settings=settings):
                llmclient, described = self.apply(settings)
                self.assertEqual(llmclient.feedback_buttons, settings["buttons"])
                self.assertEqual(llmclient.feedback_swipe, settings["swipe"])
                self.assertEqual(described, settings)

    def test_a_manifest_without_it_turns_feedback_off(self):
        self.apply({"buttons": True, "swipe": True})
        llmclient, described = self.apply(None)
        self.assertFalse(llmclient.feedback_buttons)
        self.assertFalse(llmclient.feedback_swipe)
        self.assertIsNone(described)
