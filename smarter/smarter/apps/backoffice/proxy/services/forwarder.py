"""
Forward one caller's request to the provider: :class:`ProxyForwarder`.

It runs the steps that :mod:`smarter.apps.backoffice.proxy.services` describes, with the help of the package's other
modules.
"""

import time
from typing import Iterator, Mapping, Optional

import httpx
from django.http import HttpResponse, StreamingHttpResponse
from django.http.response import HttpResponseBase

from smarter.apps.backoffice.guardrail.services.charges import charge_guardrail_usage
from smarter.apps.backoffice.proxy.exceptions import (
    ProxyConfigurationError,
    ProxyError,
    ProxyInactiveError,
    ProxyPathNotAllowedError,
    ProxyUpstreamError,
    ProxyUpstreamTimeoutError,
)
from smarter.apps.backoffice.proxy.guardrails.screen import ProxyGuardrailScreen
from smarter.apps.backoffice.proxy.journal import (
    BodyCapture,
    journal_error,
    journal_proxy_request,
    journal_response_body,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.signals import (
    proxy_request_completed,
    proxy_request_failed,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import journal_is_enabled, new_journal_key
from smarter.lib import json, logging
from smarter.lib.django.http.streaming import stream_asynchronously
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .charges import check_budget, record_charges
from .headers import (
    forwarded_request_headers,
    returned_response_headers,
    set_headers,
    with_content_type,
)
from .transport import CONNECT_TIMEOUT, get_transport
from .upstream_host import check_upstream_host
from .usage import SSEUsageReader, Usage, response_usage

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])


class ProxyForwarder:
    """
    Forward one caller's request through one Proxy.

    :param proxy: The Proxy, e.g. from :func:`resolve_proxy`.
    :param user_profile: The caller, who is charged for the request.
    :param smarter_api_key: The Smarter API key that authenticated the request, which is also charged, and whose
        budgets it must respect; None in the web console, which authenticates by session.
    """

    def __init__(self, proxy: Proxy, user_profile: UserProfile, smarter_api_key: Optional[SmarterAuthToken] = None):
        """
        Initialize a forwarder for one request.

        :param proxy: The Proxy.
        :param user_profile: The caller, who is charged for the request.
        :param smarter_api_key: The Smarter API key that authenticated the request, or None in the web console.
        """
        self.proxy = proxy
        self.user_profile = user_profile
        self.smarter_api_key = smarter_api_key
        self.query_string = ""
        self.request_body = b""
        # chosen by forward(): the key of the request's journal entry, which its charges carry. It is passed on
        # explicitly, not through smarter.apps.core.journal.context, because a stream is charged and journaled after
        # forward() has returned.
        self.journal_key: Optional[str] = None
        # replaced by forward(), once it knows the request's path.
        self.screen = ProxyGuardrailScreen(proxy, user_profile, smarter_api_key)

    def __repr__(self) -> str:
        """
        Return the class, the Proxy's name and the caller, for debugging.

        :returns: The text. The caller's profile is masked.
        """
        return f"<{self.__class__.__name__} proxy={self.proxy.name} user_profile={self.user_profile}>"

    def api_key(self) -> str:
        """
        Return the provider's API key, from the Proxy's Secret.

        :returns: The API key.
        :raises ProxyConfigurationError: If the Proxy has no Secret, may not use it, or it is expired, unreadable or
            empty.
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

    def api_key_locator(self) -> str:
        """
        Return the record locator of the Smarter API key that sent the request, for its journal entry.

        :returns: The locator, or an empty string without an API key.
        """
        if self.smarter_api_key is None:
            return ""
        return self.smarter_api_key.record_locator

    def check(self, path: str) -> str:
        """
        Check that the request may be forwarded, and return the provider's URL of its path.

        :param path: The path, relative to the Proxy's base URL.
        :returns: The URL.
        :raises ProxyInactiveError: If the Proxy is inactive.
        :raises ProxyPathNotAllowedError: If callers may not use the path.
        :raises ProxyConfigurationError: If the Proxy has no base URL, or its host is not public.
        :raises ProxyUpstreamError: If the host cannot be resolved.
        :raises ProxyBudgetExceededError: If a budget forbids the charges.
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
        Forward the request to the provider, and return its response.

        A provider's error response is not an exception: it is returned as it is.

        :param method: The HTTP method, e.g. ``POST``.
        :param path: The path, relative to the Proxy's base URL, e.g. ``chat/completions``.
        :param query_string: The request's query string, which is forwarded as it is.
        :param headers: The request's headers.
        :param body: The request's body, which is forwarded as it is, unless a guardrail redacts it.
        :returns: The provider's response, streamed if it is an event stream that no guardrail screens, or the error of
            a guardrail that blocked the answer.
        :raises ProxyError: If the request is refused, e.g. by a guardrail, or the provider cannot be reached.
        """
        started = time.monotonic()
        self.query_string = query_string
        self.request_body = body
        self.journal_key = None
        if journal_is_enabled():
            self.journal_key = new_journal_key()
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
        set_headers(response, headers_out)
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
        """
        Journal and charge the guardrails' LLM calls, e.g. an LLM judge's.

        Each is charged to its Guardrail, the Provider that it called, the Proxy, the caller, their account and the
        API key, with a journal entry of its own. See :mod:`smarter.apps.backoffice.guardrail.services.charges`.
        """
        charge_guardrail_usage(
            self.screen.take_usage(), self.user_profile, self.proxy.record_locator, self.smarter_api_key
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
        """
        Yield the provider's event stream as it arrives, and charge and journal it when it ends.

        :param client: The HTTP client, which is closed.
        :param upstream: The provider's response, which is closed.
        :param method: The HTTP method.
        :param path: The path, relative to the Proxy's base URL.
        :param started: When the request started, from :func:`time.monotonic`.
        :yields: The chunks of the stream.
        """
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
        Charge the usage of a request that the provider answered, journal it, and send ``proxy_request_completed``.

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
            record_charges(self.proxy, self.user_profile, usage, self.smarter_api_key, journal_key=self.journal_key)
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
            key=self.journal_key,
            api_key_locator=self.api_key_locator(),
            elapsed=elapsed,
        )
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

    def _failed(self, method: str, path: str, error: ProxyError, started: float) -> None:
        """
        Journal a request that the Proxy refused, or could not forward, and send ``proxy_request_failed``.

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
            key=self.journal_key,
            api_key_locator=self.api_key_locator(),
            elapsed=elapsed,
        )
        proxy_request_failed.send(
            sender=self.__class__,
            proxy=self.proxy,
            user_profile=self.user_profile,
            method=method,
            path=path,
            error=error,
            elapsed=elapsed,
        )


__all__ = ["ProxyForwarder"]
