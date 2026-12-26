"""Test :mod:`smarter.apps.frontoffice.interview.receivers`.

See :class:`smarter.lib.unittest.receivers.ReceiversTestMixin`.
"""

from smarter.apps.frontoffice.interview import receivers
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.receivers import ReceiversTestMixin


class TestInterviewReceivers(ReceiversTestMixin, SmarterTestBase):
    """Call each receiver of the Interview app with mock arguments."""

    receivers_module = receivers
