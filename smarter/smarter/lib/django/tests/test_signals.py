"""Test :mod:`smarter.lib.django.signals`."""

from smarter.lib.django.signals import get_sender_name
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSignals(SmarterTestBase):
    """Test the name that a receiver logs for a signal's sender."""

    def test_sender_name_has_no_object_id(self):
        """A sender is named by its class, and its method, without the id() of the object."""
        self.assertEqual(get_sender_name(SmarterTestBase), "SmarterTestBase")
        self.assertEqual(get_sender_name(self.setUp), "TestSignals.setUp")
