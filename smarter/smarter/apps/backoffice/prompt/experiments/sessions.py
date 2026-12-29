"""
The prompt settings that answer a chat session: its LLMClient's, with the changes of its variant.

:func:`session_settings` is what the chat and the harness call. They never read the settings from the LLMClient, which
would ignore a split experiment.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from smarter.apps.backoffice.prompt.models import (
    Prompt,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
    SPLIT,
    SAMLLMClientSpecConfigExperimentPrompt,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .split import assign

if TYPE_CHECKING:
    from smarter.apps.frontoffice.llmclient.models import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


@dataclass(frozen=True)
class SessionVariant:
    """
    The variant of a split experiment that answers a chat session.

    :param experiment: The experiment's name.
    :param variant: ``a``, the control, or the name of one of its variants.
    :param changes: The prompt settings that the variant changes, or None for the control, or for a variant that the
        experiment no longer has, whose sessions the control answers.
    """

    experiment: str
    variant: str
    changes: Optional[SAMLLMClientSpecConfigExperimentPrompt]


@dataclass(frozen=True)
class SessionSettings:
    """
    The prompt settings that answer a chat session: its LLMClient's, with its variant's changes.

    :param provider: The LLM provider's name.
    :param model: The model, or None for the provider's default.
    :param system_role: The system prompt, or None for none.
    :param temperature: The temperature, or None for the provider's default.
    :param max_tokens: The most tokens of an answer, or None for the provider's default.
    :param variant: The session's variant, or None when no split experiment answers it.
    """

    provider: Optional[str]
    model: Optional[str]
    system_role: Optional[str]
    temperature: Optional[float]
    max_tokens: Optional[int]
    variant: Optional[SessionVariant]


def session_variant(prompt: Prompt) -> Optional[SessionVariant]:
    """
    Return the variant of its LLMClient's split experiment that answers a chat session.

    :param prompt: The chat session.
    :returns: The variant, or None when the LLMClient has no split experiment, or the session is not part of it.
    """
    experiment = prompt.llmclient.experiment_settings()
    if experiment is None or experiment.mode != SPLIT:
        return None
    variant_name = assign(prompt, experiment)
    if variant_name is None:
        return None
    variant = experiment.variant_named(variant_name)
    changes = variant.prompt if variant is not None else None
    result = SessionVariant(experiment=experiment.name, variant=variant_name, changes=changes)
    return result


def settings_of(llmclient: "LLMClient", variant: Optional[SessionVariant]) -> SessionSettings:
    """
    Return an LLMClient's prompt settings, with a variant's changes.

    A variant that changes the provider, and not the model, uses its provider's default model, because the
    LLMClient's model is its own provider's.

    :param llmclient: The LLMClient.
    :param variant: The variant, or None for the LLMClient's own settings.
    :returns: The settings. Their model is None for the provider's default model.
    """
    provider = llmclient.provider
    model = llmclient.default_model
    system_role = llmclient.default_system_role
    temperature = llmclient.default_temperature
    max_tokens = llmclient.default_max_tokens
    changes = variant.changes if variant is not None else None
    if changes is not None:
        if changes.provider is not None and changes.provider != provider:
            provider = changes.provider
            model = None
        if changes.defaultModel is not None:
            model = changes.defaultModel
        if changes.defaultSystemRole is not None:
            system_role = changes.defaultSystemRole
        if changes.defaultTemperature is not None:
            temperature = changes.defaultTemperature
        if changes.defaultMaxTokens is not None:
            max_tokens = changes.defaultMaxTokens
    settings = SessionSettings(
        provider=provider,
        model=model,
        system_role=system_role,
        temperature=temperature,
        max_tokens=max_tokens,
        variant=variant,
    )
    return settings


def session_settings(prompt: Prompt) -> SessionSettings:
    """
    Return the prompt settings that answer a chat session, assigning a new session to a variant of a split experiment.

    :param prompt: The chat session.
    :returns: Its LLMClient's settings, with its variant's changes, if it has one.
    """
    variant = session_variant(prompt)
    settings = settings_of(prompt.llmclient, variant)
    if variant is not None:
        logger.debug(
            "chat session %s is answered by variant %s of experiment %s, model %s",
            prompt.pk,
            variant.variant,
            variant.experiment,
            settings.model,
        )
    return settings


__all__ = [
    "SessionSettings",
    "SessionVariant",
    "session_settings",
    "session_variant",
    "settings_of",
]
