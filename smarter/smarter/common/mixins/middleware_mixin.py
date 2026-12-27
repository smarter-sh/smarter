"""A base class for middleware, and functions that determine the client address of a request."""

import ipaddress
import re
from collections.abc import Awaitable
from typing import Optional

from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.http import HttpRequest
from django.http.response import HttpResponseBase

from smarter.common.conf import smarter_settings
from smarter.common.utils import (
    is_authenticated_request,
)

from .helper_mixin import SmarterHelperMixin
from .logger import logger

MOCK_REGEX = re.compile(r"<MagicMock|<Mock|mock\\.MagicMock|mock\\.Mock", re.IGNORECASE)

CLIENT_IP_META_KEYS = ("HTTP_X_FORWARDED_FOR", "HTTP_X_REAL_IP", "HTTP_CF_CONNECTING_IP", "REMOTE_ADDR")
"""The ``request.META`` keys that can contain the client's address."""


class SmarterMiddlewareMixin(SmarterHelperMixin):
    """
    Base class for middleware that supports both synchronous and asynchronous servers.

    As in Django's own middleware, ``__call__()`` returns a coroutine if ``get_response`` is a coroutine function.

    The middleware also sets ``request.smarter_process_id``, which identifies a request in the log and in cache keys.
    Thread-local storage isn't suitable for this purpose, because an asynchronous server handles many requests in one
    thread.

    :param get_response: The next middleware or the view.
    """

    smarter_process_id: int

    def __init__(self, get_response, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.async_mode = iscoroutinefunction(get_response)

        if self.async_mode:
            # Mark the class as async-capable, but do the actual switch

            # inside __call__ to avoid swapping out dunder methods
            markcoroutinefunction(self)

        self.get_response = get_response
        self.smarter_process_id = id(self)

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        if self.async_mode:
            return self.__acall__(request)

        self.set_smarter_process_id(request)
        result = self.get_response(request)
        assert isinstance(result, HttpResponseBase)
        response = result
        return response

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:

        self.set_smarter_process_id(request)
        result = self.get_response(request)
        assert not isinstance(result, HttpResponseBase)
        response = await result
        return response

    def set_smarter_process_id(self, request) -> None:
        """
        Set ``request.smarter_process_id``, unless an earlier middleware has already set it.

        :param request: The request.
        """
        smarter_process_id = getattr(request, "smarter_process_id", None)
        if not smarter_process_id:
            setattr(request, "smarter_process_id", self.smarter_process_id)

    def get_client_ip(self, request) -> Optional[str]:
        """
        Return the public IP address of the client.

        The headers are checked in this order: ``X-Forwarded-For``, ``X-Real-IP``, ``CF-Connecting-IP`` and
        ``REMOTE_ADDR``. Private addresses are ignored.

        On Kubernetes, a request passes through an optional CDN, the AWS Network Load Balancer and Traefik. The load
        balancer sends the client's address to Traefik with the proxy protocol, and Traefik adds it to
        ``X-Forwarded-For``. ``REMOTE_ADDR`` is therefore the address of Traefik. See :meth:`forwarded_client_ip`.

        An IP address is personal data, so the log contains the name of the header but not the public address.

        :param request: The request.
        :returns: The address, or None if the request has no public address.
        """

        forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if forwarded_for:
            client_ip = self.forwarded_client_ip(forwarded_for)
            # Validate it's not a private IP (load balancer/proxy IP)
            if not self._is_private_ip(client_ip):
                logger.debug("using X-Forwarded-For.")
                return client_ip

        # Check X-Real-IP (set by Nginx ingress controller and Traefik)
        real_ip = request.META.get("HTTP_X_REAL_IP")
        if real_ip and not self._is_private_ip(real_ip.strip()):
            logger.debug("using X-Real-IP.")
            return real_ip.strip()

        # Check Cloudflare connecting IP if using Cloudflare
        cf_ip = request.META.get("HTTP_CF_CONNECTING_IP")
        if cf_ip and not self._is_private_ip(cf_ip.strip()):
            logger.debug("using CF-Connecting-IP.")
            return cf_ip.strip()

        # Fallback to REMOTE_ADDR (will be load balancer IP in AWS)
        remote_addr = request.META.get("REMOTE_ADDR", "127.0.0.1")

        if not self._is_private_ip(remote_addr):
            logger.debug("using REMOTE_ADDR.")
            return remote_addr

        if request.path.replace("/", "") not in self.amnesty_urls and not smarter_settings.environment_is_local:
            # Only the headers that locate the client are logged: request.META also holds the
            # Authorization header and the session cookie.
            ip_headers = {}
            for header in CLIENT_IP_META_KEYS:
                ip_headers[header] = request.META.get(header)
            logger.warning(
                "Could not determine client IP: %s, ip headers: %s",
                self.smarter_build_absolute_uri(request=request),
                ip_headers,
            )
        return None

    def forwarded_client_ip(self, forwarded_for: str) -> str:
        """
        Return the client's address from an ``X-Forwarded-For`` header.

        Each proxy appends the address of its peer to the header, so only the rightmost entries, which trusted proxies
        added, are reliable. A client can set the leftmost ones itself. Private addresses at the right belong to the
        platform's own proxies, and are skipped. The setting
        :attr:`~smarter.common.conf.Settings.platform_trusted_proxy_depth` is the number of public proxies, such as
        CloudFront, to the right of the client's address.

        :param forwarded_for: The value of the header, e.g. ``"203.0.113.9, 198.51.100.7"``.
        :returns: The address of the client. If the header has no more entries than there are public proxies, the
            request didn't pass through them, and the first entry is returned.
        """
        entries = []
        for entry in forwarded_for.split(","):
            entries.append(entry.strip())
        while len(entries) > 1 and self._is_private_ip(entries[-1]):
            entries.pop()
        depth = smarter_settings.platform_trusted_proxy_depth
        if len(entries) <= depth:
            return entries[0]
        position = len(entries) - 1 - depth
        client_ip = entries[position]
        return client_ip

    def trusted_client_ip(self, request: HttpRequest) -> Optional[str]:
        """
        Return the client's address for an address allowlist.

        Unlike :meth:`get_client_ip`, this method doesn't read headers that a client can set, such as ``X-Real-IP`` and
        ``CF-Connecting-IP``. It also returns private addresses, so that an allowlist can contain the private network of
        a VPN or an office.

        :param request: The request.
        :returns: The address from ``X-Forwarded-For``, or else ``REMOTE_ADDR``, or None if the request has neither.
        """
        forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if forwarded_for:
            client_ip = self.forwarded_client_ip(forwarded_for)
            return client_ip
        remote_addr = request.META.get("REMOTE_ADDR")
        if not remote_addr:
            return None
        return remote_addr

    def _is_private_ip(self, ip):
        """Return whether an address is private, loopback, link-local or malformed."""
        try:
            ip_obj = ipaddress.ip_address(ip)
            return ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local
        except ValueError as e:
            # Regex to match MagicMock or mock object string representations
            ip_str = str(ip)
            class_name = getattr(ip, "__class__", type(ip)).__name__
            if MOCK_REGEX.search(ip_str) or "Mock" in class_name:
                logger.warning("Mock object detected as IP: %s", ip_str)
            else:
                logger.warning(
                    "Invalid IP address: %s, error: %s",
                    ip_str,
                    e,
                )
            return True

    def has_auth_indicators(self, request):
        """
        Return whether a request carries any credentials, without validating them.

        :param request: The request.
        :returns: True if the request has a session or CSRF cookie, an ``Authorization`` or ``X-API-Key`` header, or an
            authenticated user.
        """

        # Check for Django session cookie
        if request.COOKIES.get("sessionid"):
            return True

        # Check for CSRF token (indicates active session)
        if request.COOKIES.get("csrftoken"):
            return True

        # Check for Authorization header
        if request.META.get("HTTP_AUTHORIZATION"):
            return True

        # Check for API key header
        if request.META.get("HTTP_X_API_KEY"):
            return True

        # Check if user is authenticated (Django built-in)
        if is_authenticated_request(request):
            return True

        return False


class ClientAddress(SmarterMiddlewareMixin):
    """Gives code other than middleware access to the client address methods of :class:`SmarterMiddlewareMixin`."""

    def __init__(self):
        """Initialize the mixin with a ``get_response`` function that is never called."""
        super().__init__(get_response=lambda request: None)


_client_address: Optional[ClientAddress] = None
"""The shared :class:`ClientAddress`, which :func:`client_address` creates."""


def client_address() -> ClientAddress:
    """Return the shared :class:`ClientAddress`, and create it on the first call."""
    global _client_address  # pylint: disable=global-statement
    if _client_address is None:
        _client_address = ClientAddress()
    return _client_address


def client_ip(request: HttpRequest) -> Optional[str]:
    """
    Return the public IP address of a request's client, for rate limits.

    See :meth:`SmarterMiddlewareMixin.get_client_ip`.

    :param request: The request.
    :returns: The address, or None if the request has no public address.
    """
    address = client_address().get_client_ip(request)
    return address


def trusted_client_ip(request: HttpRequest) -> Optional[str]:
    """
    Return the address of a request's client, for an address allowlist.

    See :meth:`SmarterMiddlewareMixin.trusted_client_ip`.

    :param request: The request.
    :returns: The address, or None if the request has none.
    """
    address = client_address().trusted_client_ip(request)
    return address


__all__ = [
    "ClientAddress",
    "SmarterMiddlewareMixin",
    "client_ip",
    "trusted_client_ip",
]
