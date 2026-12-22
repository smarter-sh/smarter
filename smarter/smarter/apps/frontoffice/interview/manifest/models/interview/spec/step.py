"""Smarter API Manifest - Interview.spec.steps[]: one step of an Interview."""

import re
from typing import Any, ClassVar, Literal, Optional, Union
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewFieldFormat,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    CONFIRM_STEP,
    DEFAULT_POINTS,
    DEFAULT_SCALE,
    DEFAULT_TIMEZONE,
    END,
    MAX_CHOICE_OPTION_LENGTH,
    MAX_GENERATE_INSTRUCTIONS_LENGTH,
    MAX_NAME_LENGTH,
    MAX_OPTION_LENGTH,
    MAX_OPTIONS,
    MAX_PATTERN_LENGTH,
    MAX_POINTS,
    MAX_PROMPT_LENGTH,
    MAX_ROUTE_LENGTH,
    MAX_RUBRIC_LENGTH,
    MAX_SCALE,
    MAX_TIMEZONE_LENGTH,
)
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.manifest.exceptions import SAMValidationError

from .base import (
    CART,
    CONTENT,
    FIELD,
    MODULE_IDENTIFIER,
    MULTIPLE_CHOICE,
    OUTCOME,
    PAIR,
    RATING,
    TEXT,
    SAMInterviewSpecPart,
    answer_texts,
)
from .option import SAMInterviewSpecOption
from .rules import (
    SAMInterviewSpecGenerate,
    SAMInterviewSpecRule,
    SAMInterviewSpecValidator,
)
from .step_checks import (
    check_fields_of_type,
    check_options,
    check_rules,
    check_settings,
    possible_answers,
)


class SAMInterviewSpecStep(SAMInterviewSpecPart):
    """Smarter API Interview Manifest Interview.spec.steps[]."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".steps"

    name: str = Field(
        ...,
        max_length=MAX_NAME_LENGTH,
        description=f"{class_identifier}.name[str]: the step's name, in snake_case, which goTo refers to. Unique.",
    )
    type: Literal[tuple(SAMInterviewStepType.all())] = Field(  # type: ignore[valid-type]
        ...,
        description=f"{class_identifier}.type[str]: what the step shows or asks. One of: {SAMInterviewStepType.all()}.",
    )
    prompt: str = Field(
        ...,
        min_length=1,
        max_length=MAX_PROMPT_LENGTH,
        description=f"{class_identifier}.prompt[str]: the question, or the content to show, in Markdown.",
    )
    options: Optional[list[Union[str, SAMInterviewSpecOption]]] = Field(
        default=None,
        description=(
            f"{class_identifier}.options[list]: the options of a {PAIR} (exactly 2, each at most {MAX_OPTION_LENGTH} "
            f"characters of Markdown) or a {MULTIPLE_CHOICE} (2 to {MAX_OPTIONS}, each at most "
            f"{MAX_CHOICE_OPTION_LENGTH} characters). An order's option may be an object, with its text, price and "
            "maxQuantity."
        ),
    )
    maxPicks: Optional[int] = Field(
        default=None,
        ge=1,
        description=(
            f"{class_identifier}.maxPicks[int]: how many options of a {MULTIPLE_CHOICE} the person may pick. Defaults to "
            "1, or to all of them if the step has several correct options."
        ),
    )
    allowOther: bool = Field(
        default=False,
        description=(
            f"{class_identifier}.allowOther[bool]: whether the person may write an answer of their own to a "
            f"{MULTIPLE_CHOICE}. Defaults to false."
        ),
    )
    scale: Optional[int] = Field(
        default=None,
        ge=2,
        le=MAX_SCALE,
        description=f"{class_identifier}.scale[int]: the highest number of a {RATING}. Defaults to {DEFAULT_SCALE}.",
    )
    correct: Optional[list[str]] = Field(
        default=None,
        description=(
            f"{class_identifier}.correct[list]: the right options of a quiz's {MULTIPLE_CHOICE}. The answer is right "
            "if it picks all of them and no other."
        ),
    )
    rubric: Optional[str] = Field(
        default=None,
        max_length=MAX_RUBRIC_LENGTH,
        description=(
            f"{class_identifier}.rubric[str]: what a good answer to a quiz's {TEXT} says. The LLM grades the answer by it."
        ),
    )
    points: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_POINTS,
        description=(
            f"{class_identifier}.points[int]: what the right answer earns, for a step with correct or rubric. "
            f"Defaults to {DEFAULT_POINTS}."
        ),
    )
    format: Optional[Literal[tuple(SAMInterviewFieldFormat.all())]] = Field(  # type: ignore[valid-type]
        default=None,
        description=(
            f"{class_identifier}.format[str]: the format of a {FIELD}'s answer, which Smarter checks. "
            f"One of: {SAMInterviewFieldFormat.all()}. Defaults to {SAMInterviewFieldFormat.TEXT.value}."
        ),
    )
    required: Optional[bool] = Field(
        default=None,
        description=(
            f"{class_identifier}.required[bool]: whether a {FIELD} must be answered. Defaults to true. The person skips "
            "a field that isn't required by sending a message that says so, e.g. skip."
        ),
    )
    pattern: Optional[str] = Field(
        default=None,
        max_length=MAX_PATTERN_LENGTH,
        description=(
            f"{class_identifier}.pattern[str]: a regular expression that the whole of a {FIELD}'s text answer must match."
        ),
    )
    minValue: Optional[float] = Field(
        default=None,
        description=f"{class_identifier}.minValue[float]: the smallest answer to a {FIELD} whose format is number.",
    )
    maxValue: Optional[float] = Field(
        default=None,
        description=f"{class_identifier}.maxValue[float]: the largest answer to a {FIELD} whose format is number.",
    )
    timezone: Optional[str] = Field(
        default=None,
        max_length=MAX_TIMEZONE_LENGTH,
        description=(
            f"{class_identifier}.timezone[str]: the time zone in which a {FIELD} whose format is datetime reads the "
            f"person's answer, as an IANA name, e.g. America/Toronto. Defaults to {DEFAULT_TIMEZONE}."
        ),
    )
    future: Optional[bool] = Field(
        default=None,
        description=(
            f"{class_identifier}.future[bool]: whether a {FIELD} whose format is datetime refuses a time that has "
            "passed, e.g. for a delivery or a pickup. Defaults to false."
        ),
    )
    validator: Optional[SAMInterviewSpecValidator] = Field(
        default=None,
        description=(
            f"{class_identifier}.validator[object]: the tool that checks a {FIELD}'s answer, e.g. an address against a "
            "geocoder. Smarter asks the step again when the tool refuses the answer, or can't be reached."
        ),
    )
    route: Optional[str] = Field(
        default=None,
        max_length=MAX_ROUTE_LENGTH,
        description=(
            f"{class_identifier}.route[str]: where a triage's {OUTCOME} sends the record, e.g. billing. "
            "It is saved with the record, and submit.tool receives it."
        ),
    )
    generate: Optional[SAMInterviewSpecGenerate] = Field(
        default=None,
        description=(
            f"{class_identifier}.generate[object]: how the LLM fills in a {PAIR}'s or a {MULTIPLE_CHOICE}'s options, or "
            f"a {CONTENT}'s text, when the person reaches the step. The step's own are shown if it fails."
        ),
    )
    instructions: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAX_GENERATE_INSTRUCTIONS_LENGTH,
        description=(
            f"{class_identifier}.instructions[str]: what the LLM is told while it takes an order in a {CART} step, "
            "besides how to use the cart, e.g. to suggest a drink with every pizza."
        ),
    )
    next: list[SAMInterviewSpecRule] = Field(
        default_factory=list,
        description=(
            f"{class_identifier}.next[list]: the rules that choose the next step, the first that matches the answer "
            "first. Without one that matches, the following step of the list comes next."
        ),
    )

    @property
    def is_scored(self) -> bool:
        """Whether the step's answer earns points."""
        return bool(self.correct or self.rubric)

    @property
    def score(self) -> int:
        """The points that the right answer earns: 0 for a step that isn't scored."""
        if not self.is_scored:
            return 0
        return self.points or DEFAULT_POINTS

    @property
    def highest_rating(self) -> int:
        """The highest number of a rating."""
        return self.scale or DEFAULT_SCALE

    @property
    def most_picks(self) -> int:
        """How many options of a multiple choice the person may pick, counting an order's item as often as it's picked."""
        if self.maxPicks:
            return self.maxPicks
        if self.has_prices:
            return self.most_items
        if self.correct and len(self.correct) > 1:
            return len(self.option_texts)
        return 1

    @property
    def option_texts(self) -> list[str]:
        """The options' texts, whether the manifest wrote them as text or as objects."""
        texts = []
        for option in self.options or []:
            if isinstance(option, SAMInterviewSpecOption):
                texts.append(option.text)
            else:
                texts.append(option)
        return texts

    @property
    def priced_options(self) -> list[SAMInterviewSpecOption]:
        """The options as objects: an option written as text has no price, and may be picked once."""
        priced = []
        for option in self.options or []:
            if isinstance(option, SAMInterviewSpecOption):
                priced.append(option)
            else:
                priced.append(SAMInterviewSpecOption(text=option))
        return priced

    @property
    def has_prices(self) -> bool:
        """Whether an option has a price or a quantity: an order's step."""
        for option in self.options or []:
            if isinstance(option, SAMInterviewSpecOption):
                return True
        return False

    @property
    def most_items(self) -> int:
        """How many items an order's step lets the person pick, counting each one as often as its quantity."""
        total = 0
        for option in self.priced_options:
            total += option.quantity_limit
        return total

    @property
    def is_required(self) -> bool:
        """Whether a field must be answered."""
        return self.required is not False

    @property
    def field_format(self) -> str:
        """A field's format."""
        return self.format or SAMInterviewFieldFormat.TEXT.value

    @field_validator("correct", mode="before")
    @classmethod
    def validate_answer_texts(cls, v: Any) -> Any:
        """
        Read the right options as text.

        :param v: The right options.
        :returns: The options as strings.
        :raises SAMValidationError: If one is a boolean.
        """
        return answer_texts(v, "correct")

    @field_validator("options", mode="before")
    @classmethod
    def validate_option_entries(cls, v: Any) -> Any:
        """
        Read each option as text, or as an object with a price.

        :param v: The options.
        :returns: The options, whose texts are strings.
        :raises SAMValidationError: If one is a boolean.
        """
        if not isinstance(v, list):
            return answer_texts(v, "options")
        entries: list[Any] = []
        for entry in v:
            if isinstance(entry, (dict, SAMInterviewSpecOption)):
                entries.append(entry)
                continue
            texts = answer_texts([entry], "options")
            entries.append(texts[0])
        return entries

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate that a field's time zone is one that Python knows, by its IANA name.

        :param v: The time zone's name, e.g. America/Toronto.
        :returns: The name.
        :raises SAMValidationError: If no time zone has that name.
        """
        if v is None:
            return v
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise SAMValidationError(
                f"timezone: '{v}' is not a time zone. Use an IANA name, e.g. America/Toronto or Europe/Paris."
            ) from e
        return v

    @field_validator("pattern")
    @classmethod
    def validate_pattern(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate that a field's pattern is a regular expression.

        :param v: The pattern.
        :returns: The pattern.
        :raises SAMValidationError: If Python can't compile it.
        """
        if v is None:
            return v
        try:
            re.compile(v)
        except re.error as e:
            raise SAMValidationError(f"pattern: '{v}' is not a regular expression: {e}.") from e
        return v

    @field_validator("next", mode="before")
    @classmethod
    def validate_next(cls, v: Any) -> Any:
        """
        Read a ``next`` without a value as no rules.

        :param v: The rules, or None.
        :returns: The rules.
        """
        return v or []

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        """
        Validate the step's name.

        :param v: The name.
        :returns: The name.
        :raises SAMValidationError: If it isn't snake_case, or is the reserved word that finishes the Interview.
        """
        if not SmarterValidator.is_valid_snake_case(v):
            raise SAMValidationError(f"name: '{v}' must be in snake_case, e.g. first_question.")
        if v == END:
            raise SAMValidationError(f"name: '{END}' is reserved: goTo: {END} finishes the Interview.")
        if v == CONFIRM_STEP:
            raise SAMValidationError(f"name: '{CONFIRM_STEP}' is reserved for the step that confirms an order.")
        return v

    def error(self, message: str) -> SAMValidationError:
        """
        Return an error that names the step.

        :param message: What is wrong.
        :returns: The error, to raise.
        """
        return SAMValidationError(f"step {self.name}: {message}")

    @model_validator(mode="after")
    def validate_fields_of_type(self) -> "SAMInterviewSpecStep":
        """
        Validate that the step has only the fields of its type, and that its settings fit one another.

        :returns: The step.
        :raises SAMValidationError: See :func:`~.step_checks.check_fields_of_type` and
            :func:`~.step_checks.check_settings`.
        """
        check_fields_of_type(self)
        check_settings(self)
        return self

    @model_validator(mode="after")
    def validate_options(self) -> "SAMInterviewSpecStep":
        """
        Validate the options of a pair or a multiple choice, and the right ones.

        :returns: The step.
        :raises SAMValidationError: See :func:`~.step_checks.check_options`.
        """
        check_options(self)
        return self

    @model_validator(mode="after")
    def validate_rules(self) -> "SAMInterviewSpecStep":
        """
        Validate that each rule of ``next`` can apply.

        :returns: The step.
        :raises SAMValidationError: See :func:`~.step_checks.check_rules`.
        """
        check_rules(self)
        return self

    def possible_answers(self) -> list[str]:
        """
        Return the answers that a rule's ``when`` may name.

        :returns: See :func:`~.step_checks.possible_answers`.
        """
        return possible_answers(self)


__all__ = ["SAMInterviewSpecStep"]
