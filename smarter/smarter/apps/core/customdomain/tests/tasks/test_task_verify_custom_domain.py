"""
Test :mod:`smarter.apps.core.customdomain.tasks.verify_custom_domain`.

The tests call the task directly, so it runs in this process. The infrastructure services, the DNS queries and the email
are mocked.
"""

from unittest.mock import MagicMock, patch

import dns.resolver

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.exceptions import CustomDomainTaskError
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.signals import (
    custom_domain_verification_status_changed,
    custom_domain_verified,
)
from smarter.apps.core.customdomain.tasks.verify_custom_domain import (
    _attempts_text,
    _ns_records_verified,
    _verification_blocker,
    verify_custom_domain,
)
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)
from smarter.apps.core.infrastructure.services.dns import DNSZone
from smarter.apps.frontoffice.llmclient.models import LLMClient

MODULE = "smarter.apps.core.customdomain.tasks.verify_custom_domain"
Status = CustomDomain.VerificationStatusChoices


class TestVerifyCustomDomain(TestAccountMixin, TestCustomDomainQueuedTasksMixin):
    """
    Test how the task verifies a custom domain, records its status, and notifies its owner.

    A domain is ready for use when its NS records are delegated to its DNS zone, and its ClusterIssuer, which issues the
    TLS certificates of its hosts, is ready. An organization may take days to change its NS records, so each run checks
    once and then queues the next check. The domain becomes Verified when both conditions hold, and Failed after the
    last attempt. Either result is emailed to the contacts of the domain's account.

    :meth:`setUp` creates a CustomDomain with a hosted zone, and replaces the infrastructure services, the email and the
    ClusterIssuer functions with mocks. :attr:`apply_async` records the checks that the task queues. Most tests patch
    ``_verification_blocker()``, which returns the reason that a domain isn't ready, or None; others call it directly.
    """

    is_taskable: MagicMock
    infrastructure: MagicMock
    AccountContact: MagicMock
    apply_cluster_issuer: MagicMock
    cluster_issuer_ready: MagicMock

    def setUp(self):
        super().setUp()
        self.hosted_zone_id = f"ZTEST{self.hash_suffix}".upper()
        self.domain_name = f"test-{self.hash_suffix}.example.com".lower()
        self.domain = CustomDomain.objects.create(
            user_profile=self.user_profile,
            aws_hosted_zone_id=self.hosted_zone_id,
            domain_name=self.domain_name,
        )
        self.addCleanup(CustomDomain.objects.filter(pk=self.domain.pk).delete)

        infrastructure = MagicMock()
        infrastructure.dns.get_zone_by_id.return_value = DNSZone(id=self.hosted_zone_id, name=self.domain_name)
        infrastructure.dns.get_name_servers.return_value = ["ns-1.awsdns.com"]
        for target, value in (
            ("is_taskable", MagicMock(return_value=True)),
            ("infrastructure", infrastructure),
            ("AccountContact", MagicMock()),
            # the domain's ClusterIssuer: nothing reaches a cluster.
            ("apply_cluster_issuer", MagicMock()),
            ("cluster_issuer_ready", MagicMock(return_value=True)),
        ):
            patcher = patch(f"{MODULE}.{target}", value)
            setattr(self, target, patcher.start())
            self.addCleanup(patcher.stop)
        self.apply_async = self.customdomain_tasks["verify_custom_domain"].apply_async

    def refreshed(self) -> CustomDomain:
        return CustomDomain.objects.get(pk=self.domain.pk)

    # -------------------------------------------------------------------------
    # the task
    # -------------------------------------------------------------------------
    def test_not_verified_checks_again(self):
        """A domain that isn't ready becomes Verifying, stores the reason, and is checked again after the interval."""
        with patch(f"{MODULE}._verification_blocker", return_value="The NS records are not delegated yet."):
            self.assertIsNone(verify_custom_domain(self.hosted_zone_id, sleep_interval=60, max_attempts=3))
        self.apply_async.assert_called_once()
        kwargs = self.apply_async.call_args.kwargs
        self.assertEqual((kwargs["kwargs"]["attempt"], kwargs["countdown"]), (1, 60))
        domain = self.refreshed()
        self.assertEqual(domain.verification_status, Status.VERIFYING)
        self.assertEqual(domain.verification_message, "The NS records are not delegated yet.")
        self.assertIsNone(domain.verified_at)
        self.AccountContact.send_email_to_account.assert_not_called()

    def test_verified_notifies_the_owner(self):
        """A domain that is ready becomes Verified, with the time, and its account's contacts are emailed."""
        with patch(f"{MODULE}._verification_blocker", return_value=None):
            self.assertTrue(verify_custom_domain(self.hosted_zone_id))
        domain = self.refreshed()
        self.assertEqual(domain.verification_status, Status.VERIFIED)
        self.assertTrue(domain.is_verified)
        self.assertIsNotNone(domain.verified_at)
        self.assertEqual(domain.verification_message, "")
        self.assertIn(self.domain_name, CustomDomain.get_verified_domains())
        # the domain's owner is notified, although no llmclient uses the domain.
        self.assertFalse(LLMClient.objects.filter(custom_domain=self.domain).exists())
        self.AccountContact.send_email_to_account.assert_called_once()
        self.assertEqual(self.AccountContact.send_email_to_account.call_args.kwargs["account"], self.account)

    def test_verified_tells_the_resources_that_serve_on_it(self):
        """
        A verified domain sends ``custom_domain_verified``, with its id, to the resources that are served on it.

        The customdomain app doesn't import those resources. For example, the llmclient app's receiver deploys the
        LLMClient that uses the domain.
        """
        received: list[int] = []

        def receiver(sender, custom_domain_id, **kwargs):
            received.append(custom_domain_id)

        custom_domain_verified.connect(receiver, weak=False)
        self.addCleanup(custom_domain_verified.disconnect, receiver)
        with patch(f"{MODULE}._verification_blocker", return_value=None):
            self.assertTrue(verify_custom_domain(self.hosted_zone_id))
        self.assertEqual(received, [self.domain.pk])

    def test_a_new_status_is_signaled(self):
        """Each new status sends ``custom_domain_verification_status_changed``, as no ``post_save`` is sent."""
        received: list[str] = []

        def receiver(sender, custom_domain_id, verification_status, **kwargs):
            received.append(verification_status)

        custom_domain_verification_status_changed.connect(receiver, weak=False)
        self.addCleanup(custom_domain_verification_status_changed.disconnect, receiver)
        self.domain.set_verification_status(Status.VERIFYING, "Verification has started.")
        self.domain.set_verification_status(Status.VERIFIED)
        self.assertEqual(received, [Status.VERIFYING, Status.VERIFIED])

    def test_failure_after_last_attempt_notifies_the_owner(self):
        """A domain that isn't ready at the last check becomes Failed, and the email has the reason."""
        with patch(f"{MODULE}._verification_blocker", return_value="The certificate issuer is not ready yet."):
            self.assertFalse(verify_custom_domain(self.hosted_zone_id, sleep_interval=600, max_attempts=10, attempt=9))
        self.apply_async.assert_not_called()
        domain = self.refreshed()
        self.assertEqual(domain.verification_status, Status.FAILED)
        self.assertEqual(domain.verification_message, "The certificate issuer is not ready yet.")
        kwargs = self.AccountContact.send_email_to_account.call_args.kwargs
        self.assertIn("Failure", kwargs["subject"])
        self.assertIn("The certificate issuer is not ready yet.", kwargs["body"])
        self.assertIn("We made 10 attempts over a period of 1 hour and 30 minutes to verify", kwargs["body"])

    def test_the_description_of_the_attempts(self):
        """The email has the time between the first check and the last, whatever their interval."""
        self.assertEqual(_attempts_text(48, 1800), "48 attempts over a period of 23 hours and 30 minutes")
        self.assertEqual(_attempts_text(3, 1800), "3 attempts over a period of 1 hour")
        self.assertEqual(_attempts_text(2, 60), "2 attempts over a period of 1 minute")
        self.assertEqual(_attempts_text(1, 1800), "1 attempt")

    def test_an_interval_of_more_than_a_day_is_one_check(self):
        """A domain whose checks are more than 24 hours apart is checked once."""
        with patch(f"{MODULE}._verification_blocker", return_value="The NS records are not delegated yet."):
            self.assertFalse(verify_custom_domain(self.hosted_zone_id, sleep_interval=200000))
        self.apply_async.assert_not_called()
        body = self.AccountContact.send_email_to_account.call_args.kwargs["body"]
        self.assertIn("We made 1 attempt to verify the domain.", body)

    def test_verified_domain_stays_verified_while_it_is_checked_again(self):
        """A Verified domain that is checked again stays Verified until its last attempt fails."""
        self.domain.set_verification_status(Status.VERIFIED)
        verified_at = self.refreshed().verified_at
        with patch(f"{MODULE}._verification_blocker", return_value="The certificate issuer is not ready yet."):
            self.assertIsNone(verify_custom_domain(self.hosted_zone_id, max_attempts=3))
        domain = self.refreshed()
        self.assertEqual(domain.verification_status, Status.VERIFIED)
        self.assertEqual(domain.verified_at, verified_at)

    def test_unregistered_domain_fails_at_once(self):
        """A custom domain without a DNS zone fails without a call to the DNS service or another check."""
        unregistered = CustomDomain.objects.create(
            user_profile=self.user_profile, name="unregistered", domain_name=f"unregistered-{self.domain_name}"
        )
        self.addCleanup(CustomDomain.objects.filter(pk=unregistered.pk).delete)
        self.assertFalse(verify_custom_domain(custom_domain_id=unregistered.pk))
        unregistered.refresh_from_db()
        self.assertEqual(unregistered.verification_status, Status.FAILED)
        self.assertIn("no DNS zone", unregistered.verification_message)
        self.infrastructure.dns.get_zone_by_id.assert_not_called()
        self.apply_async.assert_not_called()

    def test_registered_domain_by_id(self):
        """A custom domain with a hosted zone is verified by its id, as by its hosted zone."""
        with patch(f"{MODULE}._verification_blocker", return_value=None):
            self.assertTrue(verify_custom_domain(custom_domain_id=self.domain.pk))
        self.infrastructure.dns.get_zone_by_id.assert_called_once_with(self.hosted_zone_id)
        self.assertEqual(self.refreshed().verification_status, Status.VERIFIED)

    def test_unknown_domain_id(self):
        self.assertFalse(verify_custom_domain(custom_domain_id=999999999))

    # -------------------------------------------------------------------------
    # the verification steps
    # -------------------------------------------------------------------------
    def test_ns_records_not_delegated(self):
        with patch(f"{MODULE}._ns_records_verified", return_value=False):
            blocker = _verification_blocker(self.hosted_zone_id, self.domain_name, None)
        assert blocker is not None
        self.assertIn("not delegated", blocker)
        self.assertIn("ns-1.awsdns.com", blocker)

    def test_issuer_not_ready(self):
        """When the domain is delegated, its ClusterIssuer is created for its zone, and must be ready."""
        self.cluster_issuer_ready.return_value = False
        with patch(f"{MODULE}._ns_records_verified", return_value=True):
            blocker = _verification_blocker(self.hosted_zone_id, self.domain_name, None)
        assert blocker is not None
        self.assertIn("certificate issuer", blocker)
        self.apply_cluster_issuer.assert_called_once_with(self.domain_name, self.hosted_zone_id)

    def test_issuer_ready(self):
        """A domain whose NS records are delegated, and whose ClusterIssuer is ready, is ready for use."""
        with patch(f"{MODULE}._ns_records_verified", return_value=True):
            self.assertIsNone(_verification_blocker(self.hosted_zone_id, self.domain_name, None))
        self.apply_cluster_issuer.assert_called_once_with(self.domain_name, self.hosted_zone_id)
        self.cluster_issuer_ready.assert_called_once_with(self.domain_name)

    def test_no_issuer_before_the_delegation(self):
        """No ClusterIssuer is created before the delegation, because it couldn't answer challenges in the zone."""
        with patch(f"{MODULE}._ns_records_verified", return_value=False):
            _verification_blocker(self.hosted_zone_id, self.domain_name, None)
        self.apply_cluster_issuer.assert_not_called()

    def test_issuer_step_off(self):
        """On a platform that doesn't create issuers, the delegation alone verifies the domain."""
        settings = MagicMock(app_customdomain_tasks_create_cluster_issuer=False)
        with (
            patch(f"{MODULE}._ns_records_verified", return_value=True),
            patch(f"{MODULE}.smarter_settings", settings),
        ):
            self.assertIsNone(_verification_blocker(self.hosted_zone_id, self.domain_name, None))
        self.apply_cluster_issuer.assert_not_called()
        self.cluster_issuer_ready.assert_not_called()

    # -------------------------------------------------------------------------
    # preconditions and the individual checks
    # -------------------------------------------------------------------------
    def test_not_taskable(self):
        self.is_taskable.return_value = False
        self.assertFalse(verify_custom_domain(self.hosted_zone_id))

    def test_missing_zone_raises(self):
        self.infrastructure.dns.get_zone_by_id.return_value = None
        with self.assertRaises(CustomDomainTaskError):
            verify_custom_domain(self.hosted_zone_id)

    def test_hosted_zone_that_is_not_a_custom_domain(self):
        """A hosted zone that no custom domain has is verified, and no email is sent."""
        with patch(f"{MODULE}._verification_blocker", return_value=None):
            self.assertTrue(verify_custom_domain(f"ZOTHER{self.hash_suffix}".upper()))
        self.AccountContact.send_email_to_account.assert_not_called()

    def ns_records_verified_with(self, **query_kwargs) -> bool:
        with patch(f"{MODULE}.dns.resolver.query", **query_kwargs):
            return _ns_records_verified(self.hosted_zone_id, self.domain_name, None)

    def test_ns_records_delegated(self):
        """A name server matches regardless of its case and of a trailing dot."""
        rdata = MagicMock()
        rdata.to_text.return_value = "NS-1.awsdns.com."
        self.assertTrue(self.ns_records_verified_with(return_value=[rdata]))

    def test_ns_records_delegated_elsewhere(self):
        rdata = MagicMock()
        rdata.to_text.return_value = "ns.elsewhere.com."
        self.assertFalse(self.ns_records_verified_with(return_value=[rdata]))

    def test_ns_records_query_failures(self):
        for error in (dns.resolver.NXDOMAIN(), dns.resolver.Timeout(), RuntimeError("boom")):
            with self.subTest(error=type(error).__name__):
                self.assertFalse(self.ns_records_verified_with(side_effect=error))
