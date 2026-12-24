"""
Test :func:`smarter.apps.core.infrastructure.services.is_taskable`.

The infrastructure services are mocked: nothing is read.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.core.infrastructure.services import is_taskable
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.apps.core.infrastructure.services"


class TestIsTaskable(SmarterTestBase):
    """Test is_taskable()."""

    def infrastructure(self, ready=True, dns=True, certificates=True) -> MagicMock:
        """
        Return stand-in infrastructure services.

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
        """A request is taskable only when the provider and DNS are both ready: certificates come from cert-manager."""
        for kwargs, expected in (
            ({}, True),
            ({"ready": False}, False),
            ({"dns": False}, False),
            ({"certificates": False}, True),
        ):
            with self.subTest(**kwargs):
                with patch(f"{MODULE}.infrastructure", self.infrastructure(**kwargs)):
                    self.assertEqual(is_taskable(), expected)
