"""
Routes a request for a Proxy's custom host to the Proxy's passthrough.

A Proxy with a verified custom domain answers at ``https://<name>.<domain>/<path>``, which it forwards to
``<baseUrl><path>``, as ``/api/v1/proxy/<name>/<path>`` does. django-hosts doesn't know these hosts, so it
gives them the default urlconf, the web console's. This middleware, which comes right after
django-hosts' and before
:class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware`, gives them
:mod:`smarter.apps.backoffice.proxy.api.v1.custom_host_urls` instead, and sets :data:`PROXY_ID_ATTRIBUTE` on the
request, which the security middleware accepts the host for, and which the passthrough view reads.
"""

from typing import Optional

from django.http import HttpRequest
from django.utils.deprecation import MiddlewareMixin

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .hosts import get_proxy_id_by_host

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.MIDDLEWARE_LOGGING, SmarterWaffleSwitches.PROXY_LOGGING]
)

PROXY_ID_ATTRIBUTE = "smarter_proxy_id"
"""The request attribute that holds the id of the Proxy whose custom host the request is for."""

CUSTOM_HOST_URLCONF = "smarter.apps.backoffice.proxy.api.v1.custom_host_urls"
"""The urlconf of a Proxy's custom host: every path is the Proxy's passthrough."""


def proxy_id_of(request: HttpRequest) -> Optional[int]:
    """
    Return the id of the Proxy whose custom host a request is for, as the middleware found it.

    :param request: The request, a Django or a Django REST framework one.
    :returns: The Proxy's id, or None if the request is not for a Proxy's custom host.
    """
    proxy_id = getattr(request, PROXY_ID_ATTRIBUTE, None)
    return proxy_id


class SmarterProxyCustomHostMiddleware(MiddlewareMixin):
    """
    Serve a request for a Proxy's custom host with the Proxy's passthrough.

    It does nothing while the Proxy app is disabled, with ``SMARTER_APP_PROXY_ENABLE=false``. The host is
    read as the client sent it, because ``request.get_host()`` raises for a host that
    Django doesn't allow; the security middleware validates it next.
    """

    def process_request(self, request: HttpRequest) -> None:
        """
        Give a request for a Proxy's custom host the passthrough's urlconf, and the Proxy's id.

        :param request: The request.
        :returns: None, so that the request continues.
        """
        if not smarter_settings.app_proxy_enable:
            return None
        host = request.META.get("HTTP_HOST")
        if not host:
            host = request.META.get("SERVER_NAME")
        proxy_id = get_proxy_id_by_host(host)
        if proxy_id is None:
            return None
        setattr(request, PROXY_ID_ATTRIBUTE, proxy_id)
        request.urlconf = CUSTOM_HOST_URLCONF  # type: ignore[attr-defined]
        logger.debug("%s is the custom host of the Proxy %s", host, proxy_id)
        return None


__all__ = [
    "CUSTOM_HOST_URLCONF",
    "PROXY_ID_ATTRIBUTE",
    "SmarterProxyCustomHostMiddleware",
    "proxy_id_of",
]
