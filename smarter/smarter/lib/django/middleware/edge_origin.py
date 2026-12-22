"""
Middleware that refuses a request for the platform or api host that didn't come through the edge.

When smarter-infrastructure puts Amazon CloudFront and AWS WAF in front of an environment's platform
and api hosts (``edge_waf_enabled``, issue #1301), the load balancer behind them is still on the
internet: it serves the deployed chatbots and custom domains, which CloudFront doesn't front. A client
could send ``Host: platform.example.com`` straight to it, and skip the WAF.

So CloudFront adds a secret header, ``X-Smarter-Edge``, to every request it forwards, and this
middleware refuses, with a ``403``, a request from the internet for either host that doesn't carry
one of :attr:`~smarter.common.conf.SmarterSettings.platform_edge_origin_secrets`. It leaves alone:

- every other host, e.g. a deployed chatbot's, which reaches the load balancer directly;
- a request with no public client address, e.g. Kubernetes' probes, which reach the pod directly;
- every request, while the setting is empty, which is the default.

The header is removed from the request once it is checked, so that nothing after this middleware,
e.g. the journal, can record the secret.
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable

from django.http import HttpRequest, HttpResponseBase, HttpResponseForbidden
from django.http.request import split_domain_port

from smarter.common.conf import smarter_settings
from smarter.common.mixins import SmarterMiddlewareMixin
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MIDDLEWARE_LOGGING])

EDGE_HEADER = "X-Smarter-Edge"
"""The header in which CloudFront sends the secret.

smarter-infrastructure's distribution sets it.
"""

EDGE_META_KEY = "HTTP_X_SMARTER_EDGE"
"""The ``request.META`` key of :data:`EDGE_HEADER`."""


def edge_secrets() -> list[str]:
    """
    Return the secrets that a request may carry, from ``platform_edge_origin_secrets``.

    :returns: The secrets, in order, or an empty list when the check is off.
    """
    setting = smarter_settings.platform_edge_origin_secrets
    if setting is None:
        return []
    secrets = []
    for secret in setting.get_secret_value().split(","):
        secret = secret.strip()
        if secret:
            secrets.append(secret)
    return secrets


def edge_hosts() -> set[str]:
    """
    Return the hosts that CloudFront fronts: the environment's platform and api domains.

    :returns: The host names, in lower case, without a port.
    """
    hosts = {
        smarter_settings.environment_platform_domain.lower(),
        smarter_settings.environment_api_domain.lower(),
    }
    return hosts


def request_host(request: HttpRequest) -> str:
    """
    Return the host that Django routes the request by, its ``Host`` header, without its port.

    Unlike ``request.get_host()``, it doesn't check the host against ``ALLOWED_HOSTS``, which
    :class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` does, and skips for
    a health check's path. ``USE_X_FORWARDED_HOST`` is off, so a client's ``X-Forwarded-Host`` can't
    change it.

    :param request: The incoming request.
    :returns: The host, in lower case, or an empty string.
    """
    raw_host = request.META.get("HTTP_HOST", "")
    domain, _ = split_domain_port(raw_host)
    return domain


def carries_secret(value: str, secrets: list[str]) -> bool:
    """
    Whether a header's value is one of the secrets, compared in constant time.

    :param value: The header's value, or an empty string.
    :param secrets: The secrets that are accepted.
    :returns: True if it is one of them.
    """
    found = False
    for secret in secrets:
        if hmac.compare_digest(value.encode(), secret.encode()):
            found = True
    return found


class SmarterEdgeOriginMiddleware(SmarterMiddlewareMixin):
    """Refuse a request from the internet for the platform or api host without CloudFront's secret header."""

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Refuse the request, or hand it on.

        :param request: The incoming request.
        :returns: A ``403``, or the response of the rest of the chain (a coroutine in async mode).
        """
        if self.async_mode:
            return self.__acall__(request)
        refusal = self.refusal(request)
        if refusal is not None:
            return refusal
        return super().__call__(request)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Refuse the request, or hand it on, in async mode.

        :param request: The incoming request.
        :returns: A ``403``, or the response of the rest of the chain.
        """
        refusal = self.refusal(request)
        if refusal is not None:
            return refusal
        response = await super().__acall__(request)
        return response

    def refusal(self, request: HttpRequest) -> HttpResponseForbidden | None:
        """
        Check the request, and remove the secret header from it.

        :param request: The incoming request.
        :returns: A ``403`` if the request must be refused, otherwise None.
        """
        secrets = edge_secrets()
        if not secrets:
            return None
        value = request.META.pop(EDGE_META_KEY, "")
        host = request_host(request)
        if host not in edge_hosts():
            return None
        client_ip = self.get_client_ip(request)
        if client_ip is None:
            return None
        if carries_secret(value, secrets):
            return None
        logger.warning("refused a request for %s%s that didn't come through the edge.", host, request.path)
        response = HttpResponseForbidden()
        return response


__all__ = ["EDGE_HEADER", "SmarterEdgeOriginMiddleware"]
