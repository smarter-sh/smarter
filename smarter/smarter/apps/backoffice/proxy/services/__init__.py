"""
The Proxy passthrough: forward a caller's request to an LLM provider's API, with the provider's API key.

:func:`resolve_proxy` finds the Proxy that a caller means by its name, and :class:`ProxyForwarder` forwards the caller's
request:

1. It checks that the Proxy is active, that the path is one of its ``allowedPaths``, and that no budget forbids the
   charge.
2. It runs the Proxy's input guardrails (``spec.guardrails``) on the caller's latest message: a block is refused in the
   provider API's own error format, and the provider is never called. See
   :mod:`smarter.apps.backoffice.proxy.guardrails`.
3. It removes the caller's credentials, cookies and hop-by-hop headers, adds the Proxy's ``headers``, and adds the
   provider's API key from the Proxy's Secret.
4. It sends the request to the provider, and returns the provider's response as it is: status, headers and body.
   Server-sent event streams, e.g. ``"stream": true``, are streamed. A provider at a host that isn't a built-in
   Provider's or an LLMHost's is called through the tool worker (ADR-038,
   :mod:`smarter.apps.backoffice.provider.egress`), whose response arrives whole: its stream comes as one chunk. If the
   Proxy has output guardrails, the answer, streamed or not, is read whole and screened first: a block replaces it with
   an error, and a redaction is written into it.
5. It reads the token usage from the response, and charges it, and the tokens of the guardrails' own LLM calls, to the
   Proxy, the caller, and the caller's account.
6. It journals the request: its method, path, status and usage, and, while the Proxy's ``journal_bodies`` is on, the
   request's and the response's bodies. See :mod:`smarter.apps.backoffice.proxy.journal`.

The package's modules are:

- :mod:`~smarter.apps.backoffice.proxy.services.lookup`: the Proxies that a caller may use.
- :mod:`~smarter.apps.backoffice.proxy.services.forwarder`: :class:`ProxyForwarder`.
- :mod:`~smarter.apps.backoffice.proxy.services.headers`: the headers that are sent to the provider, and returned to the
  caller.
- :mod:`~smarter.apps.backoffice.proxy.services.transport`: the HTTP transport to the providers, which tests replace.
- :mod:`~smarter.apps.backoffice.proxy.services.upstream_host`: the check that a provider's host is on the public
  internet.
- :mod:`~smarter.apps.backoffice.proxy.services.usage`: the token usage that a provider reports.
- :mod:`~smarter.apps.backoffice.proxy.services.charges`: the charges of a request, and the budgets that may forbid
  them.

The provider's API key is read from its Secret for each request, and is never logged or returned. The caller's Smarter
API key is never forwarded.
"""

from .charges import budget_resource_locators, check_budget, record_charges
from .forwarder import ProxyForwarder
from .headers import (
    PROXY_RESPONSE_HEADER,
    forwarded_request_headers,
    returned_response_headers,
    with_content_type,
)
from .lookup import proxies_for, resolve_proxy
from .transport import CONNECT_TIMEOUT, configure_transport, get_transport
from .upstream_host import check_upstream_host, host_addresses, is_public_address
from .usage import MAX_SSE_LINE, SSEUsageReader, Usage, extract_usage, response_usage

__all__ = [
    "CONNECT_TIMEOUT",
    "MAX_SSE_LINE",
    "PROXY_RESPONSE_HEADER",
    "ProxyForwarder",
    "SSEUsageReader",
    "Usage",
    "budget_resource_locators",
    "check_budget",
    "check_upstream_host",
    "configure_transport",
    "extract_usage",
    "forwarded_request_headers",
    "get_transport",
    "host_addresses",
    "is_public_address",
    "proxies_for",
    "record_charges",
    "resolve_proxy",
    "response_usage",
    "returned_response_headers",
    "with_content_type",
]
