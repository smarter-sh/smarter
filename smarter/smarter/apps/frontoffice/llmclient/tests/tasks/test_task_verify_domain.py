"""
Test :mod:`smarter.apps.frontoffice.llmclient.tasks.verify_domain`.

The DNS service and DNS resolution are mocked.
"""

from unittest.mock import MagicMock, patch

import dns.resolver

from smarter.apps.core.infrastructure.services.dns import DNSRecord, DNSZone
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tasks.verify_domain import (
    DomainCheck,
    check_domain,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.apps.frontoffice.llmclient.tasks.verify_domain"
DOMAIN = "example.3141-5926-5359.api.example.com"


class TestCheckDomain(SmarterTestBase):
    """Test one check of a domain, and the signals that it sends."""

    def setUp(self):
        super().setUp()
        self.infrastructure = MagicMock()
        patcher = patch(f"{MODULE}.infrastructure", self.infrastructure)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_check_domain(self):
        """Test the three results of one check: a missing record, a domain that does not resolve yet, and one that does."""
        dns_service = self.infrastructure.dns
        dns_service.get_record.return_value = None
        self.assertEqual(check_domain(DOMAIN, hosted_zone_id="Z1"), DomainCheck.MISSING)

        dns_service.get_record.return_value = DNSRecord(name=DOMAIN, type="A", values=["1.2.3.4"])
        for error in (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.Timeout):
            with self.subTest(error=error.__name__), patch(f"{MODULE}.dns.resolver.query", side_effect=error):
                self.assertEqual(check_domain(DOMAIN, hosted_zone_id="Z1"), DomainCheck.PENDING)

        record = MagicMock()
        record.to_text.return_value = "1.2.3.4"
        with patch(f"{MODULE}.dns.resolver.query", return_value=[record]):
            self.assertEqual(check_domain(DOMAIN, hosted_zone_id="Z1"), DomainCheck.VERIFIED)

    def test_check_domain_signals_carry_the_llmclient(self):
        """Test that the record type is resolved, and that the signals carry the llmclient, which their receivers log."""
        llmclient = LLMClient(name="check_domain_signals")
        self.infrastructure.dns.get_record.return_value = DNSRecord(name=DOMAIN, type="A", values=["1.2.3.4"])
        record = MagicMock()
        record.to_text.return_value = "1.2.3.4"
        for signal, outcome in (("llmclient_dns_verified", [record]), ("llmclient_dns_failed", dns.resolver.NoAnswer)):
            with (
                self.subTest(signal=signal),
                patch(f"{MODULE}.{signal}") as sent,
                patch(f"{MODULE}.dns.resolver.query", side_effect=[outcome]) as query,
            ):
                check_domain(DOMAIN, hosted_zone_id="Z1", llmclient=llmclient)
                query.assert_called_once_with(DOMAIN, "A")
                self.assertIs(sent.send.call_args.kwargs["llmclient"], llmclient)

    def test_check_domain_in_the_api_domain_zone(self):
        """Test that, without a zone, the record is looked up in the zone of the environment's API domain."""
        dns_service = self.infrastructure.dns
        dns_service.get_zone.return_value = None
        self.assertEqual(check_domain(DOMAIN), DomainCheck.MISSING)
        dns_service.get_record.assert_not_called()

        dns_service.get_zone.return_value = DNSZone(id="ZAPI", name="api.example.com")
        dns_service.get_record.return_value = None
        self.assertEqual(check_domain(DOMAIN), DomainCheck.MISSING)
        dns_service.get_record.assert_called_once_with("ZAPI", DOMAIN, "A")
