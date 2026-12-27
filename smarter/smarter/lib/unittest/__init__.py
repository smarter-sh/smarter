"""Helpers for unit tests."""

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
