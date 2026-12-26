"""Smarter API Manifest - Interview.spec's sections for a mode: quiz, order, poll and submit."""

from typing import ClassVar, Literal, Optional

from pydantic import Field

from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewShowAnswers,
    SAMInterviewShowResults,
)

from ..const import (
    DEFAULT_CURRENCY,
    DEFAULT_PASSING_SCORE,
    MAX_ATTEMPTS,
    MAX_NAME_LENGTH,
    MAX_TIME_LIMIT_MINUTES,
)
from .base import MODULE_IDENTIFIER, SAMInterviewSpecPart


class SAMInterviewSpecQuiz(SAMInterviewSpecPart):
    """Smarter API Interview Manifest Interview.spec.quiz."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".quiz"

    passingScore: int = Field(
        default=DEFAULT_PASSING_SCORE,
        ge=0,
        le=100,
        description=(
            f"{class_identifier}.passingScore[int]: the percentage of the points that passes the quiz. "
            f"Defaults to {DEFAULT_PASSING_SCORE}."
        ),
    )
    showAnswers: Literal[tuple(SAMInterviewShowAnswers.all())] = Field(  # type: ignore[valid-type]
        default=SAMInterviewShowAnswers.AT_END.value,
        description=(
            f"{class_identifier}.showAnswers[str]: when the quiz shows the right answers. "
            f"One of: {SAMInterviewShowAnswers.all()}. Defaults to {SAMInterviewShowAnswers.AT_END.value}."
        ),
    )
    maxAttempts: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_ATTEMPTS,
        description=(
            f"{class_identifier}.maxAttempts[int]: how often a signed-in person may take the quiz. An anonymous "
            "person's attempts are not counted: see requireSignIn. Defaults to any number."
        ),
    )
    requireSignIn: bool = Field(
        default=False,
        description=(
            f"{class_identifier}.requireSignIn[bool]: whether only a signed-in person may take the quiz, so that "
            "maxAttempts holds for everyone who takes it. An anonymous person is asked to sign in. Defaults to False."
        ),
    )
    timeLimitMinutes: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_TIME_LIMIT_MINUTES,
        description=f"{class_identifier}.timeLimitMinutes[int]: the minutes to finish the quiz in. Defaults to no limit.",
    )


class SAMInterviewSpecOrder(SAMInterviewSpecPart):
    """Smarter API Interview Manifest Interview.spec.order."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".order"

    currency: Optional[str] = Field(
        default=None,
        pattern=r"^[A-Z]{3}$",
        description=(
            f"{class_identifier}.currency[str]: the ISO 4217 code of the prices' currency, e.g. EUR. "
            f"Defaults to {DEFAULT_CURRENCY}. An order with a catalog takes the Catalog's currency, and sets none."
        ),
    )
    catalog: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAX_NAME_LENGTH,
        description=(
            f"{class_identifier}.catalog[str]: the name of the Catalog that the order's cart step sells from: the "
            "person's own, or one that is shared with their account. Smarter checks each line of the cart against "
            "it, and computes every price from it."
        ),
    )


class SAMInterviewSpecPoll(SAMInterviewSpecPart):
    """Smarter API Interview Manifest Interview.spec.poll."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".poll"

    showResults: Literal[tuple(SAMInterviewShowResults.all())] = Field(  # type: ignore[valid-type]
        default=SAMInterviewShowResults.AFTER_VOTE.value,
        description=(
            f"{class_identifier}.showResults[str]: when the person sees the totals. "
            f"One of: {SAMInterviewShowResults.all()}. Defaults to {SAMInterviewShowResults.AFTER_VOTE.value}."
        ),
    )
    anonymous: bool = Field(
        default=False,
        description=(
            f"{class_identifier}.anonymous[bool]: whether the record of each vote leaves out who voted. "
            "Defaults to false."
        ),
    )


class SAMInterviewSpecSubmit(SAMInterviewSpecPart):
    """Smarter API Interview Manifest Interview.spec.submit."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".submit"

    tool: str = Field(
        ...,
        min_length=1,
        max_length=MAX_NAME_LENGTH * 2,
        description=(
            f"{class_identifier}.tool[str]: the name of one of the LLMClient's tools, e.g. a plugin, an MCP server's "
            "tool or an extension's tool, which Smarter calls with the run's record as JSON once the person finishes. "
            "If its result is a JSON object whose status is rejected, the submission failed, and its reason is shown."
        ),
    )


class SAMInterviewSpecQuote(SAMInterviewSpecPart):
    """Smarter API Interview Manifest Interview.spec.quote."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".quote"

    tool: str = Field(
        ...,
        min_length=1,
        max_length=MAX_NAME_LENGTH * 2,
        description=(
            f"{class_identifier}.tool[str]: the name of one of the LLMClient's tools, e.g. a plugin, an MCP server's "
            "tool or an extension's tool, which Smarter calls with the order's record before the person confirms it. "
            "Its result is a JSON object whose status is quoted, with the charges to add to the order, e.g. delivery "
            "and taxes, each a label and an amount, or rejected, with a reason. Smarter adds the charges to the "
            "order's total itself."
        ),
    )


__all__ = [
    "SAMInterviewSpecOrder",
    "SAMInterviewSpecPoll",
    "SAMInterviewSpecQuiz",
    "SAMInterviewSpecQuote",
    "SAMInterviewSpecSubmit",
]
