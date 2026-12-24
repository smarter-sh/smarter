"""Test the LLMClient broker's ``spec.config.memory``."""

from typing import Optional

import yaml
from django.test import RequestFactory
from pydantic import ValidationError

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.memory import (
    SAMLLMClientSpecConfigMemory,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required

MEMORY = {"enabled": True, "maxMemories": 20}


class TestLLMClientBrokerMemory(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing the facts that an LLMClient remembers about its visitors."""

    def setUp(self):
        super().setUp()
        self.name = f"test_memory_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def apply(self, memory: Optional[SmarterDictType]) -> tuple[LLMClient, Optional[SmarterDictType]]:
        """Apply a manifest with this memory, and return the LLMClient and the memory that describe returns."""
        # memory needs no feedback buttons, unlike a profile.
        config: SmarterDictType = {"prompt": {"provider": "openai"}}
        if memory is not None:
            config["memory"] = memory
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
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["memory"]

    def test_round_trip(self):
        llmclient, described = self.apply(MEMORY)
        self.assertEqual(described, MEMORY)
        self.assertEqual(llmclient.memory, MEMORY)
        self.assertTrue(llmclient.remembers_visitors)
        self.assertTrue(llmclient.keeps_visitors)
        self.assertFalse(llmclient.profiles_visitors)
        self.assertEqual(required(llmclient.memory_settings(), "memory").maxMemories, 20)

    def test_a_disabled_memory_remembers_nobody(self):
        llmclient, described = self.apply({"enabled": False})
        self.assertEqual(required(described, "memory")["enabled"], False)
        self.assertFalse(llmclient.remembers_visitors)
        self.assertFalse(llmclient.keeps_visitors)

    def test_a_manifest_without_it_stops_remembering(self):
        self.apply(MEMORY)
        llmclient, described = self.apply(None)
        self.assertIsNone(llmclient.memory)
        self.assertIsNone(llmclient.memory_settings())
        self.assertFalse(llmclient.remembers_visitors)
        self.assertIsNone(described)

    def test_the_limits(self):
        self.assertEqual(SAMLLMClientSpecConfigMemory().maxMemories, 50)
        for value in (0, 201):
            with self.subTest(maxMemories=value):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigMemory(enabled=True, maxMemories=value)
