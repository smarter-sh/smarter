"""
All models of the Proxy app.

- :mod:`~smarter.apps.proxy.models.proxy`: :class:`Proxy`, passthrough access to a 3rd party LLM provider's API.
- :mod:`~smarter.apps.proxy.models.proxy_request_record`: :class:`ProxyRequestRecord`, one row per request that a
  Proxy handles, for its usage reports.
"""

from .proxy import Proxy, normalize_path
from .proxy_request_record import ProxyRequestRecord

__all__ = [
    "Proxy",
    "ProxyRequestRecord",
    "normalize_path",
]
