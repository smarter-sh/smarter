"""
Test :func:`smarter.apps.core.infrastructure.services.is_taskable`.

The infrastructure services are mocks, so no provider is contacted.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.core.infrastructure.services import is_taskable
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.apps.core.infrastructure.services"


class TestIsTaskable(SmarterTestBase):
    """
    Test whether the platform may start the Celery tasks that change DNS and ingresses.

    Such a task can succeed only if the platform has a working cloud provider and DNS service, so it checks this first.
    The cloud's certificate service does not matter, because cert-manager issues the certificates. Each case replaces
    the infrastructure services with a mock from :meth:`infrastructure`.
    """

    def infrastructure(self, ready=True, dns=True, certificates=True) -> MagicMock:
        """
        Return a mock of the infrastructure services.

        :param ready: Whether the cloud provider is ready.
        :param dns: Whether the DNS service is ready.
        :param certificates: Whether the cloud's certificate service is ready, which no task needs.
        :returns: The mock.
        """
        infrastructure = MagicMock()
        infrastructure.ready = ready
        infrastructure.dns.ready = dns
        infrastructure.certificates.ready = certificates
        return infrastructure

    def test_is_taskable(self):
        """The tasks may run only if the provider and DNS are both ready, whatever the certificate service's state."""
        for kwargs, expected in (
            ({}, True),
            ({"ready": False}, False),
            ({"dns": False}, False),
            ({"certificates": False}, True),
        ):
            with self.subTest(**kwargs):
                with patch(f"{MODULE}.infrastructure", self.infrastructure(**kwargs)):
                    self.assertEqual(is_taskable(), expected)
