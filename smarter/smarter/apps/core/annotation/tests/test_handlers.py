"""Test annotation handlers and the ``annotations_changed`` signal, :mod:`smarter.apps.core.annotation.handlers`."""

from decimal import Decimal
from unittest.mock import patch

from smarter.apps.core.account.models import Budget
from smarter.apps.core.annotation import handlers
from smarter.apps.core.annotation.contract import AnnotationChange
from smarter.apps.core.annotation.signals import annotations_changed
from smarter.apps.core.annotation.validation import SmarterAnnotationError
from smarter.lib.unittest.base_classes import SmarterTestBase


def outside_handler(event: handlers.AnnotationEvent) -> None:
    """Do nothing: a handler whose module is set to one outside Smarter, to test which prefixes it may register."""


outside_handler.__module__ = "acme_integration.handlers"


class TestAnnotationHandlers(SmarterTestBase):
    """
    Test which annotation changes a handler receives, and that a failing handler can't break a save.

    A handler is registered for a domain, and is called once for each changed annotation whose key is under that domain
    or a subdomain of it. The ``annotations_changed`` signal is sent for every change, whatever its key. Only Smarter's
    own code may register a handler for ``smarter.sh``.

    :meth:`setUp` registers a handler for :attr:`domain`, which is unique to the test, and that handler adds each event
    to :attr:`events`. The changes are made by saving and deleting real Budgets.
    """

    def setUp(self):
        super().setUp()
        self.domain = f"acme-{self.hash_suffix}.com"
        self.events: list[handlers.AnnotationEvent] = []
        handlers.register_annotation_handler(self.domain, self.events.append)
        self.addCleanup(handlers.unregister_annotation_handler, self.domain, self.events.append)

    def budget(self, **annotations) -> Budget:
        """Create a Budget with these annotations, which is deleted after the test."""
        # annotations is a property, which Django's constructor sets, but django-stubs only knows fields.
        budget = Budget.objects.create(  # type: ignore[misc]
            name=f"test_handlers_{self.hash_suffix}_{Budget.objects.count()}",
            periodic_limit=Decimal("1"),
            annotations=annotations,
        )
        self.addCleanup(lambda: Budget.objects.filter(pk=budget.pk).delete())
        return budget

    def test_handler_sees_its_prefix_and_subdomains(self):
        """Test that a handler is called once per change under its domain and subdomains, and not for other domains."""
        budget = self.budget(**{f"{self.domain}/a": "1", f"crm.{self.domain}/b": "2", "other.com/c": "3"})
        self.assertEqual(
            [(e.change.key, e.change.action, e.object_id, e.model_label) for e in self.events],
            [
                (f"{self.domain}/a", "added", budget.pk, "account.Budget"),
                (f"crm.{self.domain}/b", "added", budget.pk, "account.Budget"),
            ],
        )
        self.assertTrue(all(e.instance is budget and not e.resource_deleted for e in self.events))

    def test_handler_sees_deletion(self):
        """Test that deleting a resource reports its annotations as removed, with ``resource_deleted`` set."""
        budget = self.budget(**{f"{self.domain}/a": "1"})
        pk = budget.pk
        self.events.clear()
        budget.delete()
        self.assertEqual(len(self.events), 1)
        self.assertEqual((self.events[0].change.action, self.events[0].object_id), ("removed", pk))
        self.assertTrue(self.events[0].resource_deleted)

    def test_failing_handler_is_isolated(self):
        """Test that a handler's exception is logged, and that the other handler is called and the resource is saved."""

        def broken(event: handlers.AnnotationEvent) -> None:
            raise RuntimeError("legacy system is down")

        handlers.register_annotation_handler(self.domain, broken)
        self.addCleanup(handlers.unregister_annotation_handler, self.domain, broken)
        with patch.object(handlers.logger, "exception") as logged:
            budget = self.budget(**{f"{self.domain}/a": "1"})
        logged.assert_called_once()
        self.assertEqual(len(self.events), 1)
        self.assertEqual(budget.annotations, {f"{self.domain}/a": "1"})

    def test_signal(self):
        """Test that ``annotations_changed`` is sent for a key without a handler, and a failing receiver is logged."""
        received = []

        def receiver(sender, **kwargs):
            received.append((sender, kwargs["changes"], kwargs["resource_deleted"]))
            raise RuntimeError("receiver failed")

        annotations_changed.connect(receiver)
        self.addCleanup(annotations_changed.disconnect, receiver)
        with patch.object(handlers.logger, "error") as logged:
            self.budget(**{"other.com/c": "3"})
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0][0], Budget)
        self.assertEqual([c.key for c in received[0][1]], ["other.com/c"])
        self.assertFalse(received[0][2])
        logged.assert_called_once()

    def test_register(self):
        """Test that the decorator registers a handler, and that registering or unregistering it twice has no effect."""
        domain = f"crm-{self.hash_suffix}.com"

        @handlers.annotation_handler(domain)
        def handler(event: handlers.AnnotationEvent) -> None:
            pass

        handlers.register_annotation_handler(domain, handler)
        self.assertEqual(handlers.handlers_for_key(f"{domain}/x"), [handler])
        self.assertEqual(handlers.handlers_for_key("no-prefix"), [])
        handlers.unregister_annotation_handler(domain, handler)
        handlers.unregister_annotation_handler(domain, handler)
        self.assertEqual(handlers.handlers_for_key(f"{domain}/x"), [])

    def test_register_errors(self):
        """Test that a prefix must be a domain, and that only Smarter's own code may handle ``smarter.sh``."""
        with self.assertRaises(SmarterAnnotationError):
            handlers.register_annotation_handler("Not A Domain", outside_handler)
        for prefix in ("smarter.sh", "llmclient.smarter.sh"):
            with self.subTest(prefix=prefix), self.assertRaises(SmarterAnnotationError):
                handlers.register_annotation_handler(prefix, outside_handler)

        def smarter_handler(event: handlers.AnnotationEvent) -> None:
            pass

        handlers.register_annotation_handler("smarter.sh", smarter_handler)
        self.addCleanup(handlers.unregister_annotation_handler, "smarter.sh", smarter_handler)
        self.assertIn(smarter_handler, handlers.handlers_for_key("smarter.sh/x"))

    def test_no_changes_no_dispatch(self):
        """Test that no handler is called without changes, or for an unsaved resource."""
        change = AnnotationChange(key=f"{self.domain}/a", old_value=None, new_value="1")
        handlers.dispatch_annotation_changes(Budget(), [])
        handlers.dispatch_annotation_changes(Budget(), [change])
        self.assertEqual(self.events, [])
