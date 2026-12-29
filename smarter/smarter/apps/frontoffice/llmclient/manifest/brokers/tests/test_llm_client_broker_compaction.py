"""Test the LLMClient broker's ``spec.config.compaction``."""

from typing import Optional

import yaml
from django.http import HttpRequest
from django.test import RequestFactory

from smarter.apps.backoffice.provider.models import Provider, ProviderModel
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.common import (
    SAMLLMClientBrokerError,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required

PROVIDER = "openai"


class TestLLMClientBrokerCompaction(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing how an LLMClient compacts its long conversations."""

    def setUp(self):
        super().setUp()
        self.name = f"test_compaction_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def broker(self, compaction: Optional[SmarterDictType]) -> tuple[SAMLLMClientBroker, HttpRequest]:
        """Return a broker of a manifest with these settings, and its request."""
        config: SmarterDictType = {"prompt": {"provider": PROVIDER}}
        if compaction is not None:
            config["compaction"] = compaction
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
        return broker, request

    def apply(self, compaction: Optional[SmarterDictType]) -> tuple[LLMClient, Optional[SmarterDictType]]:
        """Apply a manifest with these settings, and return the LLMClient and the settings that describe returns."""
        broker, request = self.broker(compaction)
        response = broker.apply(request=request)
        self.assertEqual(response.status_code, 200, response.content[:500])
        described = required(broker.django_orm_to_manifest_dict(), "described")
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["compaction"]

    def test_the_settings(self):
        model = ProviderModel.objects.filter(provider__name=PROVIDER, provider__is_active=True).first()
        assert model is not None, "the test database has no active model of the openai Provider"
        settings: SmarterDictType = {
            "maxContextTokens": 16_000,
            "threshold": 0.7,
            "keepRecentTurns": 3,
            "clearToolResults": False,
            "model": model.name,
            "instructions": "Keep every course code.",
        }
        llmclient, described = self.apply(settings)
        compaction = llmclient.compaction_settings()
        assert compaction is not None
        self.assertEqual(compaction.maxContextTokens, 16_000)
        self.assertEqual(compaction.model, model.name)
        assert described is not None
        self.assertEqual(described["keepRecentTurns"], 3)
        self.assertEqual(described["instructions"], "Keep every course code.")

    def test_a_manifest_without_it_takes_the_defaults(self):
        self.apply({"threshold": 0.6})
        llmclient, described = self.apply(None)
        self.assertIsNone(llmclient.compaction_settings())
        self.assertIsNone(described)

    def test_a_model_that_the_provider_doesnt_list(self):
        broker, request = self.broker({"model": "no-such-model"})
        with self.assertRaises(SAMLLMClientBrokerError) as context:
            broker.apply(request=request)
        # the broker's apply wraps the error that the conversion raised, which names the model.
        self.assertIn("no-such-model", str(context.exception.__cause__))
        self.assertFalse(LLMClient.objects.filter(name=self.name).exists())

    def test_a_model_of_another_accounts_provider(self):
        """A model that only another account's private Provider of the same name lists is refused."""
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(factory_account_teardown, user=user, account=account, user_profile=user_profile)
        provider = Provider.objects.create(
            name=PROVIDER, user_profile=user_profile, base_url="https://foreign.example.com/v1/", is_active=True
        )
        self.addCleanup(Provider.objects.filter(pk=provider.pk).delete)
        ProviderModel.objects.create(provider=provider, name="foreign-model", is_active=True)
        broker, request = self.broker({"model": "foreign-model"})
        with self.assertRaises(SAMLLMClientBrokerError):
            broker.apply(request=request)

    def test_a_stored_setting_that_no_longer_validates_takes_the_defaults(self):
        llmclient, _ = self.apply({"threshold": 0.6})
        # deliberately invalid input: a threshold above the manifest's maximum, as an older release might have saved.
        llmclient.compaction = {"threshold": 2}
        self.assertIsNone(llmclient.compaction_settings())
