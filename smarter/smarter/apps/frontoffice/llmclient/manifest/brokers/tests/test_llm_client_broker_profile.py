"""Test the LLMClient broker's ``spec.config.profile``."""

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

PROFILE = {"enabled": True, "retentionDays": 30, "rankedTools": ["generate_image"]}


class TestLLMClientBrokerProfile(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing the profiles of an LLMClient's visitors."""

    def setUp(self):
        super().setUp()
        self.name = f"test_profile_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def apply(self, profile: Optional[SmarterDictType]) -> tuple[LLMClient, Optional[SmarterDictType]]:
        """Apply a manifest with this profile, and return the LLMClient and the profile that describe returns."""
        config: SmarterDictType = {"prompt": {"provider": "openai"}, "feedback": {"buttons": True}}
        if profile is not None:
            config["profile"] = profile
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
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["profile"]

    def test_round_trip(self):
        llmclient, described = self.apply(PROFILE)
        self.assertEqual(described, PROFILE)
        self.assertEqual(llmclient.profile, PROFILE)
        self.assertTrue(llmclient.profiles_visitors)
        settings = required(llmclient.profile_settings(), "profile")
        self.assertEqual(settings.retentionDays, 30)

    def test_a_disabled_profile_profiles_nobody(self):
        llmclient, described = self.apply({"enabled": False})
        self.assertEqual(required(described, "profile")["enabled"], False)
        self.assertFalse(llmclient.profiles_visitors)

    def test_a_manifest_without_it_stops_profiling(self):
        self.apply(PROFILE)
        llmclient, described = self.apply(None)
        self.assertIsNone(llmclient.profile)
        self.assertIsNone(llmclient.profile_settings())
        self.assertFalse(llmclient.profiles_visitors)
        self.assertIsNone(described)
