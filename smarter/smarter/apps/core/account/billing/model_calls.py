"""
Journaling and charging for the LLM calls that a resource makes itself, rather than an LLMClient answering a prompt.

Some features call an LLM provider in the background. A Guardrail's LLM judge evaluates a message, an Orchestrator's
semantic router chooses an LLMClient, and a media tool generates an image. The provider bills the platform for these
calls like any other, so each needs its own journal entry, and a charge to every resource that pays for it.

A caller journals the call first, and passes the entry's key to its charges, so that the usage reports can match them:

.. code-block:: python

    journal_key = journal_model_call(
        sender=charge_guardrail_usage,
        thing=SmarterJournalThings.GUARDRAIL,
        resource_locator=guardrail.record_locator,
        user_id=user_profile.user_id,
        request={"provider": "openai", "model": "gpt-6-luna"},
        response={"usage": token_usage_document(40, 6, 46)},
    )
    charge_model_call(locators, 40, 6, 46, provider="openai", model="gpt-6-luna", journal_key=journal_key)

A Proxy journals its requests itself, and calls only :func:`charge_model_call`.

Both functions only queue Celery tasks, and neither raises an error if that fails: a bookkeeping problem must not fail
the user's request.
"""

from collections.abc import Iterable
from http import HTTPStatus
from typing import Optional

from django.utils import timezone

from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.journal.context import journal_is_enabled, new_journal_key
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.signals import journal_entry_failed
from smarter.apps.core.journal.tasks.entries import SAMJournalEntryRecord
from smarter.apps.core.journal.tasks.queue import queue_journal_entry
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


def token_usage_document(prompt_tokens: int, completion_tokens: int, total_tokens: int) -> SmarterDictType:
    """
    Return the token usage of a call, in the form in which a journal entry's response stores it.

    :param prompt_tokens: The number of tokens in the prompt.
    :param completion_tokens: The number of tokens in the completion, which is 0 for embeddings.
    :param total_tokens: The total number of tokens.
    :returns: The counts, with camelCase keys.
    """
    return {
        "promptTokens": prompt_tokens,
        "completionTokens": completion_tokens,
        "totalTokens": total_tokens,
    }


def journal_model_call(
    *,
    sender: object,
    thing: SmarterJournalThings,
    resource_locator: str,
    user_id: Optional[int],
    request: SmarterDictType,
    response: SmarterDictType,
    api_key_locator: str = "",
) -> Optional[str]:
    """
    Queue the journal entry of one LLM provider call that a resource made for itself.

    The entry's command is ``prompt``. Nothing is journaled while the ``ENABLE_JOURNAL`` switch is off. If the entry
    can't be queued, the function sends :data:`~smarter.apps.core.journal.signals.journal_entry_failed` and returns None
    instead of raising the error.

    :param sender: The function that made the call, as the sender of ``journal_entry_failed``.
    :param thing: The kind of the resource that made the call.
    :param resource_locator: The record locator of the resource that made the call.
    :param user_id: The id of the user whose request led to the call, or None.
    :param request: A description of the call, e.g. the provider and the model. It must not contain the text that was
        sent.
    :param response: A description of the result, e.g. the token usage.
    :param api_key_locator: The record locator of the Smarter API key that sent the request, or empty.
    :returns: The entry's key, for :func:`charge_model_call`, or None if nothing was journaled.
    """
    if not journal_is_enabled():
        return None
    command = SmarterJournalCliCommands.PROMPT.value
    status = HTTPStatus.OK.value
    # pylint: disable=broad-exception-caught
    try:
        record = SAMJournalEntryRecord(
            key=new_journal_key(),
            resource_locator=resource_locator,
            api_key_locator=api_key_locator,
            created_at=timezone.now(),
            user_id=user_id,
            thing=thing.value,
            command=command,
            status_code=status,
            request=request,
            response=response,
        )
        queue_journal_entry(record)
    except Exception as e:
        # logged by smarter.apps.core.journal.receivers.journal_entry_failed_receiver().
        journal_entry_failed.send(
            sender=sender,
            user=user_id,
            thing=thing.value,
            command=command,
            status=status,
            request=None,
            response=response,
            error=e,
        )
        return None
    return record.key


def charge_model_call(
    resource_locators: Iterable[str],
    prompt_tokens: int,
    completion_tokens: int,
    total_tokens: int,
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    journal_key: Optional[str] = None,
    charge_type: ChargeTypes = ChargeTypes.PROMPT_COMPLETION,
    priced_as: Optional[str] = None,
) -> None:
    """
    Charge the tokens of one LLM provider call to each of the resources that pay for it.

    A Celery task creates each charge. If a charge can't be queued, the error is logged, and the other resources are
    still charged.

    :param resource_locators: The record locators of the resources.
    :param prompt_tokens: The number of tokens in the prompt.
    :param completion_tokens: The number of tokens in the completion, which is 0 for embeddings.
    :param total_tokens: The total number of tokens.
    :param provider: The Provider's name, to price the tokens.
    :param model: The model's name, to price the tokens.
    :param journal_key: The key of the call's journal entry, or None if it was not journaled.
    :param charge_type: What the call produced: a completion, or e.g. an image (:attr:`ChargeTypes.MEDIA`).
    :param priced_as: The name of the provider whose prices apply, if not ``provider``'s own.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.account.tasks.queue import queue_create_charge

    for resource_locator in resource_locators:
        # pylint: disable=broad-except
        try:
            queue_create_charge(
                resource_locator,
                charge_type.value,
                prompt_tokens,
                completion_tokens,
                total_tokens,
                provider=provider,
                model=model,
                journal_key=journal_key,
                priced_as=priced_as,
            )
        except Exception as e:
            logger.error("failed to charge %s: %s", resource_locator, e)


__all__ = ["charge_model_call", "journal_model_call", "token_usage_document"]
