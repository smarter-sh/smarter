"""
Which prices price a Provider's tokens.

:class:`~smarter.apps.core.account.models.LLMPrices` keys its prices on a Provider's name. The built-in Providers
(``openai``, ``anthropic``, ...) have prices, from the price catalog and the Smarter LLM Price Checker. A Provider that
an account creates with a name of its own, e.g. ``anthropic_messages_check``, has none until an operator adds them, so
its tokens would cost nothing, and a budget that measures cost would never stop it. :func:`priced_provider_name` gives
such a Provider the prices of the Provider whose API host it sends its requests to.
"""

import urllib.parse
from typing import Optional

from cache_results import cache_results

from smarter.apps.core.account.models import LLMPrices
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import Provider

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING])

PRICED_PROVIDER_CACHE_TIMEOUT = 600
"""Seconds that a Provider's priced name is cached: a price added for the Provider's own name is used after at most this long."""


def api_host(base_url: Optional[str]) -> str:
    """
    The host of a Provider's base URL, in lower case.

    :param base_url: The base URL, e.g. ``https://api.anthropic.com/v1/``.
    :returns: The host, e.g. ``api.anthropic.com``, or an empty string if there is no base URL.
    """
    if not base_url:
        return ""
    parsed = urllib.parse.urlparse(base_url)
    host = parsed.hostname or ""
    retval = host.lower()
    return retval


def has_prices(provider_name: str) -> bool:
    """
    Whether any price is keyed on a Provider's name.

    :param provider_name: The name, matched ignoring case, as prices are.
    :returns: True if there is at least one price.
    """
    retval = LLMPrices.objects.filter(provider__iexact=provider_name).exists()
    return retval


@cache_results(timeout=PRICED_PROVIDER_CACHE_TIMEOUT)
def priced_provider_name_by_id(provider_id: int) -> Optional[str]:
    """
    The name whose prices price a Provider's tokens.

    Cached by :func:`priced_provider_name`.

    :param provider_id: The Provider's id.
    :returns: The Provider's own name if any price is keyed on it; else the name of a priced Provider with the same API
        host; else the Provider's own name. None if there is no such Provider.
    """
    provider = Provider.objects.filter(pk=provider_id).only("name", "base_url").first()
    if provider is None:
        return None
    if has_prices(provider.name):
        return provider.name
    host = api_host(provider.base_url)
    if not host:
        return provider.name
    # the host is in the url, so icontains narrows the rows; each one's host is then compared exactly.
    same_host = Provider.objects.filter(base_url__icontains=host).exclude(pk=provider.pk).only("name", "base_url")
    for other in same_host.order_by("pk"):
        if api_host(other.base_url) != host:
            continue
        if has_prices(other.name):
            logger.debug("provider %s is priced as %s, which shares its API host", provider_id, other.name)
            return other.name
    return provider.name


def priced_provider_name(provider: Optional[Provider]) -> Optional[str]:
    """
    The name whose prices price a Provider's tokens: its own, or that of the Provider whose API it calls.

    A Provider with prices of its own is priced with them. One without, whose base URL is a priced Provider's API host,
    e.g. a Provider of another name that sends its requests to ``api.anthropic.com``, is priced as that Provider, at
    the vendor's published prices. Any other Provider keeps its own name, and its tokens cost nothing until an operator
    adds its prices.

    :param provider: The Provider, or None.
    :returns: The name to price its tokens with, or None without a Provider.
    """
    if provider is None or provider.pk is None:
        return None
    retval = priced_provider_name_by_id(provider.pk)
    return retval


__all__ = ["api_host", "has_prices", "priced_provider_name", "priced_provider_name_by_id"]
