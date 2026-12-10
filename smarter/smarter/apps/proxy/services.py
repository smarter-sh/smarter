# pylint: disable=R0913,R0917,R0914
"""
The Proxy passthrough: forward a caller's request to an LLM provider's API, with the provider's API key.

:func:`resolve_proxy` finds the Proxy that a caller means by its name, and :class:`ProxyForwarder`
forwards the caller's request:

1. It checks that the Proxy is active, that the path is one of its ``allowedPaths``, and that
   no budget forbids the charge.
2. It runs the Proxy's input guardrails (``spec.guardrails``) on the caller's latest message: a block is refused
   in the provider API's own error format, and the provider is never called. See
   :mod:`smarter.apps.proxy.guardrails`.
3. It removes the caller's credentials, cookies and hop-by-hop headers, adds the Proxy's
   ``headers``, and adds the provider's API key from the Proxy's Secret.
4. It sends the request to the provider, and returns the provider's response as it is:
   status, headers and body. Server-sent event streams, e.g. ``"stream": true``, are streamed. A
   provider at a host that isn't a built-in Provider's or an LLMHost's is called through the tool
   worker (ADR-038, :mod:`smarter.apps.provider.egress`), whose response arrives whole: its stream
   comes as one chunk. If the Proxy has output guardrails, the answer, streamed or not, is read whole
   and screened first: a block replaces it with an error, and a redaction is written into it.
5. It reads the token usage from the response, and charges it, and the tokens of the guardrails' own
   LLM calls, to the Proxy, the caller, and the caller's account.
6. It journals the request: its method, path, status and usage, and, while the Proxy's
   ``journal_bodies`` is on, the request's and the response's bodies. See :mod:`smarter.apps.proxy.journal`.

The HTTP client is `httpx <https://www.python-httpx.org/>`_. Tests replace its transport with
:func:`configure_transport`, and the forwarder refuses to call a real provider from the unit tests.

Security
--------

- The provider's API key is read from its Secret for each request, and is never logged or
  returned. The caller's Smarter API key is never forwarded.
- A Proxy's base URL may not be a private, loopback or link-local address, so that a Proxy (or
  a Provider) cannot be used to reach Smarter's internal network, e.g. a cloud metadata
  service. Only Proxies that a superuser owns pass this check, and even theirs reach a private
  address only when it is an LLMHost's: the tool worker, which calls every other custom host,
  reaches public addresses only.
"""

import ipaddress
import socket
import time
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Callable, Iterator, Mapping, Optional

import httpx
from asgiref.sync import sync_to_async
from django.db import models
from django.http import HttpResponse, StreamingHttpResponse
from django.http.response import HttpResponseBase

from smarter.apps.account.models import UserProfile
from smarter.apps.account.models.budget import (
    SmarterChargeAuthorizationError,
    charge_authorization,
)
from smarter.apps.account.models.charge import ChargeTypes
from smarter.apps.account.utils.hierarchy import resolve_by_name
from smarter.apps.provider.egress import ProviderTransport
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.drf.models import SmarterAuthToken
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest import running_unit_tests

from .const import DROPPED_REQUEST_HEADERS, DROPPED_RESPONSE_HEADERS
from .exceptions import (
    ProxyBudgetExceededError,
    ProxyConfigurationError,
    ProxyError,
    ProxyInactiveError,
    ProxyNotFoundError,
    ProxyPathNotAllowedError,
    ProxyUpstreamError,
    ProxyUpstreamTimeoutError,
)
from .guardrails.screen import ProxyGuardrailScreen
from .journal import (
    BodyCapture,
    journal_error,
    journal_proxy_request,
    journal_response_body,
)
from .models import Proxy
from .signals import proxy_request_completed, proxy_request_failed

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])

CONNECT_TIMEOUT = 10.0
"""Seconds to wait for a connection to the provider.

Its response may take up to the Proxy's timeout.
"""
MAX_SSE_LINE = 1024 * 1024
"""Bytes.

Longer server-sent event lines are not read for token usage.
"""
PROXY_RESPONSE_HEADER = "X-Smarter-Proxy"
"""A response header with the name of the Proxy that forwarded the request."""

_transport_factory: Optional[Callable[[], httpx.BaseTransport]] = None


def configure_transport(factory: Optional[Callable[[], httpx.BaseTransport]]) -> None:
    """
    Replace the HTTP transport to the providers, e.g. with an :class:`httpx.MockTransport` in tests.

    :param factory: Returns the transport for each request, or ``None`` to restore the default.
    """
    global _transport_factory  # pylint: disable=global-statement
    _transport_factory = factory


def get_transport() -> httpx.BaseTransport:
    """
    The configured transport, or :class:`~smarter.apps.provider.egress.ProviderTransport`, which calls the provider.

    ``ProviderTransport`` calls a built-in Provider's host, or an LLMHost's, from the app, and any other host through
    the tool worker (ADR-038), whose response comes back whole: a stream arrives as one chunk.

    :raises ProxyConfigurationError: in the unit tests, if no transport is configured, so that
        tests never call a real provider with a real API key.
    """
    if _transport_factory is not None:
        return _transport_factory()
    if running_unit_tests():
        raise ProxyConfigurationError(
            "Refusing to call a real LLM provider from the unit tests. Use configure_transport()."
        )
    transport = ProviderTransport()
    return transport


def host_addresses(host: str) -> list[str]:
    """The IP addresses of a host name.

    Tests patch it, so that they do not depend on DNS.
    """
    # sockaddr[0] is the address for AF_INET and AF_INET6, which are the only families that a host name resolves to.
    return sorted({str(info[4][0]) for info in socket.getaddrinfo(host, None)})


def is_public_address(address: str) -> bool:
    """Whether an IP address is on the public internet: not private, loopback, link-local, or reserved."""
    ip = ipaddress.ip_address(address.split("%")[0])
    return ip.is_global and not ip.is_multicast


def check_upstream_host(proxy: Proxy) -> None:
    """
    Refuse a base URL whose host is not on the public internet, unless a superuser owns the Proxy.

    :raises ProxyConfigurationError: if the host cannot be resolved, or is not public.
    """
    host = proxy.upstream_host
    if not host:
        raise ProxyConfigurationError(f"Proxy {proxy.name} has no base URL, and neither does its provider.")
    if proxy.user_profile.user.is_superuser:
        return
    try:
        addresses = host_addresses(host)
    except (socket.gaierror, UnicodeError) as e:
        raise ProxyUpstreamError(f"Proxy {proxy.name}: the provider's host {host} cannot be resolved: {e}") from e
    if not addresses or not all(is_public_address(address) for address in addresses):
        raise ProxyConfigurationError(
            f"Proxy {proxy.name}: the provider's host {host} is not on the public internet. "
            "Only a superuser's proxies may forward to private addresses."
        )


def resolve_proxy(name: str, user_profile: UserProfile) -> Proxy:
    """
    The Proxy that a caller means by ``name``: of those that the caller may read, the nearest.

    Their own, else their account's, else that of the nearest account that shares with theirs, ending with the
    built-in ones, which the Smarter admin owns. Ties go to the most recently updated. See
    :func:`smarter.apps.account.utils.hierarchy.resolve_by_name`.

    :raises ProxyNotFoundError: if the caller may read no Proxy of that name.
    """
    queryset = Proxy.objects.select_related(  # type: ignore[attr-defined]
        "provider",
        "provider__api_key",
        "api_key_secret",
        "user_profile__user",
        "user_profile__account",
    )
    try:
        retval = resolve_by_name(queryset, name, user_profile)
    except Proxy.DoesNotExist as e:
        raise ProxyNotFoundError(f"Proxy {name} does not exist, or is not shared with you.") from e
    return retval


def proxies_for(user_profile: UserProfile) -> models.QuerySet[Proxy]:
    """The Proxies that a caller may read."""
    return Proxy.objects.with_read_permission_for(user_profile.user).select_related("provider", "custom_domain")  # type: ignore[attr-defined]


###############################################################################
# Token usage
###############################################################################
@dataclass
class Usage:
    """The tokens of one request, as the provider reports them."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    model: Optional[str] = field(default=None, compare=False)

    def merge(self, other: Optional["Usage"]) -> "Usage":
        """
        Combine the usage of two events of one stream.

        Providers report cumulative counts, e.g. Anthropic's message_start has the input
        tokens and message_delta the output tokens, and Gemini repeats its usage in every chunk,
        so the larger of each count is kept.
        """
        if other is None:
            return self
        prompt = max(self.prompt_tokens, other.prompt_tokens)
        completion = max(self.completion_tokens, other.completion_tokens)
        return Usage(
            prompt,
            completion,
            max(self.total_tokens, other.total_tokens, prompt + completion),
            self.model or other.model,
        )

    def __bool__(self) -> bool:
        return bool(self.prompt_tokens or self.completion_tokens or self.total_tokens)

    def as_dict(self) -> SmarterDictType:
        """The usage, for the journal: its token counts and the model that answered."""
        retval: SmarterDictType = {
            "promptTokens": self.prompt_tokens,
            "completionTokens": self.completion_tokens,
            "totalTokens": self.total_tokens,
            "model": self.model,
        }
        return retval


def _int(data: Mapping, *keys: str) -> int:
    """The sum of the integer values of keys of data, ignoring those that are missing or not integers."""
    total = 0
    for key in keys:
        value = data.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            total += value
    return total


def _usage(data: Any) -> Optional[Usage]:
    """Usage from a usage object: OpenAI's, Anthropic's, or Cohere's."""
    if not isinstance(data, dict):
        return None
    for nested in ("billed_units", "tokens"):
        # Cohere: {"billed_units": {"input_tokens": ..., "output_tokens": ...}}
        if isinstance(data.get(nested), dict):
            return _usage(data[nested])
    prompt = _int(data, "prompt_tokens", "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    completion = _int(data, "completion_tokens", "output_tokens")
    total = _int(data, "total_tokens") or prompt + completion
    usage = Usage(prompt, completion, total)
    return usage if usage else None


def extract_usage(data: Any) -> Optional[Usage]:
    """
    The token usage of a response body, or of one event of a stream, as the provider reports it.

    - OpenAI, and OpenAI-compatible APIs: ``usage.prompt_tokens`` and ``usage.completion_tokens``, or, for
      the Responses API, ``usage.input_tokens`` and ``usage.output_tokens``, also in ``response.usage``.
    - Anthropic: ``usage.input_tokens`` and ``usage.output_tokens``, also in ``message.usage`` of a
      stream's message_start event.
    - Google Gemini: ``usageMetadata.promptTokenCount`` and ``usageMetadata.candidatesTokenCount``.
    - Cohere: ``meta.billed_units`` (v1), or ``usage.billed_units`` (v2).

    :returns: The usage, or ``None`` if the body reports none.
    """
    if not isinstance(data, dict):
        return None
    usage = Usage()
    for parent, key in (("", "usage"), ("message", "usage"), ("response", "usage"), ("meta", "billed_units")):
        container = data.get(parent) if parent else data
        if isinstance(container, dict):
            usage = usage.merge(_usage(container.get(key)))
    gemini = data.get("usageMetadata")
    if isinstance(gemini, dict):
        prompt = _int(gemini, "promptTokenCount")
        completion = _int(gemini, "candidatesTokenCount", "thoughtsTokenCount")
        total = _int(gemini, "totalTokenCount") or prompt + completion
        usage = usage.merge(Usage(prompt, completion, total))
    if usage:
        # the model that answered, to price the tokens. Gemini reports it as modelVersion.
        for container in (data, data.get("message"), data.get("response")):
            if isinstance(container, dict) and isinstance(container.get("model"), str):
                usage.model = container["model"]
                break
        else:
            if isinstance(data.get("modelVersion"), str):
                usage.model = data["modelVersion"]
    return usage if usage else None


class SSEUsageReader:
    """Reads the token usage of a server-sent event stream, as it passes through, from its ``data:`` lines."""

    def __init__(self):
        self.usage = Usage()
        self._buffer = b""

    def feed(self, chunk: bytes) -> None:
        """Read the complete lines of a chunk, and keep the rest for the next one."""
        self._buffer += chunk
        *lines, self._buffer = self._buffer.split(b"\n")
        if len(self._buffer) > MAX_SSE_LINE:
            self._buffer = b""
        for line in lines:
            self._read_line(line)

    def close(self) -> None:
        """Read the last line, if the stream did not end with a line break."""
        self._read_line(self._buffer)
        self._buffer = b""

    def _read_line(self, line: bytes) -> None:
        line = line.strip()
        if not line.startswith(b"data:"):
            return
        payload = line[5:].strip()
        if not payload or payload == b"[DONE]":
            return
        try:
            self.usage = self.usage.merge(extract_usage(json.loads(payload)))
        except (ValueError, TypeError):
            return


###############################################################################
# Charges
###############################################################################
def record_charges(
    proxy: Proxy,
    user_profile: UserProfile,
    usage: Usage,
    api_key: Optional[SmarterAuthToken] = None,
    provider: Optional[str] = None,
) -> None:
    """
    Charge a request's tokens to the Proxy, its Provider, the caller, the caller's account, and the API key that sent it.

    The charges are created by a Celery task. A failure is logged, and never fails the request.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param usage: The request's token usage.
    :param api_key: The Smarter API key that authenticated the request, or None, e.g. in the web console.
    :param provider: The name of the Provider that priced the tokens, if not the Proxy's, e.g. a guardrail's LLM
        judge's.
    """
    # pylint: disable=C0415
    from smarter.apps.account.tasks.queue import queue_create_charge

    if provider is None and proxy.provider_id:  # type: ignore[attr-defined]
        provider = proxy.provider.name
    for resource_locator in budget_resource_locators(proxy, user_profile, api_key):
        try:
            queue_create_charge(
                resource_locator,
                ChargeTypes.PROMPT_COMPLETION.value,
                usage.prompt_tokens,
                usage.completion_tokens,
                usage.total_tokens,
                provider=provider,
                model=usage.model,
            )
        # pylint: disable=broad-except
        except Exception as e:
            logger.error("failed to charge %s: %s", resource_locator, e)


def response_usage(content: bytes, content_type: str) -> Optional[Usage]:
    """
    The token usage of a whole response: a JSON body, or a whole server-sent event stream.

    :param content: The response's body.
    :param content_type: Its content type.
    :returns: The usage, or None if it reports none.
    """
    if content_type.startswith("text/event-stream"):
        reader = SSEUsageReader()
        reader.feed(content)
        reader.close()
        return reader.usage or None
    if "json" not in content_type:
        return None
    try:
        usage = extract_usage(json.loads(content))
    except (ValueError, TypeError):
        usage = None
    return usage


def with_content_type(headers: list[tuple[str, str]], content_type: str) -> list[tuple[str, str]]:
    """
    Response headers, with their content type replaced.

    :param headers: The headers.
    :param content_type: The new content type.
    :returns: The headers, without their own content type, followed by the new one.
    """
    retval = []
    for name, value in headers:
        if name.lower() != "content-type":
            retval.append((name, value))
    retval.append(("Content-Type", content_type))
    return retval


def budget_resource_locators(
    proxy: Proxy, user_profile: UserProfile, api_key: Optional[SmarterAuthToken] = None
) -> list[str]:
    """
    The record locators of everything that a request is charged to, and whose budgets it must respect.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param api_key: The Smarter API key that authenticated the request, or None.
    :returns: The locators of the Proxy, its Provider (if it has one), the caller, the caller's account, and the
        API key (if there is one).
    """
    retval = [proxy.record_locator]
    if proxy.provider_id:  # type: ignore[attr-defined]
        retval.append(proxy.provider.record_locator)
    retval.extend([user_profile.record_locator, user_profile.account.record_locator])
    if api_key is not None:
        retval.append(api_key.record_locator)
    return retval


def check_budget(proxy: Proxy, user_profile: UserProfile, api_key: Optional[SmarterAuthToken] = None) -> None:
    """
    Refuse the request if a budget's resource lock forbids charges to the Proxy, its Provider, the caller, their account, or the API key.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param api_key: The Smarter API key that authenticated the request, or None.
    :raises ProxyBudgetExceededError: if one does.
    """
    locators = budget_resource_locators(proxy, user_profile, api_key)
    try:
        charge_authorization(locators, ChargeTypes.PROMPT_COMPLETION.value)
    except SmarterChargeAuthorizationError as e:
        raise ProxyBudgetExceededError(f"Proxy {proxy.name}: a budget forbids more charges. {e.message}") from e


###############################################################################
# Forwarding
###############################################################################
def forwarded_request_headers(proxy: Proxy, headers: Mapping[str, str], api_key: str) -> dict[str, str]:
    """
    The headers to send to the provider.

    The caller's, without those in :data:`~smarter.apps.proxy.const.DROPPED_REQUEST_HEADERS` and
    without the Proxy's auth header; then the Proxy's ``headers``; then the provider's API key.
    """
    replaced = {name.lower() for name in proxy.headers or {}} | {proxy.auth_header.lower()}
    retval = {
        name: value
        for name, value in headers.items()
        if name.lower() not in DROPPED_REQUEST_HEADERS and name.lower() not in replaced
    }
    retval.update(proxy.headers or {})
    retval[proxy.auth_header] = proxy.auth_header_value(api_key)
    return retval


def returned_response_headers(proxy: Proxy, headers: httpx.Headers) -> list[tuple[str, str]]:
    """
    The provider's response headers to return to the caller, and the name of the Proxy.

    :param proxy: The Proxy.
    :param headers: The provider's response headers.
    :returns: The headers, without those in :data:`~smarter.apps.proxy.const.DROPPED_RESPONSE_HEADERS`,
        followed by :data:`PROXY_RESPONSE_HEADER` with the Proxy's name.
    """
    retval = [(name, value) for name, value in headers.multi_items() if name.lower() not in DROPPED_RESPONSE_HEADERS]
    retval.append((PROXY_RESPONSE_HEADER, proxy.name))
    return retval


def _set_headers(response: HttpResponseBase, headers: list[tuple[str, str]]) -> None:
    for name, value in headers:
        if name.lower() in response.headers:
            response.headers[name] = f"{response.headers[name]}, {value}"
        else:
            response.headers[name] = value


class ProxyForwarder:
    """
    Forward one caller's request through one Proxy.

    :param proxy: The Proxy, e.g. from :func:`resolve_proxy`.
    :param user_profile: The caller, who is charged for the request.
    :param smarter_api_key: The Smarter API key that authenticated the request, which is also charged, and whose
        budgets it must respect; None in the web console, which authenticates by session.
    """

    def __init__(self, proxy: Proxy, user_profile: UserProfile, smarter_api_key: Optional[SmarterAuthToken] = None):
        self.proxy = proxy
        self.user_profile = user_profile
        self.smarter_api_key = smarter_api_key
        self.query_string = ""
        self.request_body = b""
        # replaced by forward(), once it knows the request's path.
        self.screen = ProxyGuardrailScreen(proxy, user_profile, smarter_api_key)

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} proxy={self.proxy.name} user_profile={self.user_profile}>"

    def api_key(self) -> str:
        """
        The provider's API key, from the Proxy's Secret.

        :raises ProxyConfigurationError: if the Proxy has no Secret, or it is expired or empty.
        """
        secret = self.proxy.secret
        if secret is None:
            raise ProxyConfigurationError(
                f"Proxy {self.proxy.name} has no API key: set its spec.apiKey, or its provider's API key."
            )
        if not self.proxy.may_use_secret(secret):
            raise ProxyConfigurationError(
                f"Proxy {self.proxy.name} may not use the API key Secret {secret.name}, which belongs to another "
                "account. Set its spec.apiKey to a Secret of your own."
            )
        if secret.is_expired():
            raise ProxyConfigurationError(f"Proxy {self.proxy.name}: its API key Secret {secret.name} has expired.")
        try:
            value = secret.get_secret(update_last_accessed=False)
        # pylint: disable=broad-except
        except Exception as e:
            raise ProxyConfigurationError(
                f"Proxy {self.proxy.name}: its API key Secret {secret.name} cannot be read."
            ) from e
        if not value:
            raise ProxyConfigurationError(f"Proxy {self.proxy.name}: its API key Secret {secret.name} is empty.")
        return value

    def check(self, path: str) -> str:
        """
        Check that the request may be forwarded, and return the provider's URL of the path.

        :raises ProxyError: if it may not.
        """
        proxy = self.proxy
        if not proxy.is_active:
            raise ProxyInactiveError(f"Proxy {proxy.name} is inactive.")
        if not proxy.is_path_allowed(path):
            allowed = ", ".join(proxy.allowed_paths or [])
            raise ProxyPathNotAllowedError(f"Proxy {proxy.name} does not allow the path '{path}'. Allowed: {allowed}.")
        url = proxy.upstream_url(path)
        if not url or not proxy.upstream_base_url:
            raise ProxyConfigurationError(f"Proxy {proxy.name} has no base URL, and neither does its provider.")
        check_upstream_host(proxy)
        check_budget(proxy, self.user_profile, self.smarter_api_key)
        return url

    def forward(
        self, method: str, path: str, query_string: str, headers: Mapping[str, str], body: bytes
    ) -> HttpResponseBase:
        """
        Forward a request to the provider, and return its response.

        :param method: e.g. POST.
        :param path: The path, relative to the Proxy's base URL, e.g. chat/completions.
        :param query_string: The request's query string, which is forwarded as it is.
        :param headers: The request's headers.
        :param body: The request's body, which is forwarded as it is.
        :raises ProxyError: if the request is refused, e.g. by a guardrail, or the provider cannot be
            reached. A provider's error response is not an exception: it is returned as it is.
        """
        started = time.monotonic()
        self.query_string = query_string
        self.request_body = body
        self.screen = ProxyGuardrailScreen(self.proxy, self.user_profile, self.smarter_api_key, path)
        try:
            url = self.check(path)
            body = self.screen_request(body)
            if query_string:
                url = f"{url}?{query_string}"
            request_headers = forwarded_request_headers(self.proxy, headers, self.api_key())
            # trust_env=False: the environment's proxy settings would send the request past the transport, which
            # applies them itself to the requests that the app sends.
            client = httpx.Client(
                transport=get_transport(),
                timeout=httpx.Timeout(float(self.proxy.timeout), connect=CONNECT_TIMEOUT),
                follow_redirects=False,
                trust_env=False,
            )
        except ProxyError as e:
            self._failed(method, path, e, started)
            raise
        try:
            upstream = client.send(
                client.build_request(method, url, headers=request_headers, content=body or None), stream=True
            )
        except httpx.TimeoutException as e:
            client.close()
            error: ProxyError = ProxyUpstreamTimeoutError(
                f"Proxy {self.proxy.name}: the provider did not respond in time: {e}"
            )
            self._failed(method, path, error, started)
            raise error from e
        except httpx.HTTPError as e:
            client.close()
            error = ProxyUpstreamError(f"Proxy {self.proxy.name}: the provider cannot be reached: {e}")
            self._failed(method, path, error, started)
            raise error from e

        headers_out = returned_response_headers(self.proxy, upstream.headers)
        content_type = upstream.headers.get("content-type", "")
        is_stream = content_type.startswith("text/event-stream")
        if is_stream and not self.screen.screens_response(upstream.status_code):
            response: HttpResponseBase = StreamingHttpResponse(
                stream_asynchronously(self._stream(client, upstream, method, path, started)),
                status=upstream.status_code,
            )
        else:
            response, blocked = self._read_whole(client, upstream, method, path, started)
            if blocked:
                headers_out = with_content_type(headers_out, "application/json")
        # Django's default content type is replaced by the provider's.
        del response.headers["Content-Type"]
        _set_headers(response, headers_out)
        return response

    def screen_request(self, body: bytes) -> bytes:
        """
        Run the Proxy's input guardrails on the request, and charge their LLM calls.

        :param body: The request's body.
        :returns: The body to send, which the guardrails may have redacted. It is also the body that is journaled.
        :raises ProxyGuardrailBlockedError: if a guardrail blocked the request.
        """
        try:
            screened = self.screen.screen_request(body)
        finally:
            self.charge_guardrails()
        self.request_body = screened
        return screened

    def charge_guardrails(self) -> None:
        """Charge the tokens of the guardrails' LLM calls, e.g. an LLM judge's, like the request's."""
        for guardrail_usage in self.screen.take_usage():
            usage = Usage(
                guardrail_usage.prompt_tokens,
                guardrail_usage.completion_tokens,
                guardrail_usage.total_tokens,
                guardrail_usage.model,
            )
            record_charges(
                self.proxy, self.user_profile, usage, self.smarter_api_key, provider=guardrail_usage.provider
            )

    def _read_whole(
        self, client: httpx.Client, upstream: httpx.Response, method: str, path: str, started: float
    ) -> tuple[HttpResponse, bool]:
        """
        Read the provider's whole response, screen it with the Proxy's output guardrails, and charge and journal it.

        :param client: The HTTP client, which is closed.
        :param upstream: The provider's response, which is closed.
        :param method: The HTTP method.
        :param path: The path, relative to the Proxy's base URL.
        :param started: When the request started, from :func:`time.monotonic`.
        :returns: The response to return, and whether a guardrail blocked it, in which case its body is the error,
            in JSON.
        :raises ProxyUpstreamError: if the provider's response was interrupted.
        """
        content_type = upstream.headers.get("content-type", "")
        try:
            content = upstream.read()
        except httpx.HTTPError as e:
            error = ProxyUpstreamError(f"Proxy {self.proxy.name}: the provider's response was interrupted: {e}")
            self._failed(method, path, error, started)
            raise error from e
        finally:
            upstream.close()
            client.close()
        usage = response_usage(content, content_type)
        status = upstream.status_code
        blocked = False
        if self.screen.screens_response(status):
            screened = self.screen.screen_response(content, content_type)
            self.charge_guardrails()
            content = screened.content
            if screened.blocked is not None:
                blocked = True
                content = json.dumps(screened.blocked.to_dict()).encode()
                status = int(screened.blocked.status)
                content_type = "application/json"
        captured = BodyCapture(self.proxy.journal_bodies)
        captured.feed(content)
        self._completed(method, path, status, usage, started, captured, content_type)
        response = HttpResponse(content, status=status)
        return response, blocked

    def _stream(
        self, client: httpx.Client, upstream: httpx.Response, method: str, path: str, started: float
    ) -> Iterator[bytes]:
        """Return the provider's event stream as it arrives, and charge and journal it when it ends."""
        reader = SSEUsageReader()
        captured = BodyCapture(self.proxy.journal_bodies)
        try:
            for chunk in upstream.iter_bytes():
                reader.feed(chunk)
                captured.feed(chunk)
                yield chunk
        except httpx.HTTPError as e:
            logger.warning(
                "Proxy %s: the provider's stream was interrupted: %s",
                self.proxy.name,
                e,
            )
        finally:
            upstream.close()
            client.close()
            reader.close()
            content_type = upstream.headers.get("content-type", "")
            self._completed(method, path, upstream.status_code, reader.usage or None, started, captured, content_type)

    def _completed(
        self,
        method: str,
        path: str,
        status: int,
        usage: Optional[Usage],
        started: float,
        captured: BodyCapture,
        content_type: str,
    ) -> None:
        """
        Charge the usage of a request that the provider answered, journal and record it, and send.

        ``proxy_request_completed``.

        :param method: The HTTP method.
        :param path: The path, relative to the Proxy's base URL.
        :param status: The provider's HTTP status.
        :param usage: The token usage that the response reported, or None.
        :param started: When the request started, from :func:`time.monotonic`.
        :param captured: The response's body, as far as the journal keeps it.
        :param content_type: The response's content type.
        """
        elapsed = time.monotonic() - started
        if usage:
            record_charges(self.proxy, self.user_profile, usage, self.smarter_api_key)
        response: SmarterDictType = {
            "status": status,
            "elapsed": round(elapsed, 3),
            "contentType": content_type,
            "usage": usage.as_dict() if usage else None,
        }
        if captured.enabled:
            response["body"] = journal_response_body(captured.body, content_type, captured.size)
        journal_proxy_request(
            self.proxy,
            self.user_profile,
            method,
            path,
            query_string=self.query_string,
            request_body=self.request_body,
            status=status,
            response=response,
        )
        self._record(method, path, status, usage, elapsed)
        proxy_request_completed.send(
            sender=self.__class__,
            proxy=self.proxy,
            user_profile=self.user_profile,
            method=method,
            path=path,
            status=status,
            usage=usage,
            elapsed=elapsed,
        )

    def _record(self, method: str, path: str, status: int, usage: Optional[Usage], elapsed: float) -> None:
        """
        Record the request for the Proxy's usage reports.

        A failure is logged, and never fails the request.

        :param method: The HTTP method.
        :param path: The path, relative to the Proxy's base URL.
        :param status: The provider's HTTP status, or the Proxy's own error status.
        :param usage: The token usage that the response reported, or None.
        :param elapsed: How long the request took, in seconds.
        """
        # pylint: disable=C0415
        from smarter.apps.proxy.tasks.queue import queue_record_proxy_request

        try:
            queue_record_proxy_request(
                self.proxy, self.user_profile, self.smarter_api_key, method, path, status, usage, elapsed
            )
        # pylint: disable=broad-except
        except Exception as e:
            logger.error("Proxy %s: failed to record a request: %s", self.proxy.name, e)

    def _failed(self, method: str, path: str, error: ProxyError, started: float) -> None:
        """
        Journal and record a request that the Proxy refused, or could not forward, and send ``proxy_request_failed``.

        :param method: The HTTP method.
        :param path: The path, relative to the Proxy's base URL.
        :param error: The error.
        :param started: When the request started, from :func:`time.monotonic`.
        """
        elapsed = time.monotonic() - started
        journal_proxy_request(
            self.proxy,
            self.user_profile,
            method,
            path,
            query_string=self.query_string,
            request_body=self.request_body,
            status=int(error.status),
            response=journal_error(error, elapsed),
        )
        self._record(method, path, int(error.status), None, elapsed)
        proxy_request_failed.send(
            sender=self.__class__,
            proxy=self.proxy,
            user_profile=self.user_profile,
            method=method,
            path=path,
            error=error,
            elapsed=elapsed,
        )


def _next_chunk(chunks: Iterator[bytes]) -> Optional[bytes]:
    """
    Read the next chunk of a stream, for :func:`stream_asynchronously`.

    :param chunks: The synchronous stream.
    :returns: The next chunk, or None when the stream has no more chunks.
    """
    return next(chunks, None)


async def stream_asynchronously(chunks: Iterator[bytes]) -> AsyncGenerator[bytes, None]:
    """
    Serve a synchronous stream, e.g. a provider's event stream read with httpx, as the ASGI server reads it.

    Django serves a :class:`~django.http.StreamingHttpResponse` whose content is a synchronous iterator by
    reading the whole iterator first, which is no stream at all: the client waited for the provider's whole
    response, and a thread was held for as long as it lasted. Each chunk is read here in the request's own
    thread, the one where its view ran, and passed on as soon as it arrives. When the stream ends, or the
    client disconnects, the iterator is closed, which runs its ``finally`` block, e.g.
    :meth:`ProxyForwarder._stream`'s charges, in the same thread.

    :param chunks: The synchronous stream.
    :returns: The same chunks, as an asynchronous iterator.
    :rtype: AsyncGenerator[bytes, None]
    """
    read = sync_to_async(_next_chunk, thread_sensitive=True)
    try:
        while True:
            chunk = await read(chunks)
            if chunk is None:
                break
            yield chunk
    finally:
        close = getattr(chunks, "close", None)
        if close is not None:
            await sync_to_async(close, thread_sensitive=True)()


__all__ = [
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
    "stream_asynchronously",
    "with_content_type",
]
