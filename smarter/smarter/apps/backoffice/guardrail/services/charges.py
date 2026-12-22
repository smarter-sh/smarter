"""
Journal and charge the guardrails' own LLM provider calls, e.g. an LLM judge's.

A guardrail's call costs what any model call costs, so it is charged like one: to the Guardrail, to the Provider
that it called, to the LLMClient or Proxy whose request it screened, and to the user, the account and the Smarter
API key that sent that request. So budgets count it, and the usage reports of the Provider, the LLMClient or the
Proxy show it, under the Guardrail's name.

Each call is also a journal entry of its own (thing ``Guardrail``, command ``prompt``), whose key its charges carry,
and whose ``resource_locator`` is the Guardrail's, as a prompt's entry is its LLMClient's. The entry holds what was
called and its usage, never the screened text.

.. code-block:: python

    with metered_usage() as meter:
        pipeline.run_pre(payload)
    charge_guardrail_usage(meter, user_profile, source_locator=llmclient.record_locator)
"""

from collections.abc import Iterable
from typing import Optional

from smarter.apps.backoffice.guardrail.services.strategies.clients import GuardrailUsage
from smarter.apps.core.account.model_calls import (
    charge_model_call,
    journal_model_call,
    token_usage_document,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.enum import SmarterJournalThings
from smarter.lib.typing import SmarterDictType


def charged_locators(
    usage: GuardrailUsage,
    user_profile: UserProfile,
    source_locator: str,
    smarter_api_key: Optional[SmarterAuthToken] = None,
) -> list[str]:
    """
    The record locators of everything that a guardrail's call is charged to.

    :param usage: The call.
    :param user_profile: Who pays for the request that the guardrail screened.
    :param source_locator: The record locator of the LLMClient or Proxy whose request it screened, or empty.
    :param smarter_api_key: The Smarter API key that sent the request, or None.
    :returns: The Guardrail's, the Provider's, the source's, the user's, the account's and the key's, as far as
        they are known.
    """
    candidates = [usage.guardrail_locator, usage.provider_locator, source_locator]
    retval = [locator for locator in candidates if locator]
    retval.append(user_profile.record_locator)
    retval.append(user_profile.account.record_locator)
    if smarter_api_key is not None:
        retval.append(smarter_api_key.record_locator)
    return retval


def journal_guardrail_call(
    usage: GuardrailUsage,
    user_profile: UserProfile,
    source_locator: str,
    smarter_api_key: Optional[SmarterAuthToken] = None,
) -> Optional[str]:
    """
    Queue the journal entry of one guardrail's LLM provider call.

    Nothing is journaled while the ``ENABLE_JOURNAL`` switch is off. A failure sends
    :data:`~smarter.apps.core.journal.signals.journal_entry_failed`, and is never raised.

    :param usage: The call.
    :param user_profile: Who pays for the request that the guardrail screened.
    :param source_locator: The record locator of the LLMClient or Proxy whose request it screened, or empty.
    :param smarter_api_key: The Smarter API key that sent the request, or None.
    :returns: The entry's key, which the call's charges carry, or None if nothing was journaled.
    """
    request: SmarterDictType = {
        "guardrail": usage.guardrail_locator,
        "provider": usage.provider,
        "model": usage.model,
        "source": source_locator,
    }
    response: SmarterDictType = {
        "usage": token_usage_document(usage.prompt_tokens, usage.completion_tokens, usage.total_tokens),
    }
    api_key_locator = smarter_api_key.record_locator if smarter_api_key is not None else ""
    return journal_model_call(
        sender=journal_guardrail_call,
        thing=SmarterJournalThings.GUARDRAIL,
        resource_locator=usage.guardrail_locator,
        user_id=user_profile.user_id,  # type: ignore[attr-defined]
        request=request,
        response=response,
        api_key_locator=api_key_locator,
    )


def charge_guardrail_usage(
    meter: Iterable[GuardrailUsage],
    user_profile: UserProfile,
    source_locator: str = "",
    smarter_api_key: Optional[SmarterAuthToken] = None,
) -> None:
    """
    Journal and charge each of the guardrails' LLM provider calls of a :func:`metered_usage` context.

    The charges are created by a Celery task. A failure is logged, and never fails the request.

    :param meter: The calls.
    :param user_profile: Who pays for the request that the guardrails screened.
    :param source_locator: The record locator of the LLMClient or Proxy whose request they screened, or empty.
    :param smarter_api_key: The Smarter API key that sent the request, or None.
    """
    for usage in meter:
        journal_key = journal_guardrail_call(usage, user_profile, source_locator, smarter_api_key)
        locators = charged_locators(usage, user_profile, source_locator, smarter_api_key)
        charge_model_call(
            locators,
            usage.prompt_tokens,
            usage.completion_tokens,
            usage.total_tokens,
            provider=usage.provider,
            model=usage.model,
            journal_key=journal_key,
        )


__all__ = ["charge_guardrail_usage", "charged_locators", "journal_guardrail_call"]
