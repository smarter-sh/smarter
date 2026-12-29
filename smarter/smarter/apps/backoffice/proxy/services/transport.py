"""
The HTTP transport with which the forwarder calls the providers.

The HTTP client is `httpx <https://www.python-httpx.org/>`_. Tests replace its transport with
:func:`configure_transport`, and :func:`get_transport` refuses to call a real provider from the unit tests.
"""

from typing import Callable, Optional

import httpx

from smarter.apps.backoffice.provider.egress import ProviderTransport
from smarter.apps.backoffice.proxy.exceptions import ProxyConfigurationError
from smarter.lib.unittest import running_unit_tests

CONNECT_TIMEOUT = 10.0
"""
The most seconds to wait for a connection to the provider.

Its response may take up to the Proxy's timeout.
"""
_transport_factory: Optional[Callable[[], httpx.BaseTransport]] = None
"""What :func:`configure_transport` set: returns the transport of each request, or None for the default."""


def configure_transport(factory: Optional[Callable[[], httpx.BaseTransport]]) -> None:
    """
    Replace the HTTP transport to the providers, e.g. with an :class:`httpx.MockTransport` in tests.

    :param factory: Returns the transport for each request, or ``None`` to restore the default.
    """
    global _transport_factory  # pylint: disable=global-statement
    _transport_factory = factory


def get_transport() -> httpx.BaseTransport:
    """
    Return the HTTP transport that calls the provider.

    It is the configured one, or else :class:`~smarter.apps.backoffice.provider.egress.ProviderTransport`, which calls a
    built-in Provider's host, or an LLMHost's, from the app, and any other host through the tool worker (ADR-038), whose
    response comes back whole: a stream arrives as one chunk.

    :returns: The transport.
    :raises ProxyConfigurationError: In the unit tests, if no transport is configured, so that tests never call a real
        provider with a real API key.
    """
    if _transport_factory is not None:
        return _transport_factory()
    if running_unit_tests():
        raise ProxyConfigurationError(
            "Refusing to call a real LLM provider from the unit tests. Use configure_transport()."
        )
    transport = ProviderTransport()
    return transport


__all__ = ["CONNECT_TIMEOUT", "configure_transport", "get_transport"]
