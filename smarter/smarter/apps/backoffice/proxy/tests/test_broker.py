# pylint: disable=wrong-import-position
"""Test SAMProxyBroker, :mod:`smarter.apps.backoffice.proxy.manifest.brokers.proxy`."""

import copy
import os

from pydantic import ValidationError

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.guardrail.manifest.brokers.guardrail import (
    SAMGuardrailBroker,
)
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.tests.base_classes import GUARDRAIL_DEFAULTS
from smarter.apps.backoffice.proxy.manifest.brokers.proxy import (
    SAMProxyBroker,
    SAMProxyBrokerError,
    guardrail_names,
)
from smarter.apps.backoffice.proxy.manifest.models.proxy.model import SAMProxy
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.tests.factories import admin_user_factory
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.tests.factories import secret_factory
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import json
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType

from .base_classes import API_KEY, BASE_URL, ProxyTestBase, get_data_path, get_test_data

PROXY_NAME = "test_proxy"


# pylint: disable=too-many-public-methods
class TestSAMProxyBroker(TestSAMBrokerBaseClass, ProxyTestBase):
    """Test the Smarter SAMProxyBroker."""

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = get_data_path("proxy.yaml")
        self.addCleanup(Proxy.objects.filter(user_profile=self.user_profile, name__startswith=PROXY_NAME).delete)

    @property
    def SAMBrokerClass(self) -> type[SAMProxyBroker]:
        return SAMProxyBroker

    @property
    def broker(self) -> SAMProxyBroker:
        return super().broker  # type: ignore

    def fresh_broker(self, manifest: SmarterDictType) -> SAMProxyBroker:
        """A new broker for another manifest, without cached state."""
        return SAMProxyBroker(request=self.request, manifest=parse_manifest(json.dumps(manifest)))

    def changed_manifest(self, **spec_changes) -> SmarterDictType:
        """The test manifest, with parts of its spec replaced.

        A None value removes the field.
        """
        manifest = get_test_data("proxy.yaml")
        for key, value in spec_changes.items():
            if value is None:
                manifest["spec"].pop(key, None)
            else:
                manifest["spec"][key] = value
        return manifest

    def data(self, response) -> SmarterDictType:
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        return json.loads(response.content)["data"]

    def get_proxy(self) -> Proxy:
        return Proxy.objects.get(user_profile=self.user_profile, name=PROXY_NAME)

    def test_registered(self):
        """Test that the CLI's broker registry knows the Proxy kind."""
        self.assertIs(Brokers.get_broker("Proxy"), SAMProxyBroker)
        self.assertIs(Brokers.get_broker("proxy"), SAMProxyBroker)

    def test_broker_initialization(self):
        self.assertTrue(self.ready)
        self.assertEqual(self.broker.kind, "Proxy")
        self.assertIs(self.broker.ORMModelClass, Proxy)
        self.assertIsInstance(self.broker.manifest, SAMProxy)
        self.assertIsNone(self.broker.proxy)

    def test_example_manifest(self):
        data = self.data(self.broker.example_manifest(self.request))
        model = SAMProxy(**data)
        self.assertEqual(model.spec.auth.header, "x-api-key")
        # shown, though not set, so that the example shows where a custom domain goes.
        self.assertIn("customDomain", data["spec"])
        self.assertIsNone(data["spec"]["customDomain"])

    def test_apply(self):
        """Test that apply() creates the Proxy, and resolves its Provider and Secret by name."""
        self.data(self.broker.apply(self.request))
        proxy = self.get_proxy()
        self.assertEqual((proxy.provider, proxy.api_key_secret), (self.provider, self.secret))
        self.assertEqual(proxy.base_url, BASE_URL)
        self.assertEqual((proxy.auth_header, proxy.auth_scheme), ("Authorization", "Bearer"))
        self.assertEqual(proxy.headers, {"OpenAI-Beta": "assistants=v2"})
        self.assertEqual(proxy.allowed_paths, ["chat/completions", "embeddings", "models", "models/*"])
        self.assertEqual((proxy.timeout, proxy.is_active, proxy.journal_bodies), (30, True, True))
        self.assertEqual(sorted(proxy.tags_list), ["openai-compatible", "test"])
        self.assertEqual(proxy.description, "A Proxy for unit testing, to a fake OpenAI-compatible provider.")

    def test_apply_updates(self):
        """Test that applying again updates the Proxy, rather than creating another."""
        self.broker.apply(self.request)
        pk = self.get_proxy().pk
        manifest = self.changed_manifest(
            isActive=False, timeout=60, journalBodies=False, auth={"header": "x-api-key", "scheme": ""}
        )
        self.fresh_broker(manifest).apply(self.request)
        self.assertEqual(Proxy.objects.filter(user_profile=self.user_profile, name=PROXY_NAME).count(), 1)
        proxy = self.get_proxy()
        self.assertEqual((proxy.pk, proxy.is_active, proxy.timeout, proxy.journal_bodies), (pk, False, 60, False))
        self.assertEqual((proxy.auth_header, proxy.auth_scheme), ("x-api-key", ""))

    def test_apply_defaults(self):
        """Test that without apiKey and baseUrl, the Provider's are used."""
        self.fresh_broker(self.changed_manifest(apiKey=None, baseUrl=None)).apply(self.request)
        proxy = self.get_proxy()
        self.assertIsNone(proxy.api_key_secret)
        self.assertEqual(proxy.base_url, "")
        self.assertEqual((proxy.secret, proxy.upstream_base_url), (self.secret, BASE_URL))

    def test_apply_unknown_provider(self):
        with self.assertRaises(SAMBrokerNotFoundError):
            self.fresh_broker(self.changed_manifest(provider="test_proxy_no_such_provider")).apply(self.request)
        self.assertFalse(Proxy.objects.filter(user_profile=self.user_profile, name=PROXY_NAME).exists())

    def test_apply_unknown_secret(self):
        with self.assertRaises(SAMBrokerNotFoundError):
            self.fresh_broker(self.changed_manifest(apiKey="test_proxy_no_such_secret")).apply(self.request)

    def test_apply_account_secret(self):
        """Test that a Secret of another user of the account may be used."""
        secret = secret_factory(self.staff_user_profile, "test_broker_staff_secret", "test", "sk-staff")
        self.addCleanup(secret.delete)
        self.fresh_broker(self.changed_manifest(apiKey=secret.name)).apply(self.request)
        self.assertEqual(self.get_proxy().api_key_secret, secret)

    def test_apply_other_accounts_secret(self):
        """Test that another account's Secret is refused, even for a superuser who may read it."""
        _, other_account, other_user_profile = admin_user_factory()
        try:
            secret = secret_factory(other_user_profile, "test_broker_other_secret", "test", "sk-other")
            with self.assertRaises(SAMBrokerNotFoundError):
                self.fresh_broker(self.changed_manifest(apiKey=secret.name)).apply(self.request)
        finally:
            Secret.objects.filter(user_profile=other_user_profile).delete()
            other_user = other_user_profile.user
            other_account.delete()
            other_user.delete()

    def test_describe(self):
        """Test that describe() returns a valid manifest, with the Secret's name, never its value."""
        self.broker.apply(self.request)
        data = self.data(SAMProxyBroker(request=self.request, manifest=self.manifest_data).describe(self.request))
        model = SAMProxy(**data)
        self.assertEqual(model.metadata.name, PROXY_NAME)
        self.assertEqual(model.spec.provider, self.provider.name)
        self.assertEqual(model.spec.apiKey, self.secret.name)
        self.assertEqual(model.spec.headers, {"OpenAI-Beta": "assistants=v2"})
        self.assertIsNotNone(model.status)
        self.assertTrue(model.status.url.endswith("/api/v1/proxy/test_proxy/"))  # type: ignore[union-attr]
        self.assertEqual(model.status.upstreamUrl, BASE_URL)  # type: ignore[union-attr]
        self.assertEqual(model.status.apiKeySecret, self.secret.name)  # type: ignore[union-attr]
        self.assertEqual(model.status.accountNumber, self.account.account_number)  # type: ignore[union-attr]
        self.assertNotIn(API_KEY, json.dumps(data))
        # a Proxy without a custom domain shows customDomain as null, so that the manifest shows where it goes.
        self.assertIsNone(data["spec"]["customDomain"])

    def test_describe_round_trip(self):
        """Test that a described manifest applies, unchanged."""
        self.broker.apply(self.request)
        data = self.data(SAMProxyBroker(request=self.request, manifest=self.manifest_data).describe(self.request))
        data.pop("status")
        before = self.get_proxy()
        self.fresh_broker(data).apply(self.request)
        after = self.get_proxy()
        for field in (
            "provider_id",
            "api_key_secret_id",
            "base_url",
            "auth_header",
            "auth_scheme",
            "headers",
            "allowed_paths",
            "timeout",
            "is_active",
            "journal_bodies",
        ):
            self.assertEqual(getattr(after, field), getattr(before, field), field)

    def test_describe_not_found(self):
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.describe(self.request)

    def test_get(self):
        self.broker.apply(self.request)
        data = self.data(self.broker.get(self.request, name=PROXY_NAME))
        items = data["data"]["items"]
        self.assertEqual([item["name"] for item in items], [PROXY_NAME])
        self.assertEqual(items[0]["providerName"], self.provider.name)
        self.assertEqual(items[0]["apiKeySecretName"], self.secret.name)
        self.assertEqual(items[0]["upstreamUrl"], BASE_URL)
        self.assertNotIn(API_KEY, json.dumps(data))

    def test_delete(self):
        self.broker.apply(self.request)
        response = SAMProxyBroker(request=self.request, manifest=self.manifest_data).delete(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertFalse(Proxy.objects.filter(user_profile=self.user_profile, name=PROXY_NAME).exists())
        # the Provider and Secret are not deleted.
        self.assertTrue(Secret.objects.filter(pk=self.secret.pk).exists())
        with self.assertRaises(SAMBrokerNotFoundError):
            SAMProxyBroker(request=self.request, manifest=self.manifest_data).delete(self.request)

    def test_not_implemented(self):
        for method in (self.broker.deploy, self.broker.undeploy, self.broker.logs, self.broker.prompt):
            with self.subTest(method=method.__name__), self.assertRaises(SAMBrokerNotImplementedError):
                method(self.request)

    def test_invalid_manifest(self):
        """Test that a manifest that sets a credential header is refused."""
        with self.assertRaises((SAMValidationError, ValidationError)):
            _ = self.fresh_broker(self.changed_manifest(headers={"Authorization": "Bearer x"})).manifest


class TestSAMProxyBrokerCustomDomain(TestSAMBrokerBaseClass, ProxyTestBase):
    """Test spec.customDomain: a CustomDomain of the owner's account, on which the Proxy is also served."""

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = get_data_path("proxy.yaml")
        self.addCleanup(Proxy.objects.filter(user_profile=self.user_profile, name__startswith=PROXY_NAME).delete)
        self.domain = self.custom_domain("llm.broker-test.example.org")

    @property
    def SAMBrokerClass(self) -> type[SAMProxyBroker]:
        return SAMProxyBroker

    def manifest(self, **spec_changes) -> SmarterDictType:
        """The test manifest, with parts of its spec replaced."""
        manifest = get_test_data("proxy.yaml")
        manifest["spec"].update(spec_changes)
        return manifest

    def apply(self, manifest: SmarterDictType):
        broker = SAMProxyBroker(request=self.request, manifest=parse_manifest(json.dumps(manifest)))
        return broker.apply(self.request)

    def describe(self) -> SmarterDictType:
        broker = SAMProxyBroker(request=self.request, manifest=parse_manifest(json.dumps(self.manifest())))
        response = broker.describe(self.request)
        return json.loads(response.content)["data"]

    def test_apply_and_describe(self):
        """The domain is resolved by name, describe names it, and status.url is the custom host's."""
        self.apply(self.manifest(customDomain=self.domain.name))
        proxy = Proxy.objects.get(user_profile=self.user_profile, name=PROXY_NAME)
        self.assertEqual(proxy.custom_domain, self.domain)
        self.assertEqual(proxy.custom_host, "test-proxy.llm.broker-test.example.org")
        data = self.describe()
        self.assertEqual(data["spec"]["customDomain"], self.domain.name)
        self.assertEqual(data["status"]["url"], proxy.custom_url)
        self.assertEqual(self.proxy_calls("deploy_custom_host"), [{"proxy_id": proxy.pk}])

    def test_unverified_domain_keeps_the_platform_url(self):
        """Until the domain is verified, status.url is the platform's, and nothing is deployed."""
        domain = self.custom_domain("llm.unverified-test.example.org", verified=False)
        self.apply(self.manifest(customDomain=domain.name))
        data = self.describe()
        self.assertTrue(data["status"]["url"].endswith(f"/api/v1/proxy/{PROXY_NAME}/"))
        self.assertEqual(self.proxy_calls("deploy_custom_host"), [])

    def test_removing_the_domain(self):
        """Applying without customDomain stops serving the Proxy on its custom host."""
        self.apply(self.manifest(customDomain=self.domain.name))
        self.forget_proxy_tasks()
        self.apply(self.manifest())
        proxy = Proxy.objects.get(user_profile=self.user_profile, name=PROXY_NAME)
        self.assertIsNone(proxy.custom_domain)
        expected = [{"hostname": "test-proxy.llm.broker-test.example.org", "zone_id": "ZPROXYTEST"}]
        self.assertEqual(self.proxy_calls("delete_custom_host"), expected)

    def test_unknown_domain(self):
        with self.assertRaises(SAMBrokerNotFoundError):
            self.apply(self.manifest(customDomain="no_such_test_domain"))

    def test_other_accounts_domain(self):
        """Another account's CustomDomain is refused, so that a Proxy can't be served on it."""
        _, other_account, other_user_profile = admin_user_factory()
        self.addCleanup(other_account.delete)
        domain = self.custom_domain("llm.other-account.example.org", user_profile=other_user_profile)
        with self.assertRaises(SAMBrokerNotFoundError):
            self.apply(self.manifest(customDomain=domain.name))

    def test_host_taken_by_another_proxy(self):
        """Two Proxies whose names make the same host can't share a domain."""
        self.proxy("test-proxy", custom_domain=self.domain)
        with self.assertRaises(SAMProxyBrokerError):
            self.apply(self.manifest(customDomain=self.domain.name))

    def test_host_taken_by_an_llmclient(self):
        """A Proxy can't take the custom host of an LLMClient of the same name on the same domain."""
        llmclient = LLMClient.objects.create(
            user_profile=self.user_profile, name="test_proxy", description="test", custom_domain=self.domain
        )
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        with self.assertRaises(SAMProxyBrokerError):
            self.apply(self.manifest(customDomain=self.domain.name))

    def test_invalid_name(self):
        """A domain name in place of a CustomDomain's name is refused, with a hint."""
        with self.assertRaises((SAMValidationError, ValidationError)):
            self.apply(self.manifest(customDomain="llm.broker-test.example.org"))

    def test_references(self):
        """The Proxy's CustomDomain is among the resources it uses."""
        self.apply(self.manifest(customDomain=self.domain.name))
        proxy = Proxy.objects.get(user_profile=self.user_profile, name=PROXY_NAME)
        kinds = {kind: list(rows) for kind, rows in SAMProxyBroker.references(proxy)}
        self.assertEqual(kinds["CustomDomain"], [self.domain])


class TestSAMProxyBrokerGuardrails(TestSAMBrokerBaseClass, ProxyTestBase):
    """Test spec.guardrails: the Guardrails that screen the Proxy's requests and answers."""

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = get_data_path("proxy.yaml")
        self.addCleanup(Proxy.objects.filter(user_profile=self.user_profile, name__startswith=PROXY_NAME).delete)
        self.pii = self.new_guardrail("test_proxy_broker_pii", priority=20)
        self.moderation = self.new_guardrail("test_proxy_broker_moderation", stage="output", priority=10)

    @property
    def SAMBrokerClass(self) -> type[SAMProxyBroker]:
        return SAMProxyBroker

    def new_guardrail(self, name: str, **fields) -> Guardrail:
        """A Guardrail of the test account's admin, for one test."""
        data = {**copy.deepcopy(GUARDRAIL_DEFAULTS), **fields}
        guardrail = Guardrail.objects.create(name=name, user_profile=self.user_profile, **data)
        self.addCleanup(Guardrail.objects.filter(pk=guardrail.pk).delete)
        return guardrail

    def apply(self, guardrails):
        manifest = get_test_data("proxy.yaml")
        manifest["spec"]["guardrails"] = guardrails
        broker = SAMProxyBroker(request=self.request, manifest=parse_manifest(json.dumps(manifest)))
        return broker.apply(self.request)

    def linked(self) -> list[str]:
        proxy = Proxy.objects.get(user_profile=self.user_profile, name=PROXY_NAME)
        return guardrail_names(proxy)

    def describe(self) -> SmarterDictType:
        manifest = get_test_data("proxy.yaml")
        broker = SAMProxyBroker(request=self.request, manifest=parse_manifest(json.dumps(manifest)))
        return json.loads(broker.describe(self.request).content)["data"]

    def test_apply_and_describe(self):
        """The Guardrails are resolved by name, and describe lists them in order of their priority."""
        self.apply([self.pii.name, self.moderation.name, self.pii.name])
        self.assertEqual(self.linked(), [self.moderation.name, self.pii.name])
        self.assertEqual(self.describe()["spec"]["guardrails"], [self.moderation.name, self.pii.name])

    def test_apply_replaces_and_removes(self):
        """Applying again detaches the Guardrails that the manifest no longer lists."""
        self.apply([self.pii.name, self.moderation.name])
        self.apply([self.pii.name])
        self.assertEqual(self.linked(), [self.pii.name])
        self.apply([])
        self.assertEqual(self.linked(), [])
        self.assertNotIn("guardrails", self.describe()["spec"])

    def test_unknown_guardrail(self):
        """An unknown Guardrail is refused, and the Proxy's Guardrails are left as they were."""
        self.apply([self.pii.name])
        with self.assertRaises(SAMBrokerNotFoundError):
            self.apply([self.moderation.name, "no_such_guardrail"])
        self.assertEqual(self.linked(), [self.pii.name])

    def test_invalid_name(self):
        with self.assertRaises((SAMValidationError, ValidationError)):
            self.apply(["not a name"])

    def test_references_and_dependents(self):
        """A Proxy uses its Guardrails, and a Guardrail that a Proxy uses can't be deleted."""
        self.apply([self.pii.name])
        proxy = Proxy.objects.get(user_profile=self.user_profile, name=PROXY_NAME)
        references = {kind: list(rows) for kind, rows in SAMProxyBroker.references(proxy)}
        self.assertEqual(references["Guardrail"], [self.pii])
        dependents = {kind: list(rows) for kind, rows in SAMGuardrailBroker.dependents(self.pii)}
        self.assertEqual(dependents["Proxy"], [proxy])
        self.assertEqual(dependents["LLMClient"], [])
        self.assertTrue(SAMGuardrailBroker.has_dependents(self.pii))
        self.assertFalse(SAMGuardrailBroker.has_dependents(self.moderation))
        self.apply([])
        self.assertFalse(SAMGuardrailBroker.has_dependents(self.pii))
