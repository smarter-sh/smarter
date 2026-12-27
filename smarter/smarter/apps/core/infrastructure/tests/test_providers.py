"""Test the registry of cloud providers, the ``infrastructure`` facade and the in-memory provider."""

from unittest.mock import patch

from smarter.apps.core.infrastructure import providers
from smarter.apps.core.infrastructure.const import CloudProviders
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureConfigurationError,
    InfrastructureNotReadyError,
)
from smarter.apps.core.infrastructure.providers.aws import AWSProvider
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.infrastructure.services.kubernetes import (
    KubectlKubernetesService,
)
from smarter.apps.core.infrastructure.signals import (
    infrastructure_authenticated,
    infrastructure_authentication_failed,
)

from .base import InfrastructureTestBase

PROVIDERS = "smarter.apps.core.infrastructure.providers"


class TestProviderRegistry(InfrastructureTestBase):
    """
    Test how the platform selects its cloud provider.

    Providers are registered by name, and the setting ``platform_cloud_provider`` selects one, which is created once. An
    unknown name raises an error that contains it. Support for another cloud requires only that its provider is
    registered. ``setUp()`` removes the provider that the base class installed, and the tests patch the settings.
    """

    def setUp(self):
        super().setUp()
        providers.configure_provider(None)

    def test_registered_providers(self):
        self.assertIn(CloudProviders.AWS, providers.registered_providers())
        self.assertIn(CloudProviders.MEMORY, providers.registered_providers())

    def test_selected_by_setting(self):
        with patch(f"{PROVIDERS}.smarter_settings") as settings:
            settings.platform_cloud_provider = "memory"
            provider = providers.get_provider()
            self.assertIsInstance(provider, InMemoryProvider)
            self.assertIs(providers.get_provider(), provider)
        providers.configure_provider(None)
        with patch(f"{PROVIDERS}.smarter_settings") as settings:
            settings.platform_cloud_provider = "aws"
            self.assertIsInstance(providers.get_provider(), AWSProvider)

    def test_unsupported_provider(self):
        with patch(f"{PROVIDERS}.smarter_settings") as settings:
            settings.platform_cloud_provider = "azure"
            with self.assertRaises(InfrastructureConfigurationError) as context:
                providers.get_provider()
        self.assertIn("azure", str(context.exception))

    def test_register_provider(self):
        """A newly registered provider can be selected by its name, without a change to the platform."""
        providers.register_provider("test-cloud", InMemoryProvider)
        self.addCleanup(providers._registry.pop, "test-cloud", None)  # pylint: disable=protected-access
        with patch(f"{PROVIDERS}.smarter_settings") as settings:
            settings.platform_cloud_provider = "test-cloud"
            self.assertIsInstance(providers.get_provider(), InMemoryProvider)

    def test_configure_provider(self):
        provider = InMemoryProvider()
        providers.configure_provider(lambda: provider)
        self.assertIs(providers.get_provider(), provider)
        self.assertIs(infrastructure.provider, provider)


class TestFacade(InfrastructureTestBase):
    """
    Test ``infrastructure``, the object through which the platform uses all its infrastructure services.

    It returns the DNS and certificate services of the current provider, and a Kubernetes service that uses that
    provider. It is ready if the provider is ready. The provider is the in-memory one.
    """

    def test_services(self):
        self.assertIs(infrastructure.provider, self.provider)
        self.assertTrue(infrastructure.ready)
        self.assertIs(infrastructure.dns, self.provider.dns)
        self.assertIs(infrastructure.certificates, self.provider.certificates)
        kubernetes = infrastructure.kubernetes
        assert isinstance(kubernetes, KubectlKubernetesService)
        self.assertIs(kubernetes.provider, self.provider)
        self.provider.ready = False
        self.assertFalse(infrastructure.ready)


class TestInMemoryProvider(InfrastructureTestBase):
    """
    Test the in-memory provider, and the authentication signals that every provider sends.

    The in-memory provider replaces a cloud in the tests and in local development, so it has an identity and a cluster,
    and can be made unavailable with its ``ready`` attribute. Every provider sends a signal only when its authentication
    changes.
    """

    def test_identity(self):
        self.assertEqual(self.provider.name, CloudProviders.MEMORY)
        self.assertEqual(self.provider.account_id, "000000000000")
        self.assertEqual(self.provider.sdk_version, "memory")
        self.assertEqual(self.provider.get_kubernetes_cluster_info()["status"], "ACTIVE")
        self.assertTrue(self.provider.update_kubeconfig())
        self.assertEqual(str(self.provider), "memory.provider")

    def test_not_ready(self):
        self.provider.ready = False
        self.assertIsNone(self.provider.identity)
        self.assertIsNone(self.provider.account_id)
        self.assertFalse(self.provider.update_kubeconfig())
        with self.assertRaises(InfrastructureNotReadyError):
            self.provider.get_kubernetes_cluster_info()

    def test_authentication_signals_on_change(self):
        """The authentication signals are sent when the state changes, and not on every check."""
        events = self.capture(infrastructure_authenticated, infrastructure_authentication_failed)
        provider = InMemoryProvider()
        for _ in range(3):
            self.assertTrue(provider.ready)
        provider.ready = False
        for _ in range(3):
            self.assertFalse(provider.ready)
        provider.ready = True
        self.assertTrue(provider.ready)
        self.assertEqual(
            [signal for signal, _ in events],
            [infrastructure_authenticated, infrastructure_authentication_failed, infrastructure_authenticated],
        )
        self.assertEqual(self.sent(events, infrastructure_authenticated)[0]["identity"]["Account"], "000000000000")
