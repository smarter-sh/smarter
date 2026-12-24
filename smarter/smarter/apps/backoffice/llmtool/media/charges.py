"""
Journal and charge a call that made, or read, a media file.

Each call to a Provider for a file is journaled under the LLMClient that asked for it, and charged as ``media`` to the
LLMClient, its Provider, and whoever pays: the media tools' files (:mod:`smarter.apps.backoffice.llmtool.media.toolkit`)
and a transcription of what a person said into the chat's microphone
(:mod:`smarter.apps.backoffice.llmtool.media.transcription`) alike.
"""

from dataclasses import dataclass, field
from typing import Callable, Optional

from smarter.apps.core.account.billing.model_calls import (
    charge_model_call,
    journal_model_call,
    token_usage_document,
)
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.journal.enum import SmarterJournalThings
from smarter.lib.typing import SmarterDictType


@dataclass
class MediaPayer:
    """
    Who pays for an LLMClient's media.

    :param llmclient_locator: The LLMClient's record locator: the journal files the call under it.
    :param charged_locators: The record locators to charge: the LLMClient, and whoever pays for it, e.g. the person
        billed and their account. The Provider of each call is charged too.
    :param user_id: The id of the user billed, for the journal.
    """

    llmclient_locator: str
    charged_locators: list[str] = field(default_factory=list)
    user_id: Optional[int] = None


@dataclass
class MediaUsage:
    """
    What a call to a Provider used.

    :param prompt_tokens: Its input tokens.
    :param completion_tokens: Its output tokens.
    :param total_tokens: Its tokens in all.
    :param seconds: The seconds of audio, for a model that counts them instead of tokens.
    """

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    seconds: float = 0.0


def charge_media(  # pylint: disable=too-many-arguments
    sender: Callable,
    payer: MediaPayer,
    *,
    kind: str,
    provider_name: str,
    provider_locator: str,
    model: str,
    usage: MediaUsage,
) -> None:
    """
    Journal a media call to a Provider, and charge its tokens as ``media``.

    :param sender: The function that made the call, which the journal names.
    :param payer: Who pays.
    :param kind: What the call made, or read: ``image``, ``speech`` or ``transcription``.
    :param provider_name: The Provider's name, to price the tokens.
    :param provider_locator: The Provider's record locator, which is charged too.
    :param model: The model, to price the tokens.
    :param usage: What the call used.
    """
    request: SmarterDictType = {"provider": provider_name, "model": model, "media": kind}
    if usage.seconds:
        request["seconds"] = usage.seconds
    usage_document = token_usage_document(usage.prompt_tokens, usage.completion_tokens, usage.total_tokens)
    journal_key = journal_model_call(
        sender=sender,
        thing=SmarterJournalThings.LLM_CLIENT,
        resource_locator=payer.llmclient_locator,
        user_id=payer.user_id,
        request=request,
        response={"usage": usage_document},
    )
    locators = [*payer.charged_locators, provider_locator]
    charge_model_call(
        locators,
        usage.prompt_tokens,
        usage.completion_tokens,
        usage.total_tokens,
        provider=provider_name,
        model=model,
        journal_key=journal_key,
        charge_type=ChargeTypes.MEDIA,
    )


__all__ = ["MediaPayer", "MediaUsage", "charge_media"]
