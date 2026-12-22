"""
Have the LLM fill in a step of an Interview when the person reaches it: the step's ``generate``.

A ``pair``'s two options, a ``multipleChoice``'s options, or a ``content``'s text are left to the LLM, which may call
the LLMClient's tools first, e.g. a plugin that looks them up. It ends by calling :data:`FILL_STEP`, a function tool
whose arguments are what the step shows, and :func:`generated_step` checks them as the manifest's own options are
checked. If it fails, :func:`fallback_step` returns what the step shows instead, if anything.

The harness sends the requests and runs the tools: see
:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_generation.InterviewGenerationMixin`.
"""

from typing import Final, Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.frontoffice.interview.manifest.enum import SAMInterviewStepType
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    MAX_CHOICE_OPTION_LENGTH,
    MAX_OPTION_LENGTH,
    MAX_OPTIONS,
    MAX_PROMPT_LENGTH,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.lib.typing import SmarterDictType, required

FILL_STEP: Final = "fill_interview_step"
"""The function tool with which the LLM says what a step shows."""

GENERATOR_INSTRUCTIONS = (
    "You are filling in a step of a survey or a quiz that the user is taking in this chat. Follow the step's "
    "instructions below. You may call the other tools first, e.g. to look something up. Then call "
    f"{FILL_STEP} with what the step shows. Don't write a message: the user sees only the step."
)
"""What the LLM is told about filling in a step, before the step's own instructions."""

PAIR = SAMInterviewStepType.PAIR.value
MULTIPLE_CHOICE = SAMInterviewStepType.MULTIPLE_CHOICE.value
CONTENT = SAMInterviewStepType.CONTENT.value


class FilledOptions(BaseModel):
    """The arguments of :data:`FILL_STEP` for a pair or a multiple choice."""

    model_config = ConfigDict(str_strip_whitespace=True)

    options: list[str] = Field(..., min_length=2, max_length=MAX_OPTIONS)


class FilledContent(BaseModel):
    """The arguments of :data:`FILL_STEP` for a content step."""

    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(..., min_length=1, max_length=MAX_PROMPT_LENGTH)


def fill_parameters(step: SAMInterviewSpecStep) -> SmarterDictType:
    """
    Return the JSON Schema of :data:`FILL_STEP`'s arguments for a step.

    :param step: A pair, a multiple choice, or a content step.
    :returns: The schema.
    """
    if step.type == CONTENT:
        text = {"type": "string", "description": "What the step shows, in Markdown."}
        return {"type": "object", "properties": {"text": text}, "required": ["text"], "additionalProperties": False}
    if step.type == PAIR:
        item = {
            "type": "string",
            "description": f"One of the two things that the user compares, in full, in Markdown: e.g. a text, or an "
            f"image that a tool returned, as ![description](url). At most {MAX_OPTION_LENGTH} characters.",
        }
        options = {"type": "array", "items": item, "minItems": 2, "maxItems": 2}
    else:
        item = {
            "type": "string",
            "description": f"An option, a few words, at most {MAX_CHOICE_OPTION_LENGTH} characters.",
        }
        options = {"type": "array", "items": item, "minItems": 2, "maxItems": MAX_OPTIONS}
    parameters = {
        "type": "object",
        "properties": {"options": options},
        "required": ["options"],
        "additionalProperties": False,
    }
    return parameters


def fill_tool(step: SAMInterviewSpecStep) -> SmarterDictType:
    """
    Return the function tool with which the LLM says what a step shows.

    :param step: A pair, a multiple choice, or a content step.
    :returns: The tool, as the OpenAI api expects it.
    """
    tool = {
        "type": "function",
        "function": {
            "name": FILL_STEP,
            "description": f"Fills in the {step.type} step of the survey or quiz, which the user is shown next.",
            "parameters": fill_parameters(step),
        },
    }
    return tool


def generation_instructions(step: SAMInterviewSpecStep) -> str:
    """
    Return the system message that tells the LLM which step to fill in, and how.

    :param step: The step, with ``generate``.
    :returns: The message's text.
    """
    generate = required(step.generate, "generate")
    lines = [GENERATOR_INSTRUCTIONS, "", f"The step is a {step.type}. Its question or title: {step.prompt}"]
    if step.type == PAIR:
        lines.append("Fill in exactly two options, which the user compares side by side.")
    if step.type == MULTIPLE_CHOICE:
        lines.append(f"Fill in 2 to {MAX_OPTIONS} different options, which the user picks from.")
    if step.type == CONTENT:
        lines.append("Fill in the text that the user reads. It replaces the question or title above.")
    lines.append("")
    lines.append(f"The step's instructions: {generate.instructions}")
    text = "\n".join(lines)
    return text


def generated_step(step: SAMInterviewSpecStep, arguments: object) -> SAMInterviewSpecStep:
    """
    Return the step as the LLM filled it in, checked as a manifest's own step is.

    :param step: The step, with ``generate``.
    :param arguments: The arguments of the LLM's call of :data:`FILL_STEP`.
    :returns: The step that is shown: its options, or a content's text, are the LLM's, and it has no ``generate``.
    :raises ValueError: If the arguments don't have the shape that the step needs, e.g. a list where its text belongs.
        Pydantic's ValidationError is a ValueError.
    :raises SAMValidationError: If they don't fill the step in as its manifest would, e.g. a pair with three options,
        or two options that are the same.
    """
    data = step.model_dump(mode="json", exclude_unset=True)
    data.pop("generate", None)
    if step.type == CONTENT:
        filled_content = FilledContent.model_validate(arguments)
        data["prompt"] = filled_content.text
    else:
        filled = FilledOptions.model_validate(arguments)
        data["options"] = filled.options
        # the person can't pick more options than the LLM filled in.
        max_picks = data.get("maxPicks")
        if max_picks and max_picks > len(filled.options):
            data["maxPicks"] = len(filled.options)
    shown = SAMInterviewSpecStep.model_validate(data)
    return shown


def fallback_step(step: SAMInterviewSpecStep) -> Optional[SAMInterviewSpecStep]:
    """
    Return what a step shows when the LLM fails to fill it in: its own options, or a content's own text.

    :param step: The step, with ``generate``.
    :returns: The step without ``generate``, or None for a pair or a multiple choice without options of its own, which
        is skipped.
    """
    is_content = step.type == CONTENT
    if not is_content and not step.options:
        return None
    shown = step.model_copy(update={"generate": None})
    return shown


__all__ = [
    "FILL_STEP",
    "GENERATOR_INSTRUCTIONS",
    "fallback_step",
    "fill_parameters",
    "fill_tool",
    "generated_step",
    "generation_instructions",
]
