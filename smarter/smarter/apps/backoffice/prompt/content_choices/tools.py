"""
The tools with which the LLM asks a question, and the question that a call of one asks.

:func:`pair_tool` and :func:`multiple_choice_tool` return the definitions that the LLM is offered.
:func:`content_choice_of` checks the arguments that it calls them with. Invalid arguments raise an error whose text
tells the LLM what to correct, because the LLM reads it as the tool's result.
"""

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from smarter.apps.backoffice.prompt.contract.models import (
    MAX_CONTENT_CHOICE_OPTIONS,
    PromptChatApiContentChoice,
    PromptChatApiContentChoiceOption,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import SmarterDictType

from .const import (
    ASK_MULTIPLE_CHOICE,
    MAX_QUESTION_LENGTH,
    OFFER_PAIR,
)


class PairArguments(BaseModel):
    """The arguments of a call of :data:`OFFER_PAIR`, which the LLM writes: a question, and exactly two options."""

    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_LENGTH)
    """The question."""

    options: list[PromptChatApiContentChoiceOption] = Field(..., min_length=2, max_length=2)
    """The two options, each with a title and its content."""


class MultipleChoiceArguments(BaseModel):
    """The arguments of a call of :data:`ASK_MULTIPLE_CHOICE`, which the LLM writes: a question, and its options."""

    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_LENGTH)
    """The question."""

    options: list[str] = Field(..., min_length=2, max_length=MAX_CONTENT_CHOICE_OPTIONS)
    """The options' titles."""

    min_picks: int = Field(default=1, ge=1)
    """The fewest options that the person must pick."""

    max_picks: int = Field(default=1, ge=1)
    """The most options that the person may pick."""

    allow_other: bool = False
    """Whether the person may write an answer of their own."""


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
    Return whether each option has a title of its own, by which the person and the LLM can tell them apart.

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


__all__ = [
    "MultipleChoiceArguments",
    "PairArguments",
    "content_choice_of",
    "multiple_choice_tool",
    "pair_tool",
    "titles_are_different",
]
