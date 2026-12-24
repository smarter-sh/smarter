"""Test the LLMClient broker's ``spec.config.media``: the Provider and model of each kind of media, checked at apply."""

from typing import Optional
from unittest.mock import patch

import yaml
from django.test import RequestFactory

from smarter.apps.backoffice.provider.models import Provider, ProviderModel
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

SPEAKS_OPENAI = "smarter.apps.backoffice.llmtool.media.providers.speaks_openai"
"""The check of a Provider's api, which the broker imports when it applies."""


class TestLLMClientBrokerMedia(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing an LLMClient's media."""

    model_name: str
    provider_model: ProviderModel

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # the Provider's models come from its own list, so the test lists a model of its own.
        cls.model_name = f"test-image-{cls.hash_suffix}"
        cls.provider_model = ProviderModel.objects.create(
            provider=Provider.objects.get(name="openai"), name=cls.model_name
        )

    @classmethod
    def tearDownClass(cls):
        cls.provider_model.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.name = f"test_media_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def broker(self, media: Optional[SmarterDictType]) -> SAMLLMClientBroker:
        """Return a broker of a manifest with these settings."""
        config: SmarterDictType = {"prompt": {"provider": "openai"}}
        if media is not None:
            config["media"] = media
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
        return SAMLLMClientBroker(request=request, manifest=data, user_profile=self.user_profile)

    def apply(self, media: Optional[SmarterDictType]):
        """Apply a manifest with these settings, and return the response."""
        broker = self.broker(media)
        response = broker.apply(request=self.request)
        return broker, response

    def test_round_trip(self):
        """The settings are stored as applied, the LLMClient's own Provider makes them, and describe returns them."""
        media = {"images": {"model": self.model_name, "quality": "high"}, "maxPerConversation": 5}
        broker, response = self.apply(media)
        self.assertEqual(response.status_code, 200, response.content[:500])
        llmclient = LLMClient.objects.get(name=self.name)
        stored = {"images": {"model": self.model_name, "size": "1024x1024", "quality": "high"}, "maxPerConversation": 5}
        self.assertEqual(llmclient.media, stored)
        settings = required(llmclient.media_settings(), "settings")
        self.assertEqual(settings.maxPerConversation, 5)
        described = required(broker.django_orm_to_manifest_dict(), "described")
        described_media = described["spec"]["config"]["media"]
        self.assertEqual(described_media["images"]["model"], self.model_name)
        self.assertIsNone(described_media["speech"])

    def test_without_media(self):
        _, response = self.apply(None)
        self.assertEqual(response.status_code, 200, response.content[:500])
        llmclient = LLMClient.objects.get(name=self.name)
        self.assertIsNone(llmclient.media)
        self.assertIsNone(llmclient.media_settings())

    def test_refused_providers_and_models(self):
        """A Provider that the owner can't use, one of another api, or a model that it doesn't list, is refused."""
        cases = (
            ({"speech": {"provider": "no_such_provider", "model": self.model_name}}, "no active Provider"),
            ({"transcription": {"model": "no-such-model"}}, "doesn't list the model"),
        )
        for media, message in cases:
            with self.subTest(media=media):
                self.assertRefused(media, message)
        with patch(SPEAKS_OPENAI, return_value=False):
            self.assertRefused({"images": {"model": self.model_name}}, "speaks")
        self.assertFalse(LLMClient.objects.filter(name=self.name).exists())

    def assertRefused(self, media: SmarterDictType, message: str):  # pylint: disable=invalid-name
        """Apply a manifest with these settings, and assert that the broker refuses it with this message."""
        with self.assertRaises(SAMLLMClientBrokerError) as context:
            self.apply(media)
        # the broker wraps the error of the setting in one that names the LLMClient.
        cause = context.exception.__cause__
        self.assertIn(message, str(cause))
