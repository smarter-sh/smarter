"""SmarterMiddlewareMixin: A mixin for middleware classes with helper functions."""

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
"""The ``request.META`` keys that :meth:`SmarterMiddlewareMixin.get_client_ip` reads, and logs when it finds no ip."""


class SmarterMiddlewareMixin(SmarterHelperMixin):
    """
    A mixin for middleware classes with helper functions.

    The initialization
    is a blatant copy of Django 6x cors middleware. This this is our base
    case for working with ASGI and sync middlewares.

    This mixin provides utilities for extracting client IP addresses,
    checking authentication indicators, and other middleware-related helpers.
    Inherits from :class:`SmarterHelperMixin`.

    Adds a `smarter_process_id` attribute to the request which is helpful for
    caching and logging to correlate logs across the same request flow, especially
    in async contexts where thread-local storage is not reliable.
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
        Set smarter_process_id on request if not already set.

        This has to consider
        the pipeline of middlewares. Each middleware class sets its own unique
        smarter_process_id, but if a previous middleware has already set the request
        object's smarter_process_id then we should not overwrite it. This allows all middlewares
        in the pipeline to share the same process ID for logging and caching purposes.
        """
        smarter_process_id = getattr(request, "smarter_process_id", None)
        if not smarter_process_id:
            setattr(request, "smarter_process_id", self.smarter_process_id)

    def get_client_ip(self, request) -> Optional[str]:
        """
        Get client IP address from request.

        This method attempts to determine the original client IP address,
        accounting for proxies, load balancers, and CDNs. It checks common
        headers set by proxies and falls back to ``REMOTE_ADDR``.

        Notes
        -----
        - On Kubernetes the path is client → (a CDN) → AWS Network Load Balancer → Traefik →
          Django. The load balancer passes the client's address to Traefik with proxy protocol,
          and Traefik writes ``X-Forwarded-For``, which :meth:`forwarded_client_ip` reads.
        - Django sees ``REMOTE_ADDR`` as Traefik's address, not the client's.
        - If using Cloudflare, it adds the ``CF-Connecting-IP`` header.

        :param request: The Django request object.
        :type request: HttpRequest
        :return: The detected client IP address, or None if not found.
        :rtype: Optional[str]
        """

        forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if forwarded_for:
            client_ip = self.forwarded_client_ip(forwarded_for)
            # Validate it's not a private IP (load balancer/proxy IP)
            if not self._is_private_ip(client_ip):
                logger.debug(
                    "Using X-Forwarded-For: %s",
                    client_ip,
                )
                return client_ip

        # Check X-Real-IP (set by Nginx ingress controller and Traefik)
        real_ip = request.META.get("HTTP_X_REAL_IP")
        if real_ip and not self._is_private_ip(real_ip.strip()):
            logger.debug(
                "Using X-Real-IP: %s",
                real_ip.strip(),
            )
            return real_ip.strip()

        # Check Cloudflare connecting IP if using Cloudflare
        cf_ip = request.META.get("HTTP_CF_CONNECTING_IP")
        if cf_ip and not self._is_private_ip(cf_ip.strip()):
            logger.debug(
                "Using CF-Connecting-IP: %s",
                cf_ip.strip(),
            )
            return cf_ip.strip()

        # Fallback to REMOTE_ADDR (will be load balancer IP in AWS)
        remote_addr = request.META.get("REMOTE_ADDR", "127.0.0.1")
        logger.debug(
            "Falling back to REMOTE_ADDR: %s",
            remote_addr,
        )

        if not self._is_private_ip(remote_addr):
            logger.debug(
                "Using REMOTE_ADDR: %s",
                remote_addr,
            )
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
        Return the client's address from an ``X-Forwarded-For`` header, as Traefik passes it on.

        Traefik discards the header from senders it doesn't trust, and appends the address that
        connected to it, so only the entries that a trusted proxy wrote can be believed, counted
        from the right. The leftmost entry is whatever the client wrote, whenever a proxy is in
        front. Private addresses at the right end are the platform's own hops, and are skipped.
        :attr:`~smarter.common.conf.SmarterSettings.platform_trusted_proxy_depth` says how many
        public proxies, e.g. CloudFront, come before them: the client's address is that many
        entries further left.

        :param forwarded_for: The header's value, e.g. ``"203.0.113.9, 198.51.100.7"``.
        :returns: The client's address. When the header has no more entries than there are proxies,
            the request didn't come through them, and its first entry is the client's.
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
        Return the request's client address from what the platform's own proxies wrote, for an address allowlist.

        Unlike :meth:`get_client_ip`, which serves the rate limits, it reads no header that a client can set
        itself (``X-Real-IP``, ``CF-Connecting-IP``), and it keeps private addresses, so that an allowlist may name
        a VPN's or an office's private range: the ``X-Forwarded-For`` entry that :meth:`forwarded_client_ip`
        chooses at the trusted proxies' depth, or else ``REMOTE_ADDR``, the address that connected.

        :param request: The request.
        :returns: The address, or None if the request has neither.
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
        """Check if IP is in private/internal ranges."""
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
        Check if request has authentication indicators (cookies, headers, etc.).

        This method inspects the request for common authentication signals,
        such as session cookies, CSRF tokens, authorization headers, API keys,
        or Django's built-in authentication.

        :param request: The Django request object.
        :type request: HttpRequest
        :return: True if authentication indicators are present, False otherwise.
        :rtype: bool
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
    """
    Finds a request's client address, as the platform's middleware does, outside of a middleware.

    :class:`SmarterMiddlewareMixin` knows which headers carry the client's address behind the platform's
    proxies. It is a middleware, so its constructor needs a ``get_response`` callable, which is never called here.
    """

    def __init__(self):
        """Create the helper, with a ``get_response`` that is never called."""
        super().__init__(get_response=lambda request: None)


_client_address: Optional[ClientAddress] = None
"""The one :class:`ClientAddress` of the process, created on first use."""


def client_address() -> ClientAddress:
    """Return the process's one :class:`ClientAddress`, creating it on the first call."""
    global _client_address  # pylint: disable=global-statement
    if _client_address is None:
        _client_address = ClientAddress()
    return _client_address


def client_ip(request: HttpRequest) -> Optional[str]:
    """
    Return the public IP address of a request's client, for the rate limits: :meth:`SmarterMiddlewareMixin.get_client_ip`.

    :param request: The request.
    :returns: The address, or None if it cannot be determined.
    """
    address = client_address().get_client_ip(request)
    return address


def trusted_client_ip(request: HttpRequest) -> Optional[str]:
    """
    Return a request's client address for an address allowlist: :meth:`SmarterMiddlewareMixin.trusted_client_ip`.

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
