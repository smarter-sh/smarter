"""The sections of an Interview manifest's ``spec`` that belong to one mode: quiz, order, poll and submit."""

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
    """The passing score, attempts and time limit of a quiz."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".quiz"

    passingScore: int = Field(
        default=DEFAULT_PASSING_SCORE,
        ge=0,
        le=100,
        description=("The percentage of the points that passes the quiz. " f"Defaults to {DEFAULT_PASSING_SCORE}."),
    )
    showAnswers: Literal[tuple(SAMInterviewShowAnswers.all())] = Field(  # type: ignore[valid-type]
        default=SAMInterviewShowAnswers.AT_END.value,
        description=(
            "When the quiz shows the right answers. "
            f"One of: {SAMInterviewShowAnswers.all()}. Defaults to {SAMInterviewShowAnswers.AT_END.value}."
        ),
    )
    maxAttempts: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_ATTEMPTS,
        description=(
            "How often a signed-in person may take the quiz. An anonymous "
            "person's attempts are not counted: see requireSignIn. Defaults to any number."
        ),
    )
    requireSignIn: bool = Field(
        default=False,
        description=(
            "Whether only a signed-in person may take the quiz, so that "
            "maxAttempts holds for everyone who takes it. An anonymous person is asked to sign in. Defaults to False."
        ),
    )
    timeLimitMinutes: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_TIME_LIMIT_MINUTES,
        description="The number of minutes in which the person must finish the quiz. Defaults to no limit.",
    )


class SAMInterviewSpecOrder(SAMInterviewSpecPart):
    """The currency of an order, and the Catalog from which it is made."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".order"

    currency: Optional[str] = Field(
        default=None,
        pattern=r"^[A-Z]{3}$",
        description=(
            "The ISO 4217 code of the prices' currency, e.g. EUR. "
            f"Defaults to {DEFAULT_CURRENCY}. An order with a catalog takes the Catalog's currency, and sets none."
        ),
    )
    catalog: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAX_NAME_LENGTH,
        description=(
            "The name of the Catalog that the order's cart step sells from: the "
            "person's own, or one that is shared with their account. Smarter checks each line of the cart against "
            "it, and computes every price from it."
        ),
    )


class SAMInterviewSpecPoll(SAMInterviewSpecPart):
    """Who sees the totals of a poll, and whether votes are anonymous."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".poll"

    showResults: Literal[tuple(SAMInterviewShowResults.all())] = Field(  # type: ignore[valid-type]
        default=SAMInterviewShowResults.AFTER_VOTE.value,
        description=(
            "When the person sees the totals. "
            f"One of: {SAMInterviewShowResults.all()}. Defaults to {SAMInterviewShowResults.AFTER_VOTE.value}."
        ),
    )
    anonymous: bool = Field(
        default=False,
        description=("Whether the record of each vote leaves out who voted. " "Defaults to false."),
    )


class SAMInterviewSpecSubmit(SAMInterviewSpecPart):
    """The tool that receives the answers once the person finishes."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".submit"

    tool: str = Field(
        ...,
        min_length=1,
        max_length=MAX_NAME_LENGTH * 2,
        description=(
            "The name of one of the LLMClient's tools, e.g. a plugin, an MCP server's "
            "tool or an extension's tool, which Smarter calls with the run's record as JSON once the person finishes. "
            "If its result is a JSON object whose status is rejected, the submission failed, and its reason is shown."
        ),
    )


class SAMInterviewSpecQuote(SAMInterviewSpecPart):
    """The tool that prices an order before the person confirms it."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".quote"

    tool: str = Field(
        ...,
        min_length=1,
        max_length=MAX_NAME_LENGTH * 2,
        description=(
            "The name of one of the LLMClient's tools, e.g. a plugin, an MCP server's "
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
