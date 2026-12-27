"""
Test the customdomain app's signal receivers, :mod:`smarter.apps.core.customdomain.receivers`.

The tests call each receiver directly, with the keyword arguments that the signals send, and without them.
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
    """Return one value for every keyword argument that a customdomain signal sends."""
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
    """
    Test that every signal receiver of the customdomain app accepts the arguments of its signal.

    :meth:`handlers` finds the ``handle_*`` receivers, so a new one is tested without a change here. Each is called with
    every argument and then with none; the second call may raise a TypeError, because some receivers require an argument
    that their signal always sends.

    A change of verification status must also invalidate the cached Custom Domain list, which the test checks with a
    patched ``invalidate_listview_cache()``.
    """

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
        """The ``post_save`` receivers accept a created and an updated instance."""
        for name in ("custom_domain_saved", "custom_domain_dns_saved"):
            for created in (True, False):
                with self.subTest(receiver=name, created=created):
                    getattr(receivers, name)(sender=None, instance=MagicMock(), created=created)

    def test_verification_status_changed_invalidates_the_custom_domain_list(self):
        """A new verification status invalidates the cached pages of the Custom Domain list, which show it."""
        with patch.object(receivers, "invalidate_listview_cache") as invalidate:
            receivers.handle_custom_domain_verification_status_changed(
                sender=CustomDomain, custom_domain_id=3, verification_status="Verified"
            )
        invalidate.assert_called_once_with(receivers.CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND)


class TestCustomDomainTaskLogging(SmarterTestBase):
    """
    Test the lines that the receivers log about the verification of a domain.

    A verified domain is logged as INFO, and one that isn't as ERROR, with the reason. The lines are read with a
    :class:`~smarter.lib.unittest.log_capture.WrappedLoggerCapture` of the receivers' logger.
    """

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
