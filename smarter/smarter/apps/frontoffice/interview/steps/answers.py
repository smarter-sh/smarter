"""
The person's answers to a step: reading them from words, checking them, and saying them back.

A chat that displays questions answers with the options' numbers. Any other chat sends the person's words, which
:func:`answer_from_text` reads: option numbers or titles (:func:`picks_from_words`), an order's item numbers
(:func:`items_from_words`), or a field's text. Either way, :func:`check_step_answer` checks that the answer fits the
step's question before Smarter saves it.

The LLM sees neither the options nor the buttons, so :func:`answer_for_llm` tells it the answer in words, with a
pair's two options and the person's preference (:func:`pair_lines`). :func:`answer_summary` says the answer in a few
words, for the notes that the workbench shows and for a quiz's review.
"""

from typing import Optional

from smarter.apps.backoffice.prompt.content_choices import check_answer
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
)
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.apps.frontoffice.interview.engine import picked_options
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewCondition,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.modes import (
    check_answer_from_words,
    check_result,
)
from smarter.apps.frontoffice.interview.steps.const import WRITTEN_TYPES
from smarter.common.exceptions import SmarterValueError


def answer_from_text(
    step: SAMInterviewSpecStep, message_id: str, text: str
) -> Optional[PromptChatApiContentChoiceAnswer]:
    """
    Read the answer to a step from the person's words, for a chat that doesn't send the options' numbers.

    A text step's answer is the whole message, and a content step is answered by any message. A choice is an option's
    text, whatever its case, or else its number, and a pair is also answered with ``both`` or ``neither``. A rating is
    a number.

    :param step: The step that waits.
    :param message_id: The id of the message that shows it.
    :param text: The person's message.
    :returns: The answer, or None if the message doesn't answer the step.
    """
    words = text.strip()
    if step.type == SAMInterviewStepType.CART.value:
        # the LLM reads what the person wants, and fills the cart with its tools: see smarter.apps.frontoffice.interview.llm.cart.
        return None
    if step.type in WRITTEN_TYPES:
        if not words:
            return None
        return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=[], other=text)
    if step.type == SAMInterviewStepType.CHECK.value:
        checked = check_answer_from_words(words)
        if checked is None:
            return None
        result, note = checked
        return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=result, other=note)
    if step.type == SAMInterviewStepType.CONTENT.value:
        return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=[])
    picks: Optional[list[int]] = None
    if step.has_prices:
        picks = items_from_words(step, words)
    else:
        picks = picks_from_words(step, words.casefold())
    if picks is None:
        return None
    return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=picks)


def items_from_words(step: SAMInterviewSpecStep, words: str) -> Optional[list[int]]:
    """
    Return the items of an order that a person's words name: their numbers, separated by commas or spaces.

    :param step: A multiple choice whose options have prices.
    :param words: The person's message, e.g. "1, 1, 2", or "none" for no item.
    :returns: The picks, or None if the words aren't numbers of its items.
    """
    if words.casefold() == "none":
        return []
    numbers = words.replace(",", " ").split()
    picks = []
    count = len(step.option_texts)
    for number in numbers:
        if not number.isdigit() or not 1 <= int(number) <= count:
            return None
        picks.append(int(number))
    if not picks:
        return None
    return picks


def picks_from_words(step: SAMInterviewSpecStep, words: str) -> Optional[list[int]]:
    """
    Return the picks that a person's words name.

    :param step: A pair, multiple choice or rating step.
    :param words: The person's message, case-folded, without the whitespace around it.
    :returns: The picks, or None if the words name none.
    """
    if step.type == SAMInterviewStepType.RATING.value:
        if words.isdigit() and 1 <= int(words) <= step.highest_rating:
            return [int(words)]
        return None
    options = step.option_texts
    if step.type == SAMInterviewStepType.PAIR.value:
        if words == SAMInterviewCondition.BOTH.value:
            return [1, 2]
        if words == SAMInterviewCondition.NEITHER.value:
            return []
    # an option's own text comes first, so that an option such as "3" is never read as option number 3.
    for number, option in enumerate(options, start=1):
        if option.casefold() == words:
            return [number]
    if words.isdigit() and 1 <= int(words) <= len(options):
        return [int(words)]
    return None


def check_step_answer(row: ContentChoice, answer: PromptChatApiContentChoiceAnswer) -> None:
    """
    Check that an answer fits the step that it answers.

    :param row: The step's question.
    :param answer: The answer.
    :raises SmarterValueError: If it doesn't fit, e.g. a rating out of the scale, or an empty text.
    """
    if row.kind == ContentChoice.Kinds.TEXT:
        if answer.picks or not answer.other.strip():
            raise SmarterValueError("The answer to this question is the person's own words, in other.")
        return
    if row.kind == ContentChoice.Kinds.CONTENT:
        if answer.picks or answer.other:
            raise SmarterValueError("This step asks nothing, so its answer has no picks.")
        return
    check_answer(row, answer)


def answer_for_llm(step: SAMInterviewSpecStep, picks: list[int], other: str) -> str:
    """
    Return the person's answer to a step in words, for the LLM, which sees neither the options nor the buttons.

    The person's message says only what the chat sent, e.g. "Option 1" for a pair. This says what that was, so that
    the LLM can use the answer later: in a step that it fills in, and in the chat after the Interview.

    :param step: The step, as it was shown.
    :param picks: The answer's picks.
    :param other: The answer of the person's own, if any.
    :returns: The text, or empty for a step whose answer is the person's message itself: a content or a text step.
    """
    lines = [f'The user answered step {step.name} of the Interview, "{step.prompt}".']
    if step.type == SAMInterviewStepType.PAIR.value:
        lines.extend(pair_lines(step, picks))
    elif step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        picked = picked_options(step, picks)
        if picked:
            lines.append(f"The user picked: {'; '.join(picked)}.")
        if other:
            lines.append("The user also wrote an answer of their own, which is their message.")
    elif step.type == SAMInterviewStepType.RATING.value:
        lines.append(f"The user's rating: {picks[0]} out of {step.highest_rating}.")
    elif step.type == SAMInterviewStepType.CHECK.value:
        lines.append(f"The result of the check: {check_result(picks)}.")
        if other:
            lines.append("The user's note on it is their message.")
    elif step.type == SAMInterviewStepType.CART.value:
        lines.append("The user checked out the cart. It can no longer be changed with the cart tools.")
    else:
        return ""
    text = "\n".join(lines)
    return text


def pair_lines(step: SAMInterviewSpecStep, picks: list[int]) -> list[str]:
    """
    Return a pair's options and the person's preference, for the LLM.

    :param step: The pair.
    :param picks: The answer's picks.
    :returns: The lines.
    """
    options = step.option_texts
    lines = []
    for number, option in enumerate(options, start=1):
        lines.append(f"Option {number}: {option}")
    if not picks:
        lines.append("The user likes neither option.")
    elif len(picks) == len(options):
        lines.append("The user likes both options.")
    else:
        lines.append(f"The user prefers option {picks[0]}.")
    return lines


def answer_summary(step: SAMInterviewSpecStep, picks: list[int], other: str) -> str:
    """
    Return the person's answer to a step, in words.

    :param step: The step.
    :param picks: The answer's picks.
    :param other: The answer of the person's own, if any.
    :returns: The answer.
    """
    if step.type == SAMInterviewStepType.RATING.value:
        return str(picks[0]) if picks else ""
    if step.type in WRITTEN_TYPES or step.type == SAMInterviewStepType.CONTENT.value:
        return other
    if step.type == SAMInterviewStepType.CHECK.value:
        result = check_result(picks)
        if other:
            return f"{result}: {other}"
        return result
    if step.type == SAMInterviewStepType.CART.value:
        return "checked out"
    texts = []
    if step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        texts = picked_options(step, picks)
    else:
        for number in picks:
            texts.append(f"option {number}")
    if other:
        texts.append(other)
    if not texts:
        return SAMInterviewCondition.NEITHER.value
    return ", ".join(texts)


__all__ = [
    "answer_from_text",
    "items_from_words",
    "picks_from_words",
    "check_step_answer",
    "answer_for_llm",
    "pair_lines",
    "answer_summary",
]
