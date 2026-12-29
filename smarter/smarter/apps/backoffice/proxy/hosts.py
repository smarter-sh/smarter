"""
The Proxies' custom hosts: which Proxy answers a request's host.

A Proxy that has a verified :class:`~smarter.apps.core.customdomain.models.CustomDomain` is served at its
custom host, ``<name>.<domain>`` (:attr:`~smarter.apps.backoffice.proxy.models.Proxy.custom_host`), e.g.
``openai.llm.example.com``, besides ``/api/v1/proxy/<name>/``.
:class:`~smarter.apps.backoffice.proxy.middleware.SmarterProxyCustomHostMiddleware` asks
:func:`get_proxy_id_by_host` for every request, so the answer is cached by host, and a host that is not
under a verified custom domain is answered without a query.
"""

from typing import Optional

from cache_results import cache_results

from smarter.apps.core.customdomain.models import (
    CustomDomain,
    get_cached_verified_domains,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import Proxy

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])


def normalize_host(host: Optional[str]) -> str:
    """
    Return a request's host as the cache knows it: lowercased, without its port or a trailing dot.

    :param host: The host, e.g. ``OpenAI.llm.example.com:443``.
    :returns: The host, e.g. ``openai.llm.example.com``, or an empty string.
    """
    host = str(host or "").strip().lower()
    host = host.split(":")[0]
    host = host.rstrip(".")
    return host


def split_custom_host(host: str) -> Optional[tuple[str, str]]:
    """
    Split a host into its first label and the verified custom domain under which it is.

    :param host: A normalized host, e.g. ``openai.llm.example.com``.
    :returns: The label and the domain, e.g. ``("openai", "llm.example.com")``, or None if the host is not
        directly under a verified custom domain.
    """
    label, _, domain = host.partition(".")
    if not label or not domain:
        return None
    verified_domains = get_cached_verified_domains()
    if domain not in verified_domains:
        return None
    return label, domain


@cache_results()
def _get_cached_proxy_id_by_host(host: str) -> Optional[int]:
    """
    Return the id of the Proxy whose custom host is ``host``, from the cache or the database.

    :param host: A normalized host, directly under a verified custom domain.
    :returns: The Proxy's id, or None if no Proxy has the host.
    """
    parts = split_custom_host(host)
    if parts is None:
        return None
    label, domain = parts
    proxies = Proxy.objects.filter(
        custom_domain__domain_name=domain,
        custom_domain__verification_status=CustomDomain.VerificationStatusChoices.VERIFIED,
    ).select_related("custom_domain")
    for proxy in proxies:
        if proxy.rfc1034_compliant_name == label:
            logger.debug("resolved %s to the Proxy %s", host, proxy.name)
            return proxy.pk
    return None


def get_proxy_id_by_host(host: Optional[str]) -> Optional[int]:
    """
    Return the id of the Proxy that answers a host, if the host is a Proxy's custom host.

    A host that is not directly under a verified custom domain, e.g. the platform's own, is answered without a query or
    a cache lookup of its own, so that the hosts that the cache keeps are bounded.

    :param host: The request's host, with or without its port.
    :returns: The Proxy's id, or None.
    """
    normalized = normalize_host(host)
    if not normalized:
        return None
    if split_custom_host(normalized) is None:
        return None
    proxy_id = _get_cached_proxy_id_by_host(normalized)
    return proxy_id


def invalidate_cached_proxy_by_host(host: Optional[str]) -> None:
    """
    Drop the cached answer for a host, e.g. once a Proxy is given it, renamed, or deleted.

    :param host: The host, e.g. :attr:`~smarter.apps.backoffice.proxy.models.Proxy.custom_host_name`.
    """
    normalized = normalize_host(host)
    if not normalized:
        return
    _get_cached_proxy_id_by_host.invalidate(normalized)  # type: ignore[attr-defined]


__all__ = [
    "get_proxy_id_by_host",
    "invalidate_cached_proxy_by_host",
    "normalize_host",
    "split_custom_host",
]
