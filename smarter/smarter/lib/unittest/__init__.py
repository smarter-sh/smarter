"""
Helpers for the unit tests of the platform, and a function that detects a test run.

The base class of the tests is :class:`smarter.lib.unittest.base_classes.SmarterTestBase`. The other modules of this
package support particular kinds of tests, e.g. :mod:`~smarter.lib.unittest.queued_tasks` replaces Celery tasks, and
:mod:`~smarter.lib.unittest.cache_outage` simulates an outage of Redis.

:func:`running_unit_tests` is the only object here that production code uses, as a safeguard against tests that change
real infrastructure.
"""

import sys
from typing import Protocol


def running_unit_tests() -> bool:
    """
    Return whether the process is running the unit tests with ``manage.py test``.

    Code that accesses real infrastructure, e.g. a cloud provider, uses this function to refuse to run during tests,
    because the containers have valid credentials.

    :returns: True if ``test`` is one of the command-line arguments.
    """
    running = "test" in sys.argv
    return running


class ReverseNamesClass(Protocol):
    """
    Protocol of an app's ``<App>ReverseNames`` class, e.g. ``ProviderReverseNames``.

    The test mixins use the class itself, not an instance, to reverse urls.
    """

    @property
    def namespace(self) -> str:
        """The url namespace of the app."""
        raise NotImplementedError


__all__ = ["ReverseNamesClass", "running_unit_tests"]
