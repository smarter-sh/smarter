# pylint: disable=wrong-import-position
"""Test the CustomDomain broker, :mod:`smarter.apps.core.customdomain.manifest.brokers.custom_domain`."""

import os

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.customdomain.manifest.brokers.custom_domain import (
    SAMCustomDomainBroker,
    SAMCustomDomainBrokerError,
)
from smarter.apps.core.customdomain.manifest.models.custom_domain.model import (
    SAMCustomDomain,
)
from smarter.apps.core.customdomain.models import CustomDomain, CustomDomainDNS
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerDependenciesError,
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)
from smarter.lib.manifest.parsing import parse_manifest

logger = logging.getSmarterLogger(__name__)

CUSTOM_DOMAIN_NAME = "test_custom_domain"
DOMAIN_NAME = "test-custom-domain-broker.example.com"


class TestSmarterCustomDomainBroker(
    TestSAMBrokerBaseClass, TestLLMClientQueuedTasksMixin, TestCustomDomainQueuedTasksMixin
):
    """
    Test SAMCustomDomainBroker's commands, and the rules that protect a domain that is registered or in use.

    A manifest can change the domain name only until the domain is registered, i.e. has a DNS zone. A CustomDomain that
    an LLMClient or a Proxy uses can't be deleted: the LLMClient would be deleted with it, and the Proxy would lose its
    custom host. ``deploy()`` only queues the registration, and ``undeploy()`` isn't implemented.

    The broker is initialized from ``data/custom_domain.yaml``, or from the manifest text given to :meth:`new_broker`.
    The CustomDomains are real rows, and the tasks that would change DNS are recorded, not sent.
    """

    @classmethod
    def tearDownClass(cls):
        CustomDomain.objects.filter(user_profile__account=cls.account).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("custom_domain.yaml")
        self.addCleanup(CustomDomain.objects.filter(user_profile=self.user_profile).delete)

    @property
    def SAMBrokerClass(self) -> type[SAMCustomDomainBroker]:
        return SAMCustomDomainBroker

    @property
    def broker(self) -> SAMCustomDomainBroker:
        return super().broker  # type: ignore

    def new_broker(self, manifest: str = "") -> SAMCustomDomainBroker:
        """Return a new broker for the manifest in ``data/custom_domain.yaml``, or for the given manifest text."""
        if not manifest:
            with open(self.get_data_full_filepath("custom_domain.yaml"), encoding="utf-8") as f:
                manifest = f.read()
        return SAMCustomDomainBroker(request=self.request, manifest=parse_manifest(manifest))

    def custom_domain(self) -> CustomDomain:
        return CustomDomain.objects.get(user_profile=self.user_profile, name=CUSTOM_DOMAIN_NAME)

    def use_in_llmclient(self, name: str = "test_custom_domain_dependency") -> LLMClient:
        """Create an LLMClient that uses the CustomDomain, which is deleted after the test."""
        llmclient = LLMClient.objects.create(name=name, user_profile=self.user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        # update(), rather than save(), which sends llmclient signals.
        LLMClient.objects.filter(pk=llmclient.pk).update(custom_domain=self.custom_domain())
        llmclient.refresh_from_db()
        return llmclient

    def test_broker_initialization(self):
        """The broker reads its manifest and knows its classes, but creates no CustomDomain before ``apply()``."""
        self.assertTrue(self.ready)
        self.assertEqual(self.broker.kind, "CustomDomain")
        self.assertIs(self.broker.ORMModelClass, CustomDomain)
        self.assertIsInstance(self.broker.manifest, SAMCustomDomain)
        self.assertIsNone(self.broker.custom_domain)

    def test_example_manifest(self):
        response = self.broker.example_manifest(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        SAMCustomDomain(**json.loads(response.content)["data"])

    def test_invalid_domain_name(self):
        manifest = (
            "apiVersion: smarter.sh/v1\nkind: CustomDomain\nmetadata:\n  name: bad\n  description: bad\n"
            "  version: 1.0.0\nspec:\n  config:\n    domainName: not a domain\n"
        )
        with self.assertRaises(Exception):
            _ = self.new_broker(manifest).manifest

    def test_apply(self):
        """``apply()`` creates the CustomDomain, owned by the user."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        custom_domain = self.custom_domain()
        self.assertEqual(custom_domain.domain_name, DOMAIN_NAME)
        self.assertEqual(custom_domain.description, "A custom domain for unit testing.")
        self.assertEqual(custom_domain.tags_list, ["test"])
        self.assertEqual(custom_domain.verification_status, CustomDomain.VerificationStatusChoices.NOT_VERIFIED)
        self.assertEqual(custom_domain.aws_hosted_zone_id, "")

    def test_apply_updates(self):
        """``apply()`` updates an existing CustomDomain, including its domain name if it isn't registered."""
        self.broker.apply(self.request, **self.kwargs)
        manifest = open(self.get_data_full_filepath("custom_domain.yaml"), encoding="utf-8").read()
        self.new_broker(manifest.replace(DOMAIN_NAME, "renamed-" + DOMAIN_NAME)).apply(self.request, **self.kwargs)
        self.assertEqual(self.custom_domain().domain_name, "renamed-" + DOMAIN_NAME)
        self.assertEqual(CustomDomain.objects.filter(user_profile=self.user_profile).count(), 1)

    def test_apply_refuses_to_change_a_registered_domain_name(self):
        self.broker.apply(self.request, **self.kwargs)
        CustomDomain.objects.filter(pk=self.custom_domain().pk).update(aws_hosted_zone_id="ZREGISTERED")
        manifest = open(self.get_data_full_filepath("custom_domain.yaml"), encoding="utf-8").read()
        with self.assertRaises(SAMCustomDomainBrokerError):
            self.new_broker(manifest.replace(DOMAIN_NAME, "other.example.com")).apply(self.request, **self.kwargs)
        self.assertEqual(self.custom_domain().domain_name, DOMAIN_NAME)

    def test_describe(self):
        """``describe()`` returns the manifest, with the hosted zone and the DNS records in its status."""
        self.broker.apply(self.request, **self.kwargs)
        custom_domain = self.custom_domain()
        CustomDomain.objects.filter(pk=custom_domain.pk).update(aws_hosted_zone_id="ZTEST")
        self.custom_domain().set_verification_status(CustomDomain.VerificationStatusChoices.VERIFIED)
        CustomDomainDNS.objects.create(
            custom_domain=custom_domain, record_name=DOMAIN_NAME, record_type="NS", record_value="ns-1.aws."
        )
        response = self.new_broker().describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = json.loads(response.content)["data"]
        SAMCustomDomain(**data)
        self.assertEqual(data["spec"]["config"]["domainName"], DOMAIN_NAME)
        self.assertEqual(data["status"]["awsHostedZoneId"], "ZTEST")
        self.assertEqual(data["status"]["verificationStatus"], "Verified")
        self.assertIsNotNone(data["status"]["verifiedAt"])
        self.assertEqual(data["status"]["dnsRecords"], [f"{DOMAIN_NAME} 600 NS ns-1.aws."])
        self.assertEqual(data["status"]["username"], self.user_profile.user.username)

    def test_describe_not_found(self):
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.describe(self.request, **self.kwargs)

    def test_get(self):
        self.broker.apply(self.request, **self.kwargs)
        response = self.broker.get(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        items = json.loads(response.content)["data"]["data"]["items"]
        self.assertIn(CUSTOM_DOMAIN_NAME, [item["name"] for item in items])

    def test_delete(self):
        self.broker.apply(self.request, **self.kwargs)
        response = self.new_broker().delete(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertFalse(CustomDomain.objects.filter(user_profile=self.user_profile).exists())
        with self.assertRaises(SAMBrokerNotFoundError):
            self.new_broker().delete(self.request, **self.kwargs)

    def test_dependencies(self):
        """``dependencies()`` returns a broker for the LLMClient that uses the CustomDomain."""
        self.broker.apply(self.request, **self.kwargs)
        self.assertEqual(self.new_broker().dependencies(), [])
        llmclient = self.use_in_llmclient()
        dependencies = self.new_broker().dependencies()
        self.assertEqual(len(dependencies), 1)
        self.assertIsInstance(dependencies[0], SAMLLMClientBroker)
        self.assertEqual(dependencies[0].name, llmclient.name)

    def test_delete_refused_while_used(self):
        """``delete()`` refuses a CustomDomain that an LLMClient uses, because the LLMClient would be deleted too."""
        self.broker.apply(self.request, **self.kwargs)
        llmclient = self.use_in_llmclient()
        with self.assertRaises(SAMBrokerDependenciesError) as context:
            self.new_broker().delete(self.request, **self.kwargs)
        self.assertIn(f"LLMClient {llmclient.name}", str(context.exception))
        self.assertTrue(LLMClient.objects.filter(pk=llmclient.pk).exists())
        response = self.new_broker().describe(self.request, **self.kwargs)
        dependencies = json.loads(response.content)["data"]["status"]["dependencies"]
        self.assertEqual(dependencies, [{"kind": "LLMClient", "name": llmclient.name}])

    def test_delete_refused_while_a_proxy_uses_it(self):
        """``delete()`` refuses a CustomDomain that a Proxy uses, because the Proxy would lose its custom host."""
        self.broker.apply(self.request, **self.kwargs)
        provider = Provider.objects.filter(name="openai").first()
        assert provider is not None
        proxy = Proxy.objects.create(name="test_custom_domain_proxy", user_profile=self.user_profile, provider=provider)
        self.addCleanup(Proxy.objects.filter(pk=proxy.pk).delete)
        # update(), rather than save(), so that no proxy task is queued.
        Proxy.objects.filter(pk=proxy.pk).update(custom_domain=self.custom_domain())
        dependents = {kind: list(rows) for kind, rows in SAMCustomDomainBroker.dependents(self.custom_domain())}
        self.assertEqual(dependents["Proxy"], [proxy])
        with self.assertRaises(SAMBrokerDependenciesError) as context:
            self.new_broker().delete(self.request, **self.kwargs)
        self.assertIn(f"Proxy {proxy.name}", str(context.exception))

    def test_deploy(self):
        """``deploy()`` queues the ``register_custom_domain`` task, which registers the domain with AWS."""
        self.broker.apply(self.request, **self.kwargs)
        response = self.new_broker().deploy(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.customdomain_tasks["register_custom_domain"].apply_async.assert_called_once_with(
            kwargs={"account_id": self.account.id, "domain_name": DOMAIN_NAME}
        )

    def test_deploy_not_found(self):
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.deploy(self.request, **self.kwargs)
        self.customdomain_tasks["register_custom_domain"].apply_async.assert_not_called()

    def test_not_implemented(self):
        """``undeploy()`` and ``prompt()`` are not implemented."""
        for method in (self.broker.undeploy, self.broker.prompt):
            with (
                self.subTest(method=method.__name__),
                self.assertRaises((SAMBrokerNotImplementedError, SAMBrokerError)),
            ):
                method(self.request, **self.kwargs)
