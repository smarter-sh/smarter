"""
The WebSocket urls of the platform.

:mod:`smarter.asgi` routes every WebSocket connection by this list. HTTP requests are routed by :mod:`smarter.hosts` and
:mod:`smarter.urls` instead.

- ``ws/terminal/``: the web console's terminal, a bash shell in the server's container, for superusers. See
  :mod:`smarter.apps.backoffice.console.views.terminal_emulator.api.consumers`.
"""

from .apps.backoffice.console.views.terminal_emulator.api import (
    consumers as terminal_consumers,
)

urlpatterns = [
    *terminal_consumers.urlpatterns,
]
"""The url patterns, each of which leads to a Channels consumer."""

__all__ = ["urlpatterns"]
