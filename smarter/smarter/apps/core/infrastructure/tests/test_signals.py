"""Test the base class of the services, the receivers of its signals, and the ledger that they maintain."""

from unittest.mock import patch

from django.test import RequestFactory

from smarter.apps.core.account.admin.site import smarter_restricted_admin_site
from smarter.apps.core.infrastructure.admin import InfrastructureResourceAdmin
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureConfigurationError,
    InfrastructureNotReadyError,
    SmarterInfrastructureError,
)
from smarter.apps.core.infrastructure.models import InfrastructureResource
from smarter.apps.core.infrastructure.services import refuse_in_unit_tests
from smarter.apps.core.infrastructure.services.base import InfrastructureService
from smarter.apps.core.infrastructure.signals import (
    billable_resource_created,
    billable_resource_creating,
    billable_resource_destroyed,
    billable_resource_destroying,
    email_failed,
    email_sent,
    infrastructure_authenticated,
    infrastructure_authentication_failed,
    infrastructure_connected,
    infrastructure_connection_failed,
    infrastructure_operation_failed,
    resource_applied,
    resource_created,
    resource_destroyed,
)
from smarter.lib.unittest import running_unit_tests

from .base import InfrastructureTestBase

RECEIVERS = "smarter.apps.core.infrastructure.receivers"


class FakeService(InfrastructureService):
    """
    A minimal infrastructure service, without operations, for testing its base class.

    Its name is ``fake`` and its provider is ``test``. The tests also use this class as the sender of signals.

    :param ready: Whether the service is ready.
    """

    service_name = "fake"

    def __init__(self, ready: bool = True):
        super().__init__(provider_name="test")
        self._ready = ready

    @property
    def ready(self) -> bool:
        return self._ready


class TestInfrastructureService(InfrastructureTestBase):
    """
    Test the behavior that every infrastructure service inherits.

    A service refuses to run in unit tests, so that no test changes real infrastructure. It raises an exception if it is
    not ready, reports its connection only when that changes, and converts the errors of a cloud's SDK to the platform's
    own. It sends signals when it creates or destroys a resource. The tests use :class:`FakeService`, and record its
    signals.
    """

    def test_refuse_in_unit_tests(self):
        self.assertTrue(running_unit_tests())
        with self.assertRaises(InfrastructureConfigurationError):
            refuse_in_unit_tests("the moon")
        refuse_in_unit_tests("the moon", allow_in_tests=True)

    def test_require_ready(self):
        FakeService().require_ready()
        with self.assertRaises(InfrastructureNotReadyError):
            FakeService(ready=False).require_ready()
        self.assertEqual(str(FakeService()), "test.fake")
        self.assertEqual(repr(FakeService()), "<FakeService provider=test service=fake>")

    def test_connection_state(self):
        events = self.capture(infrastructure_connected, infrastructure_connection_failed)
        service = FakeService()
        for connected in (True, True, False, False, True):
            service.connection_state(connected, error="down")
        self.assertEqual(
            [signal for signal, _ in events],
            [infrastructure_connected, infrastructure_connection_failed, infrastructure_connected],
        )
        self.assertEqual(self.sent(events, infrastructure_connection_failed)[0]["error"], "down")

    def test_resource_lifecycle_signals(self):
        """A billable resource sends a signal before and after each change, and any other resource only after."""
        events = self.capture(
            billable_resource_creating, billable_resource_created, resource_created,
            billable_resource_destroying, billable_resource_destroyed, resource_destroyed,
        )  # fmt: skip
        service = FakeService()
        for billable in (True, False):
            resource = service.creating_resource("thing", f"name-{billable}", billable=billable)
            service.created_resource(resource, resource_id="id-1")
            resource = service.destroying_resource("thing", f"name-{billable}", "id-1", billable=billable)
            service.destroyed_resource(resource)
        self.assertEqual(
            [signal for signal, _ in events],
            [
                billable_resource_creating,
                billable_resource_created,
                billable_resource_destroying,
                billable_resource_destroyed,
                resource_created,
                resource_destroyed,
            ],
        )
        for _, kwargs in events:
            self.assertEqual((kwargs["service"], kwargs["provider"], kwargs["sender"]), ("fake", "test", FakeService))

    def test_operation(self):
        events = self.capture(infrastructure_operation_failed)
        service = FakeService()
        with service.operation("ok"):
            pass
        with self.assertRaises(SmarterInfrastructureError) as context:
            with service.operation("boom"):
                raise ValueError("sdk error")
        self.assertIsInstance(context.exception.__cause__, ValueError)
        with self.assertRaises(InfrastructureNotReadyError):
            with service.operation("not_ready"):
                raise InfrastructureNotReadyError("not ready")
        self.assertEqual(
            [e["operation"] for e in self.sent(events, infrastructure_operation_failed)], ["boom", "not_ready"]
        )


class TestReceivers(InfrastructureTestBase):
    """
    Test what happens when a service sends a signal: it is logged, and the ledger is updated.

    The ledger, :class:`~smarter.apps.core.infrastructure.models.InfrastructureResource`, has one active row for each
    resource that exists, and keeps the rows of those that were destroyed. An error in the ledger is logged, and never
    fails the operation that sent the signal. Email addresses, account ids and cloud ids are masked in the log. The
    tests send the signals themselves, with :meth:`send`, and patch the receivers' logger.
    """

    def send(self, signal, **kwargs):
        """
        Send a signal as the DNS service of the provider ``test`` would.

        :param signal: The signal.
        :param kwargs: The signal's own arguments, e.g. ``resource_type``.
        """
        signal.send(sender=FakeService, service="dns", provider="test", **kwargs)

    def test_ledger(self):
        resource = {"resource_type": "dns.zone", "resource_name": "ledger.example.com"}
        self.send(billable_resource_creating, **resource)
        self.send(billable_resource_created, resource_id="Z1", **resource)
        row = InfrastructureResource.objects.get(provider="test", **resource)
        self.assertEqual((row.status, row.billable, row.resource_id, row.service), ("active", True, "Z1", "dns"))
        self.assertIn("ledger.example.com", str(row))

        # created again, e.g. an update, is the same row.
        self.send(billable_resource_created, resource_id="Z1", **resource)
        self.assertEqual(InfrastructureResource.objects.filter(provider="test", **resource).count(), 1)

        self.send(billable_resource_destroying, resource_id="Z1", **resource)
        self.send(billable_resource_destroyed, resource_id="Z1", **resource)
        row.refresh_from_db()
        self.assertEqual(row.status, InfrastructureResource.Status.DESTROYED)
        self.assertIsNotNone(row.destroyed_at)

        # re-created after it was destroyed, it is a new row.
        self.send(billable_resource_created, resource_id="Z2", **resource)
        self.assertEqual(InfrastructureResource.objects.filter(provider="test", **resource).count(), 2)

    def test_ledger_of_unbillable_resources(self):
        resource = {"resource_type": "dns.record", "resource_name": "www.ledger.example.com A"}
        self.send(resource_created, resource_id="Z1", **resource)
        self.assertFalse(InfrastructureResource.objects.get(provider="test", **resource).billable)
        self.send(resource_destroyed, resource_id="Z1", **resource)
        self.assertEqual(InfrastructureResource.objects.get(provider="test", **resource).status, "destroyed")

    def test_destroyed_resource_that_the_ledger_does_not_know(self):
        """A destroyed resource without a row, e.g. one older than the ledger, is recorded as destroyed."""
        resource = {"resource_type": "dns.record", "resource_name": "old.ledger.example.com A"}
        self.send(resource_destroyed, resource_id=None, **resource)
        row = InfrastructureResource.objects.get(provider="test", **resource)
        self.assertEqual((row.status, row.resource_id), ("destroyed", ""))

    def test_ledger_failure_does_not_fail_the_operation(self):
        with patch.object(InfrastructureResource, "record_created", side_effect=RuntimeError("database down")):
            with patch(f"{RECEIVERS}.logger") as logger:
                self.send(resource_created, resource_type="dns.record", resource_name="x", resource_id="Z1")
        logger.error.assert_called_once()

    def test_logged(self):
        """Every signal is logged: a billable resource as a warning, a failure as an error, and the others as info."""
        with patch(f"{RECEIVERS}.logger") as logger:
            self.send(infrastructure_authenticated, identity={"Account": "1"})
            self.send(infrastructure_connected)
            self.send(resource_applied, kinds=["Ingress"])
            self.send(email_sent, subject="s", recipients=["a@example.com"])
            self.assertEqual(logger.info.call_count, 4)
            self.send(billable_resource_creating, resource_type="t", resource_name="n")
            self.assertEqual(logger.warning.call_count, 1)
            self.send(infrastructure_authentication_failed, error="e")
            self.send(infrastructure_connection_failed, error="e")
            self.send(infrastructure_operation_failed, operation="o", error="e")
            self.send(email_failed, subject="s", recipients=["a@example.com"], error="e")
            self.assertEqual(logger.error.call_count, 4)

    def test_email_recipients_are_logged_masked(self):
        """The email receivers log only masked recipients."""
        with patch(f"{RECEIVERS}.logger") as logger:
            self.send(email_sent, subject="s", recipients=["jane@example.com"])
            self.send(email_failed, subject="s", recipients=["jane@example.com"], error="e")
            self.send(email_sent, subject="s")
        logged = str(logger.info.call_args_list) + str(logger.error.call_args_list)
        self.assertIn("j****@example.com", logged)
        self.assertNotIn("jane@example.com", logged)

    def test_authenticated_masks_the_account_id(self):
        """Only the last four characters of the account id are logged."""
        with patch(f"{RECEIVERS}.logger") as logger:
            self.send(infrastructure_authenticated, identity={"Account": "123456789012"})
            self.send(infrastructure_authenticated, identity={"account": "1234"})
            self.send(infrastructure_authenticated)
        accounts = [c.args[3] for c in logger.info.call_args_list]
        self.assertEqual(accounts, ["********9012", "1234", None])

    def test_resource_id_is_logged_masked(self):
        """
        Every receiver masks a resource's cloud id in the log, and records it completely in the ledger (#1168).

        The id can reveal infrastructure. That of an Ingress, for example, is its load balancer's host name.
        """
        hostname = "a1b2c3d4e5f6-1234567890.us-east-2.elb.example.com"
        resource = {"resource_type": "kubernetes.ingress", "resource_name": "masked.ledger.example.com"}
        with patch(f"{RECEIVERS}.logger") as logger:
            self.send(resource_created, reconciled=True, resource_id=hostname, **resource)
            self.send(resource_created, resource_id=hostname, **resource)
            self.send(resource_destroyed, resource_id=hostname, **resource)
            self.send(resource_destroyed, reconciled=True, resource_id=hostname, **resource)
            self.send(billable_resource_created, resource_id=hostname, **resource)
            self.send(billable_resource_created, reconciled=True, resource_id=hostname, **resource)
            self.send(billable_resource_destroying, resource_id=hostname, **resource)
            self.send(billable_resource_destroyed, resource_id=hostname, **resource)
            self.send(billable_resource_destroyed, reconciled=True, resource_id=hostname, **resource)
        calls = logger.info.call_args_list + logger.warning.call_args_list
        self.assertEqual(len(calls), 9)
        logged = str(calls)
        self.assertNotIn(hostname, logged)
        self.assertNotIn("a1b2c3d4e5f6", logged)
        self.assertIn("masked.ledger.example.com", logged)
        rows = InfrastructureResource.objects.filter(provider="test", **resource)
        for row in rows:
            self.assertEqual(row.resource_id, hostname)

    def test_reconciled_is_logged_as_found(self):
        """A change that the inventory discovered is logged as info, and is recorded in the ledger."""
        with patch(f"{RECEIVERS}.logger") as logger:
            for signal, name in ((billable_resource_created, "node-billable"), (resource_created, "node-free")):
                self.send(signal, reconciled=True, resource_type="kubernetes.node", resource_name=name, resource_id="i")
            for signal, name in ((billable_resource_destroyed, "node-billable"), (resource_destroyed, "node-free")):
                self.send(signal, reconciled=True, resource_type="kubernetes.node", resource_name=name, resource_id="i")
        logger.warning.assert_not_called()
        self.assertEqual(logger.info.call_count, 4)
        messages = [c.args[0] for c in logger.info.call_args_list]
        self.assertTrue(all("found" in m and "created" not in m and "destroyed" not in m for m in messages))
        for name, billable in (("node-billable", True), ("node-free", False)):
            row = InfrastructureResource.objects.get(provider="test", resource_name=name)
            self.assertEqual((row.status, row.billable), (InfrastructureResource.Status.DESTROYED, billable))


class TestAdmin(InfrastructureTestBase):
    """
    Test that the Django admin shows the ledger, and lets nobody change it.

    The ledger must match what the services report, so nobody may add or edit a row by hand.
    """

    def test_admin(self):
        self.assertIn(
            InfrastructureResource, smarter_restricted_admin_site._registry
        )  # pylint: disable=protected-access
        admin = InfrastructureResourceAdmin(InfrastructureResource, smarter_restricted_admin_site)
        request = RequestFactory().get("/")
        self.assertFalse(admin.has_add_permission(request))
        self.assertFalse(admin.has_change_permission(request))
        self.assertIn("resource_name", admin.readonly_fields)
