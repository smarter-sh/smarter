"""
Each step as a question that the chat displays: a :class:`~smarter.apps.backoffice.prompt.models.ContentChoice`.

A step is saved as a question of the run, as the LLM's own questions are, so that the chat shows both alike.
:func:`content_choice_for` builds it: its kind, its text, its options, and how many of them an answer picks, which
:func:`shape_of` works out for each type of step (:class:`QuestionShape`). An order's items carry their prices
(:func:`multiple_choice_shape`).

The LLM may fill a step's options in when the person reaches it, so the options that the person saw may differ from the
manifest's. :func:`step_as_shown` rebuilds the step from its saved question, so that the answer is read against what
the person saw.
"""

from dataclasses import dataclass, field
from typing import Optional

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoice,
    PromptChatApiContentChoiceOption,
)
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.steps.const import (
    CHECK_OUT_TITLE,
    CHECK_TITLES,
    KINDS,
    WRITTEN_TYPES,
)


def content_choice_for(
    step: SAMInterviewSpecStep, message_id: str, currency: Optional[str] = None
) -> PromptChatApiContentChoice:
    """
    Return the question that shows a step.

    A pair's options are named Option 1 and Option 2, and show their text in full. A multiple choice's options are
    their text, and a rating's are its numbers. An order's items carry their price and how many of each the person
    may pick, and none is required. A content step, and an outcome, are answered with no picks, once the person has
    read them. A field, an attest step and a check's note are answered in the person's own words: a check's options
    are pass, fail and doesn't apply, of which the person picks one, and its note counts as a second pick.

    :param step: The step.
    :param message_id: The id of the message that shows it.
    :param currency: The currency of an order's prices.
    :returns: The question, which waits for its answer.
    """
    shape = shape_of(step, currency)
    choice = PromptChatApiContentChoice(
        smarter_message_id=message_id,
        kind=KINDS[step.type],
        question=step.prompt,
        options=shape.options,
        min_picks=shape.min_picks,
        max_picks=shape.max_picks,
        allow_other=shape.allow_other,
        scale=shape.scale,
        status="waiting",
    )
    return choice


@dataclass
class QuestionShape:
    """
    What a step's question offers, and how many of its options an answer picks.

    :ivar options: The options.
    :ivar min_picks: The fewest picks, counting an answer of the person's own.
    :ivar max_picks: The most picks, counting an answer of the person's own.
    :ivar allow_other: Whether the person may answer in their own words.
    :ivar scale: A rating's highest number, or None.
    """

    options: list[PromptChatApiContentChoiceOption] = field(default_factory=list)
    min_picks: int = 1
    max_picks: int = 1
    allow_other: bool = False
    scale: Optional[int] = None


def shape_of(step: SAMInterviewSpecStep, currency: Optional[str]) -> QuestionShape:
    """
    Return what a step's question offers.

    :param step: The step.
    :param currency: The currency of an order's prices.
    :returns: The shape: see :func:`content_choice_for`.
    """
    if step.type == SAMInterviewStepType.PAIR.value:
        shape = QuestionShape(min_picks=0, max_picks=2)
        for number, text in enumerate(step.option_texts, start=1):
            shape.options.append(PromptChatApiContentChoiceOption(title=f"Option {number}", content=text))
        return shape
    if step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        return multiple_choice_shape(step, currency)
    if step.type == SAMInterviewStepType.CHECK.value:
        # a failure's note is the person's own answer.
        shape = QuestionShape(max_picks=2, allow_other=True)
        for title in CHECK_TITLES:
            shape.options.append(PromptChatApiContentChoiceOption(title=title))
        return shape
    if step.type == SAMInterviewStepType.RATING.value:
        # a rating's options are its numbers, so that its answer is checked and saved as a choice's.
        shape = QuestionShape(scale=step.highest_rating)
        for rating in range(1, step.highest_rating + 1):
            shape.options.append(PromptChatApiContentChoiceOption(title=str(rating)))
        return shape
    if step.type in WRITTEN_TYPES:
        return QuestionShape(allow_other=True)
    if step.type == SAMInterviewStepType.CART.value:
        # the person fills the cart by chatting with the LLM, and the one button checks it out.
        shape = QuestionShape()
        shape.options.append(PromptChatApiContentChoiceOption(title=CHECK_OUT_TITLE))
        return shape
    return QuestionShape(min_picks=0, max_picks=0)


def multiple_choice_shape(step: SAMInterviewSpecStep, currency: Optional[str]) -> QuestionShape:
    """
    Return what a multiple choice offers: an order's items carry their prices, and none of them is required.

    :param step: A multiple choice.
    :param currency: The currency of an order's prices.
    :returns: The shape.
    """
    if not step.has_prices:
        shape = QuestionShape(max_picks=step.most_picks, allow_other=step.allowOther)
        for text in step.option_texts:
            shape.options.append(PromptChatApiContentChoiceOption(title=text))
        return shape
    shape = QuestionShape(min_picks=0, max_picks=step.most_picks)
    for item in step.priced_options:
        option = PromptChatApiContentChoiceOption(
            title=item.text, price=item.price, currency=currency, max_quantity=item.maxQuantity
        )
        shape.options.append(option)
    return shape


def step_as_shown(step: SAMInterviewSpecStep, row: ContentChoice) -> SAMInterviewSpecStep:
    """
    Return a step as its question showed it, so that its answer is read against what the person saw.

    A step that the LLM filled in (``generate``) showed the LLM's options, or a content's text, which its question
    holds. Any other step showed what its manifest says.

    :param step: The step, as the manifest has it.
    :param row: The question that showed it.
    :returns: The step, with the options and the text that it showed, and without ``generate``.
    """
    if not step.generate:
        return step
    options = None
    if step.type == SAMInterviewStepType.PAIR.value:
        options = []
        for option in row.options:
            options.append(option["content"])
    if step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        options = []
        for option in row.options:
            options.append(option["title"])
    shown = step.model_copy(update={"prompt": row.question, "options": options, "generate": None})
    return shown


__all__ = ["content_choice_for", "QuestionShape", "shape_of", "multiple_choice_shape", "step_as_shown"]
