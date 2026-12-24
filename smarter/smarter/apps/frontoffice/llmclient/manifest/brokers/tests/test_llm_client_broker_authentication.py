"""Test the LLMClient broker's ``spec.config.authentication``."""

import secrets
from typing import Optional

import yaml
from django.test import RequestFactory

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.manifest.brokers.secret import SAMSecretBroker
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.tests.factories import secret_factory
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
    SAMLLMClientBrokerError,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.manifest.broker import SAMBrokerNotFoundError
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required

ISSUER = {"mode": "required", "issuer": "https://login.example.com/", "audience": "my-application"}


class TestLLMClientBrokerAuthentication(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing how an LLMClient recognizes its users."""

    def setUp(self):
        super().setUp()
        self.name = f"test_authentication_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)
        self.secret = self.new_secret("signing", secrets.token_hex(32))
        self.settings = {"mode": "optional", "secret": self.secret.name}

    def new_secret(self, name: str, value: str) -> Secret:
        secret = secret_factory(
            user_profile=self.user_profile,
            name=f"test_{name}_{self.hash_suffix}",
            description="For unit testing.",
            value=value,
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        return secret

    def apply(self, authentication: Optional[SmarterDictType]) -> LLMClient:
        """Apply a manifest with these settings, check that describe returns them, and return the LLMClient."""
        config: SmarterDictType = {"prompt": {"provider": "openai"}}
        if authentication is not None:
            config["authentication"] = authentication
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
        self.described = described["spec"]["config"]["authentication"]
        return LLMClient.objects.get(name=self.name)

    def test_a_secret(self):
        llmclient = self.apply(self.settings)
        self.assertEqual(llmclient.authentication_mode, "optional")
        self.assertEqual(llmclient.authentication_secret, self.secret)
        self.assertEqual(self.described["mode"], "optional")
        self.assertEqual(self.described["secret"], self.secret.name)

    def test_an_issuer(self):
        llmclient = self.apply(ISSUER)
        self.assertIsNone(llmclient.authentication_secret)
        self.assertEqual(llmclient.authentication_issuer, ISSUER["issuer"])
        self.assertEqual(llmclient.authentication_audience, ISSUER["audience"])
        self.assertEqual({key: self.described[key] for key in ISSUER}, ISSUER)

    def test_a_manifest_without_it_makes_every_session_anonymous(self):
        self.apply(self.settings)
        llmclient = self.apply(None)
        self.assertEqual(llmclient.authentication_mode, "anonymous")
        self.assertIsNone(llmclient.authentication_secret)
        self.assertIsNone(self.described)

    def test_an_unknown_secret(self):
        with self.assertRaisesRegex(SAMBrokerNotFoundError, "not found"):
            self.apply({"mode": "optional", "secret": "no_such_secret"})
        self.assertFalse(LLMClient.objects.filter(name=self.name).exists())

    def test_a_secret_that_is_too_short(self):
        short = self.new_secret("short", "too-short")
        with self.assertRaisesRegex(SAMLLMClientBrokerError, "shorter than 32 characters"):
            self.apply({"mode": "optional", "secret": short.name})
        self.assertFalse(LLMClient.objects.filter(name=self.name).exists())

    def test_the_secret_and_the_llmclient_know_each_other(self):
        """So that the Secret can't be deleted while the LLMClient's users need it."""
        llmclient = self.apply(self.settings)
        dependents = dict(SAMSecretBroker.dependents(self.secret))
        self.assertEqual(list(dependents[SAMKinds.LLM_CLIENT.value]), [llmclient])
        references = dict(SAMLLMClientBroker.references(llmclient))  # type: ignore[arg-type]
        self.assertEqual(list(references[SAMKinds.SECRET.value]), [self.secret])
