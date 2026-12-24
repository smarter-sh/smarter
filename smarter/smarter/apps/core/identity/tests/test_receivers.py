"""Test :mod:`smarter.apps.core.identity.receivers`, which log the identity app's signals."""

from unittest.mock import MagicMock, patch

from smarter.apps.core.identity.manifest.brokers.budget import SAMBudgetBroker
from smarter.apps.core.identity.signals import broker_ready
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestIdentityReceivers(SmarterTestBase):
    """Test that a broker's broker_ready signal is logged at DEBUG, with the broker's class."""

    def test_broker_ready_is_logged_at_debug(self):
        with patch("smarter.apps.core.identity.receivers.logger") as logger:
            broker_ready.send(sender=SAMBudgetBroker, broker=MagicMock())
        logger.debug.assert_called_once_with("%s is ready", "SAMBudgetBroker")
        logger.info.assert_not_called()
