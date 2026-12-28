"""
Test the Provider manifest broker through the api/v1/cli/ commands.

See :class:`smarter.tests.cli_brokers.CliBrokerTestMixin`.
"""

from http import HTTPStatus
from unittest.mock import patch

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.backoffice.llmtool.plugin.tests.base_classes import (
    FakeWebHost,
    mock_web_host,
)
from smarter.apps.backoffice.provider.manifest.brokers.provider import (
    SAMProviderBroker,
    SAMProviderBrokerError,
)
from smarter.apps.backoffice.provider.models import (
    Provider,
    ProviderStatus,
    ProviderVerification,
)
from smarter.apps.backoffice.provider.verification import verify_provider
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.models import Secret
from smarter.tests.cli_brokers import (
    NOT_FOUND,
    NOT_IMPLEMENTED,
    CliBrokerTestMixin,
)

from .base_classes import TestProviderQueuedTasksMixin


class TestProviderBroker(CliBrokerTestMixin, ApiV1TestBase, TestProviderQueuedTasksMixin):
    """Test the Provider broker."""

    kind = SAMKinds.PROVIDER.value
    model = Provider
    name_prefix = "test_provider_broker"

    def setUp(self):
        super().setUp()
        # the Secret that the example manifest's api_key names.
        self.api_key = Secret.objects.create(
            name=f"test_provider_broker_key_{self.hash_suffix}",
            user_profile=self.user_profile,
            encrypted_value=Secret.encrypt("sk-secret"),
        )
        self.addCleanup(Secret.objects.filter(pk=self.api_key.pk).delete)

    def prepare_manifest(self, manifest):
        manifest = super().prepare_manifest(manifest)
        manifest["spec"]["provider"]["api_key"] = self.api_key.name
        return manifest

    def create_provider(self) -> Provider:
        return Provider.objects.create(
            name=self.name, user_profile=self.user_profile, base_url="https://api.example.com/v1/"
        )

    def test_get_and_delete(self):
        """Test the get and delete commands, with a Provider that the ORM creates."""
        self.create_provider()
        self.assertIn(self.name, str(self.cli("get", name=self.name)))
        self.assertIn(self.name, str(self.cli("get")))
        for command in ("deploy", "undeploy", "logs"):
            with self.subTest(command=command):
                self.cli(command, status=NOT_IMPLEMENTED, name=self.name)
        self.cli("delete", name=self.name)
        self.assertFalse(Provider.objects.filter(name=self.name).exists())

    def test_describe(self):
        """Test the describe command, with a Provider that the ORM creates."""
        self.create_provider()
        response = self.cli("describe", name=self.name)
        self.assertEqual(response["data"]["metadata"]["name"], self.name)

    def test_apply_describe_delete(self):
        super().test_apply_describe_delete()

    def test_get(self):
        super().test_get()

    def test_deploy_undeploy_logs(self):
        super().test_deploy_undeploy_logs()

    def apply_manifest(self, **fields) -> Provider:
        """Apply the example manifest, with some fields of its spec changed, and return the Provider."""
        manifest = self.prepare_manifest(self.example_manifest())
        manifest["spec"]["provider"].update(fields)
        self.cli("apply", data=manifest, with_kind=False)
        return Provider.objects.get(name=self.name)

    def run_verification(self, page: str) -> tuple[Provider, FakeWebHost]:
        """Run the task that apply queued, against a fake vendor whose web pages contain ``page``."""
        self.provider_tasks["verify_provider"].delay.assert_called_once()
        kwargs = self.provider_tasks["verify_provider"].delay.call_args.kwargs
        provider = Provider.objects.get(pk=kwargs["provider_id"])
        host = FakeWebHost()
        host.add_json(provider.connectivity_test_url, {"data": []})
        for url in (
            provider.website_url,
            provider.terms_of_service_url,
            provider.docs_url,
            provider.privacy_policy_url,
        ):
            if url:
                host.add_html(url, page)
        with mock_web_host(host):
            verify_provider(**kwargs)
        self.forget_provider_tasks()
        return Provider.objects.get(pk=provider.pk), host

    def test_the_example_manifest_names_a_secret(self):
        """The example's api key is the name of a Secret, never a key, and its connectivity test path is a path."""
        spec = self.example_manifest()["spec"]["provider"]
        self.assertEqual(spec["api_key"], "acme_api_key")
        self.assertEqual(spec["connectivity_test_path"], "/models")

    def test_apply_verifies_and_activates(self):
        """A new Provider is inactive until the verification that apply requests passes, which activates it."""
        provider = self.apply_manifest()
        self.assertEqual(provider.status, ProviderStatus.VERIFYING)
        self.assertFalse(provider.is_active)
        self.assertTrue(provider.tos_accepted)
        self.assertIsNotNone(provider.contact_email_verified)
        self.assertIsNotNone(provider.support_email_verified)

        provider, host = self.run_verification("<html>Terms of Service, Documentation, Privacy Policy</html>")
        self.assertEqual(provider.status, ProviderStatus.VERIFIED)
        self.assertTrue(provider.is_active)
        self.assertEqual(host.requested[0], "https://api.acme-llm.com/v1/models")

    def test_apply_with_only_the_api(self):
        """A manifest without the optional urls, emails and logo gives a Provider that is verified all the same."""
        optional = ("logo", "website_url", "contact_email", "support_email", "terms_of_service_url", "docs_url")
        self.apply_manifest(**dict.fromkeys((*optional, "privacy_policy_url")))
        provider, host = self.run_verification("")
        self.assertTrue(provider.is_active)
        self.assertEqual(host.requested, ["https://api.acme-llm.com/v1/models"])

    def test_apply_fails_verification(self):
        """A Provider whose pages aren't what they should be stays inactive, and applying it again verifies it again."""
        self.apply_manifest()
        provider, _ = self.run_verification("<html>Not found</html>")
        self.assertEqual(provider.status, ProviderStatus.FAILED)
        self.assertFalse(provider.is_active)
        status = self.cli("describe", name=self.name)["data"]["status"]
        self.assertFalse(status["canActivate"])
        self.apply_manifest()
        self.provider_tasks["verify_provider"].delay.assert_called_once()

    def test_apply_again(self):
        """A verified Provider is verified again only when a field that the checks read changes, and stays active."""
        self.apply_manifest()
        provider, _ = self.run_verification("<html>Terms of Service, Documentation, Privacy Policy</html>")
        accepted_at = provider.tos_accepted_at

        self.apply_manifest(description="another description")
        self.provider_tasks["verify_provider"].delay.assert_not_called()

        provider = self.apply_manifest(base_url="https://api2.acme-llm.com/v1/")
        self.provider_tasks["verify_provider"].delay.assert_called_once()
        self.assertTrue(provider.is_active)
        self.assertEqual(provider.tos_accepted_at, accepted_at)
        # the results of the old address's checks are gone, so none of them is skipped.
        self.assertFalse(ProviderVerification.objects.filter(provider=provider).exists())

    def test_apply_to_a_suspended_provider(self):
        """A Provider that an admin suspended is updated, but not verified, so its status is kept."""
        self.apply_manifest().suspend()
        self.forget_provider_tasks()
        provider = self.apply_manifest(description="another description")
        self.assertEqual(provider.status, ProviderStatus.SUSPENDED)
        self.provider_tasks["verify_provider"].delay.assert_not_called()

    def test_apply_with_an_unknown_api_key(self):
        """Test that applying a Provider whose api key names no Secret is a 404, and creates nothing."""
        manifest = self.prepare_manifest(self.example_manifest())
        manifest["spec"]["provider"]["api_key"] = f"no_such_secret_{self.hash_suffix}"
        self.cli("apply", data=manifest, with_kind=False, status=NOT_FOUND)
        self.assertFalse(Provider.objects.filter(name=self.name).exists())

    def test_get_failure(self):
        """Test that a Provider that can't be converted to a manifest fails the get command."""
        self.create_provider()
        with patch.object(SAMProviderBroker, "django_orm_to_manifest_dict", side_effect=RuntimeError("broken")):
            self.cli("get", name=self.name, status=(HTTPStatus.BAD_REQUEST, HTTPStatus.INTERNAL_SERVER_ERROR))

    def test_error_message(self):
        error = SAMProviderBrokerError(message="x", thing="Provider")
        self.assertEqual(error.get_formatted_err_message, "Smarter API Provider Manifest Broker Error")
