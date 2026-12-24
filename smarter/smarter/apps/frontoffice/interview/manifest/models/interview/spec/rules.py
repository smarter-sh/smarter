"""Smarter API Manifest - Interview.spec.steps[]'s next rules, its generate, and its validator."""

from typing import Any, ClassVar, Optional

from pydantic import Field, field_validator

from smarter.apps.frontoffice.interview.manifest.enum import SAMInterviewCondition
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    END,
    MAX_GENERATE_INSTRUCTIONS_LENGTH,
    MAX_NAME_LENGTH,
)
from smarter.lib.manifest.exceptions import SAMValidationError

from .base import MODULE_IDENTIFIER, SAMInterviewSpecPart, answer_texts


class SAMInterviewSpecRule(SAMInterviewSpecPart):
    """Smarter API Interview Manifest Interview.spec.steps[].next[]."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".steps.next"

    when: Optional[list[str]] = Field(
        default=None,
        description=(
            f"{class_identifier}.when[str or list]: the answers that the rule applies to: an option's text, a rating, "
            f"or one of {SAMInterviewCondition.all()}. Without it, the rule applies to every answer."
        ),
    )
    goTo: str = Field(
        ...,
        description=f"{class_identifier}.goTo[str]: the name of the step that comes next, or {END} to finish.",
    )

    @field_validator("when", mode="before")
    @classmethod
    def validate_when(cls, v: Any) -> Any:
        """
        Accept one answer, or a list of them.

        :param v: The rule's ``when``.
        :returns: A list of strings, or None for a rule that always applies.
        :raises SAMValidationError: If the list is empty, or an answer is a boolean.
        """
        texts = answer_texts(v, "when")
        if texts == []:
            raise SAMValidationError("when: name at least one answer, or leave it out.")
        return texts


class SAMInterviewSpecGenerate(SAMInterviewSpecPart):
    """Smarter API Interview Manifest Interview.spec.steps[].generate."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".steps.generate"

    instructions: str = Field(
        ...,
        min_length=1,
        max_length=MAX_GENERATE_INSTRUCTIONS_LENGTH,
        description=(
            f"{class_identifier}.instructions[str]: how the LLM fills the step in when the person reaches it, e.g. "
            "which tool to look the options up with."
        ),
    )


class SAMInterviewSpecValidator(SAMInterviewSpecPart):
    """Smarter API Interview Manifest Interview.spec.steps[].validator."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".steps.validator"

    tool: str = Field(
        ...,
        min_length=1,
        max_length=MAX_NAME_LENGTH * 2,
        description=(
            f"{class_identifier}.tool[str]: the name of one of the LLMClient's tools, e.g. a plugin, an MCP server's "
            "tool or an extension's tool, which Smarter calls with a field's answer once it passes the format's own "
            "checks. Its result is a JSON object whose status is valid, invalid, with a reason, or suggestions, with "
            "the values to choose from. A valid result may give a value, e.g. the address that a geocoder found, "
            "which Smarter keeps in place of the answer's own."
        ),
    )


__all__ = ["SAMInterviewSpecGenerate", "SAMInterviewSpecRule", "SAMInterviewSpecValidator"]
