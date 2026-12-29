"""
The pairs of a side-by-side experiment: a sample of the LLMClient's answers, each beside a variant's answer.

The harness writes the variant's answer and shows the pair. This module decides which answers are sampled, which variant
answers, and in which order the two are shown, and records the person's pick.
"""

import secrets
from typing import TYPE_CHECKING, Optional

from smarter.apps.backoffice.prompt.content_choices import VARIANT_KEY, check_answer
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
)
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    Prompt,
)
from smarter.apps.backoffice.prompt.tasks.queue import queue_save_content_choice_answer
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
    CONTROL_VARIANT,
    SIDE_BY_SIDE,
    TOTAL_WEIGHT,
    SAMLLMClientSpecConfigExperiment,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .sessions import SessionVariant

if TYPE_CHECKING:
    from smarter.apps.frontoffice.llmclient.models import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


SIDE_BY_SIDE_QUESTION = "Which answer do you prefer?"
"""The question of a side-by-side pair."""

ANSWER_TITLES = ("Answer 1", "Answer 2")
"""The titles of a side-by-side pair's two answers, in the order that the chat shows them."""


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
    "is_sampled",
    "pair_options",
    "picked_answers",
    "picked_variant",
    "save_pick",
    "side_by_side_choice",
    "side_by_side_experiment",
    "side_by_side_variant",
]
