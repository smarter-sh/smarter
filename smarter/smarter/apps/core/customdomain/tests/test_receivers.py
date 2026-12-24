"""
Test :mod:`smarter.apps.core.customdomain.receivers`, the signal receivers of the customdomain app.

Each receiver is called directly, as a signal would call it, without and with the keyword
arguments that the signals send.
"""

import inspect
import logging
from unittest.mock import MagicMock, patch

from smarter.apps.core.customdomain import receivers
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.log_capture import WrappedLoggerCapture


def signal_kwargs() -> SmarterDictType:
    """The keyword arguments that the customdomain signals send."""
    return {
        "account_id": 1,
        "custom_domain_id": 1,
        "domain_name": "example.com",
        "hosted_zone_id": "Z123",
        "record_name": "test.example.com",
        "record_ttl": 600,
        "record_type": "A",
        "record_value": "127.0.0.1",
        "task_id": "task-1",
        "verification_status": "Verified",
        "verified": True,
        "broker": MagicMock(),
    }


class TestCustomDomainReceivers(SmarterTestBase):
    """Test that each receiver handles its signal, with and without the signal's arguments."""

    def handlers(self):
        """
        Yield each ``handle_*`` receiver of the module, by name.

        :returns: An iterator of ``(name, function)`` pairs.
        """
        for name, function in inspect.getmembers(receivers, inspect.isfunction):
            if name.startswith("handle_") and function.__module__ == receivers.__name__:
                yield name, function

    def test_signal_handlers(self):
        handlers = list(self.handlers())
        self.assertGreater(len(handlers), 6)
        for name, handler in handlers:
            with self.subTest(handler=name):
                handler(sender=None, **signal_kwargs())
                try:
                    handler(sender=None)
                except TypeError:
                    # a receiver whose signal always sends a required argument.
                    pass

    def test_model_saved_receivers(self):
        """Test the post_save receivers of the customdomain models, for a created and an updated instance."""
        for name in ("custom_domain_saved", "custom_domain_dns_saved"):
            for created in (True, False):
                with self.subTest(receiver=name, created=created):
                    getattr(receivers, name)(sender=None, instance=MagicMock(), created=created)

    def test_verification_status_changed_invalidates_the_custom_domain_list(self):
        """The Custom Domain list shows each domain's status, so a new status invalidates its cached pages."""
        with patch.object(receivers, "invalidate_listview_cache") as invalidate:
            receivers.handle_custom_domain_verification_status_changed(
                sender=CustomDomain, custom_domain_id=3, verification_status="Verified"
            )
        invalidate.assert_called_once_with(receivers.CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND)


class TestCustomDomainTaskLogging(SmarterTestBase):
    """Test the lines that the task receivers log for the customdomain tasks: one per signal, at the task's level."""

    def setUp(self):
        super().setUp()
        self.capture = WrappedLoggerCapture(self, receivers.logger)

    def test_custom_domain_verification(self):
        receivers.handle_post_verify_custom_domain(sender=None, domain_name="example.com", verified=True)
        self.assertIn("example.com is verified", self.capture.text(logging.INFO))
        receivers.handle_post_verify_custom_domain(
            sender=None, domain_name="example.com", verified=False, blocker="its NS records are wrong"
        )
        self.assertIn("example.com: its NS records are wrong", self.capture.text(logging.ERROR))
