"""
Where a request to an LLM Provider's API is sent from: the app, or the tool worker (ADR-038, decision 1).

Why this exists
---------------

A Provider's ``base_url`` is the host that Smarter calls for its LLMClients' prompts, its guardrails, its
vectorstores' embeddings, its model checks and its Proxies. A superuser applies a Provider, but its ``base_url``
may be any host, and a Proxy, which any account may apply, may name a base url of its own. Called from the app,
which holds every credential of the platform's and reaches its private network, that is a host of a manifest
author's choosing, in the most trusted process there is. The egress proxy's allowlist
(:doc:`/smarter-framework/smarter-on-kubernetes/egress-proxy`) can't list such hosts: nobody knows them in
advance.

So the app calls only the built-in Providers' hosts itself, :data:`~smarter.apps.backoffice.provider.const.BUILTIN_PROVIDER_HOSTS`,
which the allowlist does list. A request to any other host is sent through the tool runner, as an ``http`` tool
call (:mod:`smarter.apps.backoffice.llmtool.runner.http`), to the tool worker, which holds no credential but the call's own,
and reaches only public addresses. The Provider's api key travels with the call, as every tool call's credential
does.

An LLMHost, the model server that Smarter runs in the cluster, is the exception: its ``base_url`` is a
``.svc.cluster.local`` address that the tool worker can't reach, by design, and that the platform itself created.
A request to it stays in the app (:func:`llmhost_hosts`).

How
---

Every caller uses an ``httpx`` client, through the OpenAI SDK, LangChain or directly, and every such client is
built with :class:`ProviderTransport`, which decides for each request, by its url's host
(:func:`runs_in_process`). One rule, in one place, so that no caller decides for itself, and a new caller gets it
by using :func:`provider_http_client` or :func:`configure_openai_module`.

A request that goes through the tool worker is buffered: its whole response comes back at once. A streamed
response, e.g. a Proxy's ``"stream": true``, arrives as one chunk, with every event in it.

.. warning::

    A request's headers hold the Provider's api key. Never log a request, its headers, or the tool call.
"""

from types import ModuleType
from typing import ClassVar, Optional, Union
from urllib.parse import urlparse

import httpx
import httpx2
import openai
from django.apps import apps

from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.apps.backoffice.llmtool.runner.http import fetch_with_runner

from .const import BUILTIN_PROVIDER_HOSTS

REMOTE_MAX_BYTES = 32 * 1024 * 1024
"""
The largest response that a request through the tool worker may return, in bytes.

An embeddings response for a batch of chunks is a few megabytes of floats in JSON; a chat completion is far
smaller.
"""

REMOTE_DEFAULT_TIMEOUT = 600.0
"""Seconds to wait for a response through the tool worker, when the request names no read timeout: the OpenAI SDK's own default."""

REMOTE_MAX_REDIRECTS = 3
"""Redirects that a request through the tool worker follows.

A redirect to another host drops the api key.
"""

ANY_STATUS = tuple(range(100, 600))
"""
Every HTTP status, so that the tool worker returns a provider's error response, e.g. a 400, as it is.

The OpenAI SDK reads the error's body: what the harness learns from a rejected parameter is in it
(:mod:`smarter.lib.openai.model_quirks`).
"""

DROPPED_REQUEST_HEADERS = frozenset({"host", "content-length", "connection", "transfer-encoding", "accept-encoding"})
"""Request headers that the tool worker's own HTTP client sets for itself."""

DROPPED_RESPONSE_HEADERS = frozenset({"content-length", "content-encoding", "transfer-encoding", "connection"})
"""
Response headers that no longer describe the body that the tool worker returns.

It returns the body decoded, e.g. not gzipped, and whole.
"""


def llmhost_hosts() -> set[str]:
    """
    Return the hosts of the LLMHosts' in-cluster endpoints, which the app calls itself.

    :returns: e.g. ``{"llmhost-12-llama.smarter.svc.cluster.local"}``; empty when the LLMHost app isn't installed.
    """
    try:
        llmhost_model = apps.get_model("llmhost", "LLMHost")
    except LookupError:
        return set()
    hosts: set[str] = set()
    endpoint_urls = llmhost_model.objects.exclude(endpoint_url="").values_list("endpoint_url", flat=True)
    for endpoint_url in endpoint_urls:
        host = urlparse(endpoint_url).hostname
        if host:
            hosts.add(host.lower())
    return hosts


def runs_in_process(url: str) -> bool:
    """
    Return whether the app sends a request to a url itself, rather than through the tool worker.

    :param url: The request's url.
    :returns: True for a built-in Provider's host (:data:`~smarter.apps.backoffice.provider.const.BUILTIN_PROVIDER_HOSTS`) or
        an LLMHost's (:func:`llmhost_hosts`); False for any other host.
    """
    host = (urlparse(url).hostname or "").lower()
    if host in BUILTIN_PROVIDER_HOSTS:
        return True
    in_cluster = host in llmhost_hosts()
    return in_cluster


def request_timeout(request: Union[httpx.Request, httpx2.Request]) -> float:
    """
    Return the seconds that a request may wait for its response: its read timeout.

    :param request: The request, whose ``timeout`` extension the httpx client set.
    :returns: The read timeout, or :data:`REMOTE_DEFAULT_TIMEOUT` if it names none.
    """
    timeouts = request.extensions.get("timeout") or {}
    read_timeout = timeouts.get("read")
    if not isinstance(read_timeout, (int, float)) or read_timeout <= 0:
        return REMOTE_DEFAULT_TIMEOUT
    return float(read_timeout)


def forwarded_headers(request: Union[httpx.Request, httpx2.Request]) -> dict[str, str]:
    """
    Return the request's headers that the tool worker sends, the api key's included.

    :param request: The request.
    :returns: Its headers, without :data:`DROPPED_REQUEST_HEADERS`.
    """
    headers: dict[str, str] = {}
    for name, value in request.headers.items():
        if name.lower() in DROPPED_REQUEST_HEADERS:
            continue
        headers[name] = value
    return headers


def returned_headers(response: safe_http.SafeResponse) -> dict[str, str]:
    """
    Return the response headers that describe the body that the tool worker returned.

    :param response: The response.
    :returns: Its headers, without :data:`DROPPED_RESPONSE_HEADERS`.
    """
    headers: dict[str, str] = {}
    for name, value in response.headers.items():
        if name.lower() in DROPPED_RESPONSE_HEADERS:
            continue
        headers[name] = value
    return headers


class ProviderTransportMixin:
    """
    The logic of a transport that sends each request from the app, or through the tool worker, as :func:`runs_in_process` decides.

    It works with ``httpx`` and with its fork ``httpx2``, whose classes have the same api: the Anthropic SDK uses
    ``httpx2``, and every other caller ``httpx``. A transport class mixes it into its library's ``BaseTransport``,
    and names the library in :attr:`httpx_module`.

    A request that the app sends itself goes through an ordinary httpx client, which uses the environment's proxy
    settings (``HTTPS_PROXY``, ``NO_PROXY``), as every client of the app does. The client that holds this transport
    must not use them itself (``trust_env=False``): it would send every request to the proxy, past this transport.
    :func:`provider_http_client` builds it so.

    :param direct: The transport of the requests that the app sends itself, e.g. a test's
        :class:`httpx.MockTransport`; None for the library's own.
    """

    httpx_module: ClassVar[ModuleType] = httpx
    """The library whose requests and responses the transport handles: ``httpx`` or ``httpx2``."""

    def __init__(self, direct=None):
        # no timeout of its own: the client that holds this transport puts its timeout on each request, which
        # this client keeps (httpx sets a client's timeout only on a request that has none).
        self.direct = self.httpx_module.Client(transport=direct, timeout=None, follow_redirects=False)  # nosec B113

    def handle_request(self, request):
        """
        Send a request, and return its response.

        :param request: The request.
        :returns: The response: streamed, when the app sends it; whole, when the tool worker does.
        :raises httpx.ConnectError: If the tool worker couldn't make the request, e.g. its host has a private
            address, or doesn't answer.
        """
        url = str(request.url)
        if runs_in_process(url):
            response = self.direct.send(request, stream=True)
            return response
        content = request.read()
        try:
            safe_response = fetch_with_runner(
                url,
                method=request.method,
                headers=forwarded_headers(request),
                content=content,
                timeout=request_timeout(request),
                max_bytes=REMOTE_MAX_BYTES,
                max_redirects=REMOTE_MAX_REDIRECTS,
                accept_status=ANY_STATUS,
                require_https=False,
                permit_local_loopback=True,
            )
        except safe_http.SafeHttpError as e:
            message = f"the tool worker could not reach the provider: {e}"
            raise self.httpx_module.ConnectError(message, request=request) from e
        response = self.httpx_module.Response(
            status_code=safe_response.status_code,
            headers=returned_headers(safe_response),
            content=safe_response.content,
            request=request,
        )
        return response

    def close(self) -> None:
        """Close the client of the requests that the app sends itself."""
        self.direct.close()


class ProviderTransport(ProviderTransportMixin, httpx.BaseTransport):
    """The transport of an ``httpx`` client, e.g. the OpenAI SDK's or LangChain's: see :class:`ProviderTransportMixin`."""

    httpx_module: ClassVar[ModuleType] = httpx


class Httpx2ProviderTransport(ProviderTransportMixin, httpx2.BaseTransport):
    """The transport of an ``httpx2`` client, e.g. the Anthropic SDK's: see :class:`ProviderTransportMixin`."""

    httpx_module: ClassVar[ModuleType] = httpx2


_provider_http_client: Optional[httpx.Client] = None


def provider_http_client() -> httpx.Client:
    """
    Return the httpx client of every request to a Provider's API, with :class:`ProviderTransport`.

    It is the OpenAI SDK's default client, with its timeouts and connection limits, made once per process and
    shared, as the SDK shares its own.

    :returns: The client.
    """
    global _provider_http_client  # pylint: disable=global-statement
    if _provider_http_client is None:
        _provider_http_client = openai.DefaultHttpxClient(transport=ProviderTransport(), trust_env=False)
    return _provider_http_client


def configure_openai_module(base_url: Optional[str], api_key: Optional[str]) -> None:
    """
    Point the OpenAI SDK's module-level client at a Provider, e.g. ``openai.chat.completions.create()``.

    It sets the client's base url and api key, as the callers always did, and its httpx client, so that its
    requests follow :func:`runs_in_process`.

    :param base_url: The Provider's base url.
    :param api_key: The Provider's api key.
    """
    openai.http_client = provider_http_client()
    openai.base_url = base_url  # type: ignore[assignment]
    openai.api_key = api_key


__all__ = [
    "ANY_STATUS",
    "BUILTIN_PROVIDER_HOSTS",
    "Httpx2ProviderTransport",
    "ProviderTransport",
    "ProviderTransportMixin",
    "configure_openai_module",
    "llmhost_hosts",
    "provider_http_client",
    "runs_in_process",
]
