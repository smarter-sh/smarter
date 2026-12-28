"""
A saved question in the form that the chat api returns.

:func:`content_choice_from_model` converts a row into the contract's model. The chat's configuration returns a session's
questions with it, and the feedback api the answered pair.
"""

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoice,
    PromptChatApiContentChoiceAnswer,
    PromptChatApiContentChoiceOption,
)
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.lib.typing import SmarterDictType

from .const import (
    VARIANT_KEY,
)


def public_option(option: SmarterDictType) -> SmarterDictType:
    """
    Return one of a question's options without the variant that wrote it, which the chat never sees.

    :param option: The option, as its ContentChoice has it.
    :returns: The option, without its variant.
    """
    public = {}
    for key, value in option.items():
        if key != VARIANT_KEY:
            public[key] = value
    return public


def content_choice_from_model(row: ContentChoice, waiting: bool) -> PromptChatApiContentChoice:
    """
    Return the contract's model of a saved question, with its answer, if it has one.

    :param row: The question, whose ``answer`` should be fetched with it.
    :param waiting: Whether the chat session still waits for its answer.
    :returns: The question.
    """
    answer_row = getattr(row, "answer", None)
    answer = None
    status = "skipped"
    if answer_row is not None:
        status = "answered"
        answer = PromptChatApiContentChoiceAnswer(
            smarter_message_id=row.message_id,
            picks=answer_row.picks,
            other=answer_row.other,
            no_opinion=answer_row.no_opinion,
        )
    elif waiting:
        status = "waiting"
    scale = None
    if row.kind == ContentChoice.Kinds.RATING:
        # a rating's options are its numbers: see smarter.apps.frontoffice.interview.steps.questions.content_choice_for().
        scale = len(row.options)
    choice = PromptChatApiContentChoice(
        smarter_message_id=row.message_id,
        kind=row.kind,  # type: ignore[arg-type]
        question=row.question,
        options=[PromptChatApiContentChoiceOption.model_validate(public_option(option)) for option in row.options],
        min_picks=row.min_picks,
        max_picks=row.max_picks,
        allow_other=row.allow_other,
        allow_no_opinion=row.offers_no_opinion,
        scale=scale,
        status=status,  # type: ignore[arg-type]
        answer=answer,
        side_by_side=bool(row.experiment),
    )
    return choice


__all__ = [
    "content_choice_from_model",
    "public_option",
]
