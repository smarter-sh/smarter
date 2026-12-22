"""
The LLM's questions that have options to pick from: a pair of things to compare, or a multiple choice question.

The LLM decides during a conversation to ask one, by calling a tool that Smarter itself provides,
:data:`OFFER_PAIR` or :data:`ASK_MULTIPLE_CHOICE`, which no code answers: the person does. So the prompt pauses, as it
does for a tool call that needs the person's confirmation, and its response carries the question
(:class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiContentChoice`). The session's next prompt answers it
(:class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiContentChoiceAnswer`), or skips it with another message.

Only a client that can display the questions is asked any. It says so with
:data:`~smarter.apps.backoffice.prompt.contract.const.CONTENT_CHOICES_CAPABILITY` in its ``X-Smarter-Capabilities`` header, which
the prompt api passes on with :func:`content_choices_context`. For any other client, e.g. a Slack bot or the cli, the
LLM isn't offered the tools, and asks in plain text.

This module holds the tools and the rules of their questions and answers. The harness pauses and continues the prompt:
see :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.content_choices`.
"""

import contextlib
from collections.abc import Generator
from contextvars import ContextVar
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from smarter.apps.backoffice.prompt.contract.models import (
    MAX_CONTENT_CHOICE_OPTIONS,
    PromptChatApiContentChoice,
    PromptChatApiContentChoiceAnswer,
    PromptChatApiContentChoiceOption,
)
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import SmarterDictType

OFFER_PAIR: Final = "offer_pair"
"""The tool with which the LLM shows two things, and asks which one the person prefers."""

ASK_MULTIPLE_CHOICE: Final = "ask_multiple_choice"
"""The tool with which the LLM asks a question that has options to pick from."""

VARIANT_KEY: Final = "variant"
"""
The key of the variant of an A/B test that wrote one of a side-by-side pair's answers, in its ContentChoice's options.

The chat never sees it: see :func:`public_option`.
"""

CONTENT_CHOICE_FUNCTIONS: Final = frozenset({OFFER_PAIR, ASK_MULTIPLE_CHOICE})
"""The names of the tools that ask the person a question."""

SKIPPED_TEXT = (
    "The user didn't pick any of the options. They wrote the next message instead. Don't ask the question again unless "
    "the user wants to answer it."
)
"""What the LLM reads when the person sent a new message instead of an answer."""

ONE_QUESTION_TEXT = "This question was not shown, because the user is asked one question at a time. Ask it again later."
"""What the LLM reads for each question after the first that it asked at once."""

NOT_OFFERED_TEXT = "The user's chat can't show this question. Ask it in plain text."
"""What the LLM reads when it calls a tool that the prompt didn't offer it, e.g. one that it remembers."""

MAX_QUESTION_LENGTH = 2_000
"""The most characters of a question.

The options' limits are those of PromptChatApiContentChoiceOption.
"""

_content_choices_shown: ContextVar[bool] = ContextVar("smarter_prompt_content_choices_shown", default=False)
"""Whether the client of the prompt that this thread is answering can display the questions."""


@contextlib.contextmanager
def content_choices_context(shown: bool) -> Generator[None]:
    """
    Say, for the length of the block, whether the prompt's client can display the LLM's questions.

    :param shown: Whether it can.
    """
    token = _content_choices_shown.set(shown)
    try:
        yield
    finally:
        _content_choices_shown.reset(token)


def content_choices_shown() -> bool:
    """
    Whether the prompt's client can display the LLM's questions.

    :returns: False outside of :func:`content_choices_context`.
    """
    shown = _content_choices_shown.get()
    return shown


class PairArguments(BaseModel):
    """The arguments of :data:`OFFER_PAIR`, as the LLM writes them."""

    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_LENGTH)
    options: list[PromptChatApiContentChoiceOption] = Field(..., min_length=2, max_length=2)


class MultipleChoiceArguments(BaseModel):
    """The arguments of :data:`ASK_MULTIPLE_CHOICE`, as the LLM writes them."""

    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_LENGTH)
    options: list[str] = Field(..., min_length=2, max_length=MAX_CONTENT_CHOICE_OPTIONS)
    min_picks: int = Field(default=1, ge=1)
    max_picks: int = Field(default=1, ge=1)
    allow_other: bool = False


def pair_tool() -> SmarterDictType:
    """
    Return the function tool with which the LLM offers a pair.

    :returns: The tool, as the OpenAI api expects it.
    """
    option = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "A short name of the option, unlike the other one's."},
            "content": {
                "type": "string",
                "description": "What the user compares, in full, in Markdown: e.g. a text, or an image that a tool "
                "returned, as ![description](url).",
            },
        },
        "required": ["title", "content"],
        "additionalProperties": False,
    }
    tool = {
        "type": "function",
        "function": {
            "name": OFFER_PAIR,
            "description": (
                "Shows the user two things side by side, and asks which one they prefer. The user picks one, both or "
                "neither. Use it whenever you would show two alternatives to choose between, e.g. two drafts, designs "
                "or pictures. Don't also write them in your message. The user's answer arrives as their next message."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The question, e.g. Which one do you prefer?"},
                    "options": {"type": "array", "items": option, "minItems": 2, "maxItems": 2},
                },
                "required": ["question", "options"],
                "additionalProperties": False,
            },
        },
    }
    return tool


def multiple_choice_tool() -> SmarterDictType:
    """
    Return the function tool with which the LLM asks a multiple choice question.

    :returns: The tool, as the OpenAI api expects it.
    """
    tool = {
        "type": "function",
        "function": {
            "name": ASK_MULTIPLE_CHOICE,
            "description": (
                "Asks the user a question that has a few possible answers, and shows them as options to pick from. Use "
                "it whenever you would list options in your message for the user to choose from. Don't also write them "
                "in your message, and ask one question at a time. The user's answer arrives as their next message."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The question."},
                    "options": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 2,
                        "maxItems": MAX_CONTENT_CHOICE_OPTIONS,
                        "description": "The options, each a few words, all different. Leave out 'other': see "
                        "allow_other.",
                    },
                    "min_picks": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "The fewest options that the user must pick. 1 by default.",
                    },
                    "max_picks": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "The most options that the user may pick. 1 by default, for a question with "
                        "one answer.",
                    },
                    "allow_other": {
                        "type": "boolean",
                        "description": "Whether the user may write an answer of their own instead. False by default.",
                    },
                },
                "required": ["question", "options"],
                "additionalProperties": False,
            },
        },
    }
    return tool


def titles_are_different(choice: PromptChatApiContentChoice) -> bool:
    """
    Whether each option has a title of its own, by which the person and the LLM can tell them apart.

    :param choice: The question.
    :returns: False if two options share one, whatever its case.
    """
    titles = {option.title.casefold() for option in choice.options}
    return len(titles) == len(choice.options)


def content_choice_of(function_name: str, arguments: object, message_id: str) -> PromptChatApiContentChoice:
    """
    Return the question that a tool call asks.

    :param function_name: :data:`OFFER_PAIR` or :data:`ASK_MULTIPLE_CHOICE`.
    :param arguments: The arguments that the LLM wrote, parsed from their JSON.
    :param message_id: The id of the LLM's message that made the call.
    :returns: The question, which waits for its answer.
    :raises SmarterValueError: If the arguments aren't a question, with a text that tells the LLM what to correct.
    """
    try:
        if function_name == OFFER_PAIR:
            pair = PairArguments.model_validate(arguments)
            choice = PromptChatApiContentChoice(
                smarter_message_id=message_id,
                kind="pair",
                question=pair.question,
                options=pair.options,
                min_picks=0,
                max_picks=len(pair.options),
                allow_other=False,
                allow_no_opinion=True,
                status="waiting",
            )
        else:
            parsed = MultipleChoiceArguments.model_validate(arguments)
            most = len(parsed.options)
            if parsed.allow_other:
                # an answer of the person's own is a pick too.
                most += 1
            # more picks than there are options means all of them.
            max_picks = min(parsed.max_picks, most)
            min_picks = min(parsed.min_picks, max_picks)
            choice = PromptChatApiContentChoice(
                smarter_message_id=message_id,
                kind="multiple_choice",
                question=parsed.question,
                options=[PromptChatApiContentChoiceOption(title=title) for title in parsed.options],
                min_picks=min_picks,
                max_picks=max_picks,
                allow_other=parsed.allow_other,
                status="waiting",
            )
    except ValidationError as e:
        problems = []
        for error in e.errors():
            location = ".".join(str(part) for part in error["loc"]) or "arguments"
            problems.append(f"{location}: {error['msg']}")
        raise SmarterValueError(f"The question is invalid, so it was not shown. {'; '.join(problems)}") from e
    if not titles_are_different(choice):
        raise SmarterValueError("The question was not shown, because two of its options are the same.")
    return choice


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
    "ASK_MULTIPLE_CHOICE",
    "CONTENT_CHOICE_FUNCTIONS",
    "NOT_OFFERED_TEXT",
    "OFFER_PAIR",
    "ONE_QUESTION_TEXT",
    "SKIPPED_TEXT",
    "VARIANT_KEY",
    "answer_text",
    "check_answer",
    "check_no_opinion",
    "content_choice_from_model",
    "content_choice_of",
    "content_choices_context",
    "content_choices_shown",
    "multiple_choice_tool",
    "pair_tool",
    "public_option",
]
