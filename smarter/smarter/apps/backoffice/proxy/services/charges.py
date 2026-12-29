"""
The charges of a Proxy's requests, and the budgets that may forbid them.

A request is charged to everything that :func:`budget_resource_locators` names: the Proxy, its Provider, the caller, the
caller's account, and the Smarter API key. :func:`check_budget` runs before the request is forwarded, and
:func:`record_charges` after the provider answered.
"""

from typing import Optional

from smarter.apps.backoffice.provider.pricing import priced_provider_name
from smarter.apps.backoffice.proxy.exceptions import ProxyBudgetExceededError
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.billing.model_calls import charge_model_call
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.models.budget import (
    SmarterChargeAuthorizationError,
    charge_authorization,
)
from smarter.apps.core.account.models.charge import ChargeTypes
from smarter.apps.core.drf.models import SmarterAuthToken

from .usage import Usage


def budget_resource_locators(
    proxy: Proxy, user_profile: UserProfile, api_key: Optional[SmarterAuthToken] = None
) -> list[str]:
    """
    Return the record locators of everything that a request is charged to, and whose budgets it must respect.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param api_key: The Smarter API key that authenticated the request, or None.
    :returns: The locators of the Proxy, its Provider (if it has one), the caller, the caller's account, and the API key
        (if there is one).
    """
    retval = [proxy.record_locator]
    if proxy.provider_id:  # type: ignore[attr-defined]
        retval.append(proxy.provider.record_locator)
    retval.extend([user_profile.record_locator, user_profile.account.record_locator])
    if api_key is not None:
        retval.append(api_key.record_locator)
    return retval


def check_budget(proxy: Proxy, user_profile: UserProfile, api_key: Optional[SmarterAuthToken] = None) -> None:
    """
    Refuse the request if the resource lock of a budget forbids its charges.

    The budgets are those of everything that :func:`budget_resource_locators` names.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param api_key: The Smarter API key that authenticated the request, or None.
    :raises ProxyBudgetExceededError: If a budget forbids them.
    """
    locators = budget_resource_locators(proxy, user_profile, api_key)
    try:
        charge_authorization(locators, ChargeTypes.PROMPT_COMPLETION.value)
    except SmarterChargeAuthorizationError as e:
        raise ProxyBudgetExceededError(f"Proxy {proxy.name}: a budget forbids more charges. {e.message}") from e


def record_charges(
    proxy: Proxy,
    user_profile: UserProfile,
    usage: Usage,
    api_key: Optional[SmarterAuthToken] = None,
    journal_key: Optional[str] = None,
) -> None:
    """
    Charge the tokens of a request to everything that :func:`budget_resource_locators` names.

    A Celery task creates the charges. A failure is logged, and never fails the request.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param usage: The request's token usage.
    :param api_key: The Smarter API key that authenticated the request, or None, e.g. in the web console.
    :param journal_key: The key of the request's journal entry, which the charges carry, or None while the journal is
        off.
    """
    provider = None
    priced_as = None
    if proxy.provider_id:  # type: ignore[attr-defined]
        provider = proxy.provider.name
        priced_as = priced_provider_name(proxy.provider)
    charge_model_call(
        budget_resource_locators(proxy, user_profile, api_key),
        usage.prompt_tokens,
        usage.completion_tokens,
        usage.total_tokens,
        provider=provider,
        model=usage.model,
        journal_key=journal_key,
        priced_as=priced_as,
    )


__all__ = ["budget_resource_locators", "check_budget", "record_charges"]
