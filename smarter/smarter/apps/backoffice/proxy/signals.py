"""
The Django signals of the Proxy app.

The receivers of :mod:`smarter.apps.backoffice.proxy.receivers` log them.
"""

from django.dispatch import Signal

broker_ready = Signal()
"""
Sent when a Proxy broker is ready to carry out a command.

:param broker: The :class:`~smarter.apps.backoffice.proxy.manifest.brokers.proxy.SAMProxyBroker`.
"""

proxy_request_completed = Signal()
"""
Sent when the provider has responded to a request that a Proxy forwarded, whatever its status.

For a stream, it is sent when the stream ends.

:param proxy: The Proxy.
:param user_profile: The caller.
:param method: The HTTP method.
:param path: The path, relative to the Proxy's base URL.
:param status: The HTTP status.
:param usage: The :class:`~smarter.apps.backoffice.proxy.services.usage.Usage`, or None.
:param elapsed: How long the request took, in seconds.
"""

proxy_request_failed = Signal()
"""
Sent when a Proxy refuses a request, or cannot reach the provider.

:param proxy: The Proxy.
:param user_profile: The caller.
:param method: The HTTP method.
:param path: The path, relative to the Proxy's base URL.
:param error: The :class:`~smarter.apps.backoffice.proxy.exceptions.ProxyError`.
:param elapsed: How long the request took, in seconds.
"""
