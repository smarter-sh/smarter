"""
What a provider itself billed, read from its own organization usage and cost api, to compare with what Smarter recorded.

Smarter records every call that it makes to a Provider (a :class:`~smarter.apps.core.account.models.Charge` per call, tied
to its journal entry), but a provider bills its whole organization: every key and every project, including usage that never went through
this platform, such as a developer's key or a test suite. A Provider's usage report shows a superuser both, and the
difference. :func:`read_billing` reads the provider's billing with the Provider's admin API key, the Secret named
``<provider name>_admin_api_key`` (:func:`admin_api_key`), from:

- OpenAI's Costs and Usage apis, with an OpenAI Admin key: :mod:`smarter.apps.backoffice.provider.billing.openai_costs`;
- Anthropic's Admin api cost and usage reports, with an Anthropic Admin key:
  :mod:`smarter.apps.backoffice.provider.billing.anthropic_costs`.

Which one is read is decided by the Provider's API host, or by its name when it has no base URL
(:func:`billing_vendor`). Other providers publish no such api, and are ``unsupported``. Each answer is cached for
:data:`BILLING_CACHE_TIMEOUT` seconds; a failure is never cached.
"""

import urllib.parse
from datetime import date
from decimal import Decimal
from typing import Callable, Optional

from cache_results import cache_results

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ProviderBilling,
)
from smarter.apps.backoffice.provider.billing.anthropic_costs import (
    read_anthropic_billing,
)
from smarter.apps.backoffice.provider.billing.base import (
    BilledUsage,
    ProviderBillingError,
)
from smarter.apps.backoffice.provider.billing.openai_costs import read_openai_billing
from smarter.apps.backoffice.provider.const import ADMIN_API_KEY_SECRET_SUFFIX
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING])

BILLING_CACHE_TIMEOUT = 15 * 60
"""Seconds that a provider's billing is cached.

Providers report costs hours late, so a fresher read adds nothing.
"""

BillingReader = Callable[[str, Optional[str], date, date], BilledUsage]
"""A vendor's reader: its admin key, the platform's key, and a range's first and last days."""

READERS: dict[str, BillingReader] = {
    "openai": read_openai_billing,
    "anthropic": read_anthropic_billing,
}
"""The reader of each vendor whose billing Smarter can read."""

VENDOR_HOSTS: dict[str, str] = {
    "api.openai.com": "openai",
    "api.anthropic.com": "anthropic",
}
"""The vendor of each API host whose billing Smarter can read."""


def billing_vendor(provider: Provider) -> Optional[str]:
    """
    Whose billing api a Provider's usage is billed by, from its API host, or from its name when it has no base URL.

    :param provider: The Provider.
    :returns: A key of :data:`READERS`, or None if Smarter can't read the Provider's billing.
    """
    if provider.base_url:
        host = urllib.parse.urlparse(provider.base_url).hostname or ""
        retval = VENDOR_HOSTS.get(host.lower())
        return retval
    name = provider.name.lower()
    if name in READERS:
        return name
    return None


def admin_api_key_secret_name(provider: Provider) -> str:
    """
    The name of the Secret that holds a Provider's admin API key, e.g. ``openai_admin_api_key``.

    :param provider: The Provider.
    :returns: The Secret's name.
    """
    retval = f"{provider.name.lower()}{ADMIN_API_KEY_SECRET_SUFFIX}"
    return retval


def admin_api_key(provider: Provider) -> Optional[str]:
    """
    A Provider's admin API key: the value of the Secret :func:`admin_api_key_secret_name`, owned by the Provider's owner.

    :param provider: The Provider.
    :returns: The key, or None if there is no such Secret. Never log it.
    """
    name = admin_api_key_secret_name(provider)
    secret = Secret.objects.filter(name=name, user_profile_id=provider.user_profile_id).first()  # type: ignore[attr-defined]
    if secret is None:
        return None
    retval = secret.get_secret()
    return retval


@cache_results(timeout=BILLING_CACHE_TIMEOUT)
def cached_billed_usage(provider_id: int, start: date, end: date) -> BilledUsage:
    """
    What a Provider's vendor billed over a range of days, read with the Provider's admin key, and cached.

    The keys are read inside, so that they are never part of the cache's key, nor logged with it.

    :param provider_id: The Provider's id.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The usage.
    :raises ProviderBillingError: if the Provider has no admin key, no vendor, or the vendor refused or failed.
        A failure is not cached.
    """
    provider = Provider.objects.get(pk=provider_id)
    vendor = billing_vendor(provider)
    if vendor is None:
        raise ProviderBillingError(f"Smarter can't read the billing of Provider {provider.name}.")
    admin_key = admin_api_key(provider)
    if not admin_key:
        raise ProviderBillingError(f"Provider {provider.name} has no admin API key Secret.")
    try:
        # The key that the platform sends with its requests, to recognize the platform's own key among the
        # organization's keys in the vendor's billing, chosen as Provider.authorization_header chooses it: the
        # environment's key first, then the Provider's api_key Secret. Without one, no billed key is marked.
        production_key: Optional[str] = provider.production_api_key(mask=False)
    except SmarterConfigurationError:
        production_key = None
    if production_key is None and provider.api_key:
        production_key = provider.api_key.get_secret()
    reader = READERS[vendor]
    retval = reader(admin_key, production_key, start, end)
    logger.debug("read the %s billing of Provider %s, %s to %s", vendor, provider.name, start, end)
    return retval


def read_billing(provider: Provider, start: date, end: date, recorded_cost: Decimal) -> ProviderBilling:
    """
    What a Provider's vendor billed over a range of days, beside what Smarter recorded.

    It never raises: a Provider without an admin key is ``not_configured``, one whose vendor Smarter can't read is
    ``unsupported``, and a vendor's refusal or failure is an ``error``, with its message.

    :param provider: The Provider.
    :param start: The range's first day.
    :param end: The range's last day.
    :param recorded_cost: The cost of every call that Smarter recorded to the Provider over the range, in USD.
    :returns: The billing.
    """
    recorded = float(recorded_cost)
    vendor = billing_vendor(provider)
    if vendor is None:
        message = "This provider has no usage and cost api that Smarter can read."
        retval = ProviderBilling(
            status="unsupported", message=message, vendor="", fetched_at=None, recorded_cost=recorded
        )
        return retval
    if not admin_api_key(provider):
        secret_name = admin_api_key_secret_name(provider)
        message = (
            f"Create the Secret {secret_name}, with the provider's admin API key, to compare with the provider's "
            "billing."
        )
        retval = ProviderBilling(
            status="not_configured", message=message, vendor=vendor, fetched_at=None, recorded_cost=recorded
        )
        return retval
    try:
        billed = cached_billed_usage(provider.pk, start, end)
    except ProviderBillingError as e:
        logger.warning("Provider %s: its billing could not be read.", provider.name)
        retval = ProviderBilling(status="error", message=str(e), vendor=vendor, fetched_at=None, recorded_cost=recorded)
        return retval
    billed_cost = float(billed.billed_cost)
    unrecorded_cost = float(billed.billed_cost - recorded_cost)
    retval = ProviderBilling(
        status="ok",
        message="",
        vendor=vendor,
        fetched_at=billed.fetched_at,
        billed_cost=billed_cost,
        recorded_cost=recorded,
        unrecorded_cost=unrecorded_cost,
        days=billed.days,
        line_items=billed.line_items,
        projects=billed.projects,
        api_keys=billed.api_keys,
    )
    return retval


__all__ = [
    "BILLING_CACHE_TIMEOUT",
    "READERS",
    "ProviderBillingError",
    "admin_api_key",
    "admin_api_key_secret_name",
    "billing_vendor",
    "cached_billed_usage",
    "read_billing",
]
