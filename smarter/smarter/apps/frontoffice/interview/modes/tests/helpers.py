"""
The fixtures of the modes' tests: an application, whose fields have every format, and an order.

:class:`ModesTestBase` reads both from the test manifests in ``smarter/apps/frontoffice/interview/tests/data/``, unsaved, for
each test, and :meth:`ModesTestBase.field` finds one of the application's fields by name.
"""

from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib.unittest.base_classes import SmarterTestBase


class ModesTestBase(SmarterTestBase):
    """An application and an order, read from their test manifests."""

    def setUp(self):
        super().setUp()
        self.application = interview_of("application.yaml")
        self.order = interview_of("order.yaml")

    def field(self, name: str):
        """A field of the application."""
        return step_named(self.application, name)
