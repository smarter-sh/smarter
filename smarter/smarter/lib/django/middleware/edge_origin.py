"""
Middleware that rejects requests that bypass the content delivery network and its firewall.

An environment's platform and API hosts can be placed behind Amazon CloudFront and AWS WAF (``edge_waf_enabled`` in
smarter-infrastructure). The load balancer remains publicly accessible, since it also serves deployed chatbots and
custom domains, which don't use CloudFront. A client could therefore bypass the WAF by sending a request with the header
``Host: platform.example.com`` directly to the load balancer.

To prevent this, CloudFront adds a secret header, ``X-Smarter-Edge``, to each request that it forwards. This middleware
responds with ``403`` to requests for these hosts without one of the secrets in
:attr:`~smarter.common.conf.Settings.platform_edge_origin_secrets`. The following requests aren't checked:

- Requests for other hosts, e.g. deployed chatbots.
- Requests without a public client address, e.g. Kubernetes probes, which are sent directly to the pod.
- All requests, if the setting is empty, which is the default.

The header is removed from the request after the check, so that the secret can't be recorded by subsequent code, such as
the journal.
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
"""The name of the header that contains the secret, which the CloudFront distribution adds."""

EDGE_META_KEY = "HTTP_X_SMARTER_EDGE"
"""The key of :data:`EDGE_HEADER` in ``request.META``."""


def edge_secrets() -> list[str]:
    """
    Return the accepted secrets, from the comma-separated ``platform_edge_origin_secrets`` setting.

    :returns: The secrets. The list is empty if the check is disabled.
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
    Return the hosts behind CloudFront, which are the platform and API domains of the environment.

    :returns: The host names, in lower case and without a port.
    """
    hosts = {
        smarter_settings.environment_platform_domain.lower(),
        smarter_settings.environment_api_domain.lower(),
    }
    return hosts


def request_host(request: HttpRequest) -> str:
    """
    Return the host name in the ``Host`` header of a request, without the port.

    Unlike ``request.get_host()``, this function doesn't validate the host against ``ALLOWED_HOSTS``. That is the
    responsibility of :class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware`, which
    exempts health checks. The ``X-Forwarded-Host`` header is ignored, since ``USE_X_FORWARDED_HOST`` is disabled.

    :param request: The HTTP request.
    :returns: The host name in lower case, or an empty string if it is missing or invalid.
    """
    raw_host = request.META.get("HTTP_HOST", "")
    domain, _ = split_domain_port(raw_host)
    return domain


def carries_secret(value: str, secrets: list[str]) -> bool:
    """
    Return whether the value of a header is one of the accepted secrets.

    The values are compared in constant time.

    :param value: The value of the header, or an empty string if it is missing.
    :param secrets: The accepted secrets.
    :returns: True if the value is an accepted secret.
    """
    found = False
    for secret in secrets:
        if hmac.compare_digest(value.encode(), secret.encode()):
            found = True
    return found


class SmarterEdgeOriginMiddleware(SmarterMiddlewareMixin):
    """
    Reject requests for the platform and API hosts that CloudFront and its firewall didn't forward.

    A request is accepted if its ``X-Smarter-Edge`` header contains one of the secrets in the
    ``platform_edge_origin_secrets`` setting. If the setting is empty, which is the default, nothing is rejected.
    Several secrets can be valid at the same time, so that an operator can replace one without an interruption.
    :mod:`smarter.lib.django.middleware.edge_origin` lists the requests that aren't checked.
    """

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Process a request in sync mode, or delegate to :meth:`__acall__` in async mode.

        :param request: The HTTP request.
        :returns: The response, ``403`` if the request is rejected, or a coroutine in async mode.
        """
        if self.async_mode:
            return self.__acall__(request)
        refusal = self.refusal(request)
        if refusal is not None:
            return refusal
        return super().__call__(request)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Process a request in async mode.

        :param request: The HTTP request.
        :returns: The response, or ``403`` if the request is rejected.
        """
        refusal = self.refusal(request)
        if refusal is not None:
            return refusal
        response = await super().__acall__(request)
        return response

    def refusal(self, request: HttpRequest) -> HttpResponseForbidden | None:
        """
        Check a request, and remove the secret header from it.

        :param request: The HTTP request.
        :returns: A ``403`` response if the request must be rejected, otherwise None.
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
