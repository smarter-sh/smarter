"""
Provide the base class of Smarter's middleware, and determine the address of a client.

**Middleware.** Django runs under a synchronous server in some environments and under an asynchronous one in others.
:class:`SmarterMiddlewareMixin` handles the difference, so that a subclass supports both.

**Client addresses.** Smarter runs behind proxies, so the address that Django reports for a request, ``REMOTE_ADDR``, is
that of the nearest proxy. The address of the client is in the ``X-Forwarded-For`` header, but a client can also send
this header itself, with a false address. The functions in this module evaluate it accordingly, and differ in their
purpose:

- :func:`client_ip` identifies a client for rate limits and for blocking abuse. It considers several headers, and
  returns only a public address.
- :func:`trusted_client_ip` is for access control, i.e. comparing the address with the networks that an API key permits.
  It considers only what the platform's own proxies report.

Never use :func:`client_ip` for access control, because a client can influence its result.
"""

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
"""
Matches the string representation of a ``unittest.mock`` object.

Some unit tests provide such an object as the address of a request.
"""

CLIENT_IP_META_KEYS = ("HTTP_X_FORWARDED_FOR", "HTTP_X_REAL_IP", "HTTP_CF_CONNECTING_IP", "REMOTE_ADDR")
"""
The entries of ``request.META`` that can contain the address of the client.

If the address can't be determined, only these are logged, because ``request.META`` also contains credentials.
"""


class SmarterMiddlewareMixin(SmarterHelperMixin):
    """
    Base class for middleware that supports synchronous and asynchronous servers.

    A subclass overrides ``__call__()``, and calls the implementation of this class to pass the request on:

    .. code-block:: python

        class TeapotMiddleware(SmarterMiddlewareMixin):
            def __call__(self, request):
                if request.path == "/teapot/":
                    return HttpResponse(status=418)
                return super().__call__(request)

    If the server is asynchronous, ``get_response`` is a coroutine function, and ``__call__()`` returns a coroutine, as
    Django requires. A subclass that inspects the response must therefore await it if :attr:`async_mode` is True.

    The class also provides methods that determine the client's address, :meth:`get_client_ip` and
    :meth:`trusted_client_ip`, and the methods of :class:`~smarter.common.mixins.helper_mixin.SmarterHelperMixin`.

    :param get_response: The next middleware, or the view. Django provides it.
    """

    smarter_process_id: int
    """A number that identifies this middleware object.

    See :meth:`set_smarter_process_id`.
    """

    def __init__(self, get_response, *args, **kwargs):
        """
        Store the next middleware, and determine whether it is asynchronous.

        :param get_response: The next middleware, or the view.
        :param args: Positional arguments for the next base class.
        :param kwargs: Keyword arguments for the next base class.
        """
        super().__init__(*args, **kwargs)
        self.async_mode = iscoroutinefunction(get_response)

        if self.async_mode:
            # Mark the class as async-capable, but do the actual switch

            # inside __call__ to avoid swapping out dunder methods
            markcoroutinefunction(self)

        self.get_response = get_response
        self.smarter_process_id = id(self)

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Pass a request on to the next middleware, and return the response.

        :param request: The request.
        :returns: The response, or a coroutine that returns it if the server is asynchronous.
        """
        if self.async_mode:
            return self.__acall__(request)

        self.set_smarter_process_id(request)
        result = self.get_response(request)
        assert isinstance(result, HttpResponseBase)
        response = result
        return response

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Pass a request on to the next middleware on an asynchronous server.

        :meth:`__call__` calls it.

        :param request: The request.
        :returns: The response.
        """
        self.set_smarter_process_id(request)
        result = self.get_response(request)
        assert not isinstance(result, HttpResponseBase)
        response = await result
        return response

    def set_smarter_process_id(self, request) -> None:
        """
        Set ``request.smarter_process_id`` to the id of the first middleware that handles the request.

        The value is that of the middleware object, not of the request, so all requests that a process handles have the
        same one. It can't be used to distinguish requests.

        :param request: The request. An existing value is preserved.
        """
        smarter_process_id = getattr(request, "smarter_process_id", None)
        if not smarter_process_id:
            setattr(request, "smarter_process_id", self.smarter_process_id)

    def get_client_ip(self, request) -> Optional[str]:
        """
        Return the public address of the client, for rate limits and for blocking abuse.

        The following sources are considered in this order, and the first public address is returned:

        1. ``X-Forwarded-For``, which :meth:`forwarded_client_ip` evaluates
        2. ``X-Real-IP``, which Traefik and Nginx set
        3. ``CF-Connecting-IP``, which Cloudflare sets
        4. ``REMOTE_ADDR``, the address of the direct peer

        On Kubernetes, a request passes through an optional CDN, the AWS Network Load Balancer and Traefik. The load
        balancer reports the client's address to Traefik with the proxy protocol, and Traefik adds it to
        ``X-Forwarded-For``. ``REMOTE_ADDR`` is the address of Traefik.

        .. warning::

            A client can set ``X-Real-IP`` and ``CF-Connecting-IP`` itself. Use :meth:`trusted_client_ip` for access
            control.

        :param request: The request.
        :returns: The address, or None if no source has a public one, as in local development. Outside of local
            development, this is logged as a warning. The log doesn't contain public addresses otherwise, because they
            are personal data.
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
        Extract the address of the client from an ``X-Forwarded-For`` header.

        Each proxy appends the address from which it received the request, so the header reads from the client on the
        left to the nearest proxy on the right. A client that sends the header itself controls the entries on the left.
        Only the entries that the platform's own proxies appended, on the right, are reliable. The method therefore
        evaluates the header from the right:

        1. Private addresses are skipped, because they belong to proxies within the platform's network.
        2. As many further entries are skipped as there are public proxies in front of the platform, such as CloudFront.
           The setting :attr:`~smarter.common.conf.Settings.platform_trusted_proxy_depth` contains their number.
        3. The next entry is the address of the client.

        For example, if the header is ``198.51.100.1, 203.0.113.9, 10.0.0.5`` and there are no public proxies, the
        client's address is ``203.0.113.9``. The first entry could be false.

        :param forwarded_for: The value of the header.
        :returns: The address of the client. If the header has too few entries, the request didn't pass through all
            proxies, and the first entry is returned.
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
        Return the address of the client, for access control.

        In contrast to :meth:`get_client_ip`, the headers ``X-Real-IP`` and ``CF-Connecting-IP`` are ignored, because a
        client can set them itself. Private addresses are returned, so that access can be restricted to the network of a
        VPN or an office.

        :param request: The request.
        :returns: The address from ``X-Forwarded-For``, or ``REMOTE_ADDR`` if the request doesn't have this header. None
            if it has neither, in which case access must be denied.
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
        """
        Return whether an address isn't that of a client on the internet.

        :param ip: The address.
        :returns: True if the address is private, loopback or link-local. Also True if it is malformed, which is logged
            as a warning, so that it is never used as the address of a client.
        """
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
        Return whether a request appears to come from a user who is signed in, or from an api client.

        It is a quick check for the presence of credentials. It doesn't verify them, so it must not be used to grant
        access.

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
    """
    Provides the address methods of :class:`SmarterMiddlewareMixin` to code that isn't middleware.

    Authentication classes and rate limits need the address of a client, but aren't part of the middleware chain. They
    call :func:`client_ip` or :func:`trusted_client_ip`, which use a shared object of this class.
    """

    def __init__(self):
        """Initialize the base class with a ``get_response`` function that is never called."""
        super().__init__(get_response=lambda request: None)


_client_address: Optional[ClientAddress] = None
"""The shared object that :func:`client_address` returns, or None before its first call."""


def client_address() -> ClientAddress:
    """
    Return the shared :class:`ClientAddress` object.

    It is created on the first call, and not when this module is imported.

    :returns: The object.
    """
    global _client_address  # pylint: disable=global-statement
    if _client_address is None:
        _client_address = ClientAddress()
    return _client_address


def client_ip(request: HttpRequest) -> Optional[str]:
    """
    Return the public address of the client of a request, for rate limits.

    A client can influence the result. Use :func:`trusted_client_ip` for access control.

    :param request: The request.
    :returns: The address, or None if the request has no public address. See
        :meth:`SmarterMiddlewareMixin.get_client_ip`.
    """
    address = client_address().get_client_ip(request)
    return address


def trusted_client_ip(request: HttpRequest) -> Optional[str]:
    """
    Return the address of the client of a request, for access control.

    The networks that an API key permits, and those of the MCPServer's operations endpoint, are compared with this
    address:

    .. code-block:: python

        allowed = address_in_networks(trusted_client_ip(request), networks)

    :param request: The request.
    :returns: The address, which can be a private one, or None if the request has none. See
        :meth:`SmarterMiddlewareMixin.trusted_client_ip`.
    """
    address = client_address().trusted_client_ip(request)
    return address


__all__ = [
    "ClientAddress",
    "SmarterMiddlewareMixin",
    "client_ip",
    "trusted_client_ip",
]
