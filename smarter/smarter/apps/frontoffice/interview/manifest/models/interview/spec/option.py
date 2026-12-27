"""An option of an Interview's step that is written as an object, because it has a price."""

from typing import Any, ClassVar, Optional

from pydantic import Field, field_validator

from ..const import (
    MAX_PRICE,
    MAX_QUANTITY,
)
from .base import MODULE_IDENTIFIER, SAMInterviewSpecPart, answer_texts


class SAMInterviewSpecOption(SAMInterviewSpecPart):
    """One of the options of a step, written as an object because it has a price."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".steps.options"

    text: str = Field(..., description="The text of the option, which the person sees.")
    price: Optional[float] = Field(
        default=None,
        ge=0,
        le=MAX_PRICE,
        description="What one of it costs, in order.currency. Only for mode: order.",
    )
    maxQuantity: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_QUANTITY,
        description=("How many of it the person may order. Defaults to 1. " "Only for mode: order."),
    )

    @field_validator("text", mode="before")
    @classmethod
    def validate_text(cls, v: Any) -> Any:
        """
        Read the option's text as a string, as a manifest's author wrote it.

        :param v: The text.
        :returns: The text.
        :raises SAMValidationError: If it is a boolean.
        """
        texts = answer_texts([v], "options")
        return texts[0]

    @property
    def quantity_limit(self) -> int:
        """How many of it the person may order."""
        return self.maxQuantity or 1


__all__ = ["SAMInterviewSpecOption"]
