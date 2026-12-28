"""
The rules that a person's answer to a question must follow, and what the LLM reads about the answer.

:func:`check_answer` is called before an answer is saved, by the harness, the Interviews and the side-by-side pairs of
A/B tests. :func:`answer_text` becomes the result of the tool call that asked the question.
"""

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
)
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.common.exceptions import SmarterValueError


def check_no_opinion(choice: ContentChoice, answer: PromptChatApiContentChoiceAnswer) -> None:
    """
    Check that an answer of no opinion fits its question: a pair that offers it, with no picks.

    :param choice: The question.
    :param answer: The person's answer, which may be anything else.
    :raises SmarterValueError: If it is an answer of no opinion that doesn't fit.
    """
    if not answer.no_opinion:
        return
    if not choice.offers_no_opinion:
        raise SmarterValueError("The question takes no answer of no opinion.")
    if answer.picks:
        raise SmarterValueError("An answer of no opinion picks no option.")


def check_answer(choice: ContentChoice, answer: PromptChatApiContentChoiceAnswer) -> None:
    """
    Check that an answer fits its question.

    :param choice: The question.
    :param answer: The person's answer.
    :raises SmarterValueError: If it picks an option that doesn't exist, one more often than its ``max_quantity``
        allows (once, without one), too few or too many, has an answer of the person's own that the question
        doesn't allow, or is an answer of no opinion to a question that doesn't offer it, or with picks.
    """
    for number in answer.picks:
        if number < 1 or number > len(choice.options):
            raise SmarterValueError(f"The question has no option {number}.")
        # an order's item may be picked as often as its quantity allows, and any other option once.
        allowed = choice.options[number - 1].get("max_quantity") or 1
        if answer.picks.count(number) > allowed:
            if allowed == 1:
                raise SmarterValueError("The answer picks the same option twice.")
            raise SmarterValueError(f"The answer picks option {number} more than {allowed} times.")
    if answer.other and not choice.allow_other:
        raise SmarterValueError("The question takes only its own options.")
    check_no_opinion(choice, answer)
    count = len(answer.picks)
    if answer.other:
        count += 1
    if count < choice.min_picks or count > choice.max_picks:
        raise SmarterValueError(
            f"The question takes from {choice.min_picks} to {choice.max_picks} picks, and the answer has {count}."
        )


def answer_text(choice: ContentChoice, answer: PromptChatApiContentChoiceAnswer) -> str:
    """
    Return the tool message that tells the LLM what the person picked.

    The answer that a person wrote themselves is left out, because the input Guardrails screen it in their next
    message.

    :param choice: The question.
    :param answer: The person's answer, which :func:`check_answer` accepted.
    :returns: The text.
    """
    picked = []
    for number in answer.picks:
        title = choice.options[number - 1]["title"]
        picked.append(f'option {number} ("{title}")')
    names = " and ".join(picked)
    if choice.kind == ContentChoice.Kinds.PAIR:
        if answer.no_opinion:
            return "The user has no opinion either way about the two options."
        if not picked:
            return "The user likes neither of the two options."
        if len(picked) == len(choice.options):
            return f"The user likes both {names}."
        return f"The user prefers {names}."
    if not answer.other:
        return f"The user picked {names}."
    if not picked:
        return "The user picked none of the options, and wrote an answer of their own: the next message."
    return f"The user picked {names}, and also wrote an answer of their own, which is in the next message."


__all__ = [
    "answer_text",
    "check_answer",
    "check_no_opinion",
]
