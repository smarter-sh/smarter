"""
The variants of an LLMClient's A/B test that answer its chat sessions.

An LLMClient's ``spec.config.experiment`` compares the LLMClient as it is, the control, named ``a``, with variants
that change some of its prompt settings: its provider, model, system prompt, temperature and most tokens. In a split
experiment, each new chat session is assigned the control or one variant, by the variants' weights, and keeps it
(:class:`~smarter.apps.backoffice.prompt.models.ExperimentAssignment`). A person who signed in to the application that embeds
the chat, in an authenticated session, gets the same variant in every session, chosen from their per-LLMClient key.
An anonymous person's variant is chosen at random, per session.

A session is assigned when its first message is prompted, before its system prompt is written into its thread. A
session that started before the experiment did is not part of it, and keeps the control's settings.

:func:`session_settings` is the one place that the chat reads the settings that answer a session: the chat view, to
pick the provider, and the harness, for the model and the system prompt.

In a side-by-side experiment, a sample of the LLMClient's answers, the experiment's ``percent``, is paired with a
second answer from one of its variants, chosen at random, to the same thread. The person sees the two, unnamed and in a
random order, and picks the one they prefer, both or neither, or answers that they have no opinion either way, with the
feedback api. The pair is a
:class:`~smarter.apps.backoffice.prompt.models.ContentChoice` whose ``experiment`` is set, and each of whose options names its
variant, which the chat never sees. The answer that the person picks is the one that the thread keeps, and any other
answer keeps the control's: see :func:`picked_answers`.
"""

import hashlib
import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from django.db import IntegrityError, transaction

from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.experiment import (
    CONTROL_VARIANT,
    SIDE_BY_SIDE,
    SPLIT,
    TOTAL_WEIGHT,
    SAMLLMClientSpecConfigExperiment,
    SAMLLMClientSpecConfigExperimentPrompt,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .content_choices import VARIANT_KEY, check_answer
from .contract.models import (
    PromptChatApiContentChoiceAnswer,
)
from .models import (
    ContentChoice,
    ContentChoiceAnswer,
    ExperimentAssignment,
    Prompt,
)
from .tasks.queue import queue_save_content_choice_answer
from .thread import load_thread

if TYPE_CHECKING:
    from smarter.apps.frontoffice.llmclient.models import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

SIDE_BY_SIDE_QUESTION = "Which answer do you prefer?"
"""The question of a side-by-side pair."""

ANSWER_TITLES = ("Answer 1", "Answer 2")
"""The titles of a side-by-side pair's two answers, in the order that the chat shows them."""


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


def roll(experiment: SAMLLMClientSpecConfigExperiment, end_user: str) -> int:
    """
    Return a number from 0 to 99 that chooses a session's variant.

    :param experiment: The experiment.
    :param end_user: The per-LLMClient key of the person in an authenticated session, or empty for an anonymous one.
    :returns: For an authenticated person, a number that their key and the experiment's name decide, so that each of
        their sessions gets the same variant, and a new experiment may give them another. For an anonymous one, a
        random number.
    """
    if not end_user:
        number = secrets.randbelow(TOTAL_WEIGHT)
        return number
    seed = f"{experiment.name}:{end_user}".encode()
    digest = hashlib.sha256(seed).hexdigest()
    number = int(digest, 16) % TOTAL_WEIGHT
    return number


def choose_variant(experiment: SAMLLMClientSpecConfigExperiment, number: int) -> str:
    """
    Return the variant that a number from 0 to 99 chooses, by the weights.

    The control takes the first numbers, as many as its weight, and each variant the next ones, in the manifest's
    order. With variants b, of weight 30, and c, of weight 20, 0 to 49 are a, 50 to 79 are b and 80 to 99 are c.

    :param experiment: A split experiment.
    :param number: The number.
    :returns: ``a``, or a variant's name.
    """
    upper = experiment.control_weight()
    if number < upper:
        return CONTROL_VARIANT
    for variant in experiment.variants:
        upper += variant.weight or 0
        if number < upper:
            return variant.name
    # the weights add up to 100, so a number from 0 to 99 always falls in one: this is for a number out of range.
    return CONTROL_VARIANT


def has_started(prompt: Prompt) -> bool:
    """
    Return whether a chat session has already been prompted.

    :param prompt: The chat session.
    :returns: True if its thread has a message, which it has from its first prompt.
    """
    thread = load_thread(prompt.pk)
    started = len(thread) > 0
    return started


def assign(prompt: Prompt, experiment: SAMLLMClientSpecConfigExperiment) -> Optional[str]:
    """
    Return the variant that answers a chat session in a split experiment, assigning one to a new session.

    :param prompt: The chat session.
    :param experiment: Its LLMClient's split experiment.
    :returns: The variant's name, or None for a session that started before the experiment, which is not part of it.
    """
    assignment = ExperimentAssignment.objects.filter(prompt=prompt, experiment=experiment.name).first()
    if assignment is not None:
        return assignment.variant
    if has_started(prompt):
        return None
    number = roll(experiment, prompt.end_user)
    variant = choose_variant(experiment, number)
    try:
        # a savepoint, so that a session that two requests assign at once doesn't break the caller's transaction.
        with transaction.atomic():
            ExperimentAssignment.objects.create(prompt=prompt, experiment=experiment.name, variant=variant)
    except IntegrityError:
        # another request assigned it first: its variant is the session's.
        assignment = ExperimentAssignment.objects.get(prompt=prompt, experiment=experiment.name)
        return assignment.variant
    logger.info(
        "assigned chat session %s of LLMClient %s to variant %s of experiment %s",
        prompt.pk,
        prompt.llmclient_id,  # type: ignore[attr-defined]
        variant,
        experiment.name,
    )
    return variant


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


def side_by_side_experiment(llmclient: "LLMClient") -> Optional[SAMLLMClientSpecConfigExperiment]:
    """
    Return an LLMClient's side-by-side experiment.

    A side-by-side pair is answered with the feedback api, so an LLMClient whose chat shows neither feedback buttons
    nor swipes has no pairs to show.

    :param llmclient: The LLMClient.
    :returns: The experiment, or None when the LLMClient has none, or a split one, or takes no feedback.
    """
    experiment = llmclient.experiment_settings()
    if experiment is None or experiment.mode != SIDE_BY_SIDE:
        return None
    if not llmclient.feedback_buttons and not llmclient.feedback_swipe:
        return None
    return experiment


def is_sampled(experiment: SAMLLMClientSpecConfigExperiment) -> bool:
    """
    Return whether an answer is one of the sample that a side-by-side experiment pairs with a variant's.

    :param experiment: The side-by-side experiment.
    :returns: True for about ``percent`` answers in a hundred.
    """
    number = secrets.randbelow(TOTAL_WEIGHT)
    sampled = number < experiment.side_by_side_percent()
    return sampled


def side_by_side_variant(experiment: SAMLLMClientSpecConfigExperiment) -> SessionVariant:
    """
    Return the variant that writes the second answer of a side-by-side pair: one of the experiment's, at random.

    :param experiment: The side-by-side experiment.
    :returns: The variant.
    """
    variant = secrets.choice(experiment.variants)
    result = SessionVariant(experiment=experiment.name, variant=variant.name, changes=variant.prompt)
    return result


def pair_options(control_answer: str, variant: str, variant_answer: str) -> list[dict[str, str]]:
    """
    Return the options of a side-by-side pair: the control's answer and the variant's, in a random order.

    :param control_answer: The control's answer, which the thread has.
    :param variant: The name of the variant that wrote the other answer.
    :param variant_answer: The variant's answer.
    :returns: The two options, each with its title, its answer and its variant.
    """
    answers = [(CONTROL_VARIANT, control_answer), (variant, variant_answer)]
    # secrets.randbelow(2) is 0 or 1, and a 1 shows the variant's answer first.
    if secrets.randbelow(2) == 1:
        answers.reverse()
    options = []
    for title, (name, answer) in zip(ANSWER_TITLES, answers):
        option = {"title": title, "content": answer, VARIANT_KEY: name}
        options.append(option)
    return options


def side_by_side_choice(prompt: Prompt, message_id: str) -> Optional[ContentChoice]:
    """
    Return the side-by-side pair that one of a chat session's answers shows.

    :param prompt: The chat session.
    :param message_id: The id of the answer, the control's, which the thread has.
    :returns: The pair, with its answer if it has one, or None if the message shows none.
    """
    choices = ContentChoice.objects.filter(prompt=prompt, message_id=message_id).exclude(experiment="")
    choice = choices.select_related("answer").first()
    return choice


def save_pick(choice: ContentChoice, answer: PromptChatApiContentChoiceAnswer) -> ContentChoiceAnswer:
    """
    Save the person's pick of one of a side-by-side pair's answers, both, or neither.

    :param choice: The pair.
    :param answer: The pick.
    :returns: The saved pick.
    :raises SmarterValueError: If the pair has its pick already, or the pick doesn't fit it.
    """
    if getattr(choice, "answer", None) is not None:
        raise SmarterValueError("You have already picked one of these answers.")
    check_answer(choice, answer)
    row = ContentChoiceAnswer(content_choice=choice, picks=answer.picks, no_opinion=answer.no_opinion)
    queue_save_content_choice_answer(
        choice.prompt_id,  # type: ignore[attr-defined]
        choice.message_id,
        answer.picks,
        no_opinion=answer.no_opinion,
    )
    # the pick, as the chat shows it, before the worker has saved it. "answer" is the related name of
    # ContentChoiceAnswer.content_choice, which Django adds to ContentChoice, so the type checkers don't know it.
    setattr(choice, "answer", row)
    logger.info(
        "chat session %s picked %s of the side-by-side pair %s of experiment %s",
        choice.prompt_id,  # type: ignore[attr-defined]
        "no opinion" if answer.no_opinion else answer.picks,
        choice.pk,
        choice.experiment,
    )
    return row


def picked_variant(choice: ContentChoice) -> Optional[str]:
    """
    Return the variant whose answer the person picked from a side-by-side pair.

    :param choice: The pair, with its answer.
    :returns: The variant's name, or None when the pair waits for its pick, or the person picked both or neither.
    """
    answer = getattr(choice, "answer", None)
    if answer is None or len(answer.picks) != 1:
        return None
    number = answer.picks[0]
    option = choice.options[number - 1]
    variant: Optional[str] = option.get(VARIANT_KEY)
    return variant


def picked_answers(prompt: Prompt) -> dict[str, str]:
    """
    Return the variants' answers that a chat session's thread keeps, in place of the control's.

    :param prompt: The chat session.
    :returns: The answers that the person picked, by the id of the control's answer that each replaces.
    """
    answers: dict[str, str] = {}
    choices = ContentChoice.objects.filter(prompt=prompt, answer__isnull=False).exclude(experiment="")
    for choice in choices.select_related("answer").order_by("id"):
        variant = picked_variant(choice)
        if variant is None or variant == CONTROL_VARIANT:
            continue
        number = choice.answer.picks[0]  # type: ignore[attr-defined]
        option = choice.options[number - 1]
        answers[choice.message_id] = option.get("content", "")
    return answers


__all__ = [
    "ANSWER_TITLES",
    "SIDE_BY_SIDE_QUESTION",
    "SessionSettings",
    "SessionVariant",
    "assign",
    "choose_variant",
    "is_sampled",
    "pair_options",
    "picked_answers",
    "picked_variant",
    "roll",
    "save_pick",
    "session_settings",
    "session_variant",
    "settings_of",
    "side_by_side_choice",
    "side_by_side_experiment",
    "side_by_side_variant",
]
