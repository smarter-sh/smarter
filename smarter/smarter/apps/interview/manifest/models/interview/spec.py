"""
Smarter API Manifest - Interview.spec.

An Interview is a survey or a quiz that an LLMClient holds with a person in its chat. The manifest
declares its ``steps``, and Smarter, not the LLM, chooses each step and keeps the score.

.. code-block:: yaml

    spec:
      mode: quiz              # or survey
      start: lists            # the first step. Defaults to the first one of the list
      quiz:                   # only for mode: quiz
        passingScore: 70      # percent
        showAnswers: atEnd    # or never, afterEach
        maxAttempts: 3        # without it, any number
        timeLimitMinutes: 20  # without it, no limit
      steps:
        - name: lists
          type: multipleChoice
          prompt: What does len([1, 2, 3]) return?
          options: ["2", "3", "4"]
          correct: ["3"]
          points: 1
          next:
            - when: correct
              goTo: explain_loop
            - goTo: lists_easier
        - name: lists_easier
          type: multipleChoice
          prompt: Which of these is a list?
          options: ["[1, 2]", "(1, 2)", "{1, 2}"]
          correct: ["[1, 2]"]
        - name: explain_loop
          type: text
          prompt: In your own words, what does a for loop do?
          rubric: Says that it repeats code once for each item.
          points: 2

**The order of the steps.** After a step, Smarter takes the first rule of its ``next`` whose
``when`` matches the answer. A rule without ``when`` always matches. If no rule matches, or the step
has no ``next``, the following step of the list comes next, and the Interview finishes after the last
one. ``goTo: end`` finishes it earlier.

``when`` is an answer, or a list of answers, any of which matches:

- of a ``multipleChoice``, the text of an option;
- of a ``pair``, the text of an option, ``both`` or ``neither``;
- of a ``rating``, a number;
- of a step with points, ``correct`` or ``incorrect``.

Every step must be reachable from ``start``, and no path may lead back to a step that it has passed, so
that every Interview finishes.

**Steps that the LLM fills in.** A ``pair``, a ``multipleChoice`` or a ``content`` step may have ``generate``,
whose ``instructions`` tell the LLM how to fill it in when the person reaches it: a pair's two options, a multiple
choice's options, or a content's text. The LLM uses the LLMClient's model and tools, e.g. a plugin that looks up the
options, and sees the conversation so far, so the step can depend on the person's earlier answers.

.. code-block:: yaml

        - name: pick_course
          type: pair
          prompt: Which of these suits you better?
          generate:
            instructions: >
              Look up two introductory AI courses with stackademy_sql, and offer them as the two
              options, with each course's length, price and description.

The step's own ``options``, or a content's ``prompt``, are what it shows if the LLM fails to fill it in. Without them,
the Interview skips the step. A step with ``generate`` isn't scored, and a rule's ``when`` can't name its options, which
aren't known until it is shown: a pair's rules may name ``both`` and ``neither``.
"""

import os
from typing import Any, ClassVar, Literal, Optional

from pydantic import ConfigDict, Field, field_validator, model_validator

from smarter.apps.interview.manifest.enum import (
    SAMInterviewCondition,
    SAMInterviewMode,
    SAMInterviewShowAnswers,
    SAMInterviewStepType,
)
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.models import AbstractSAMOwnedSpecBase, AbstractSAMSpecBase

from .const import (
    DEFAULT_PASSING_SCORE,
    DEFAULT_POINTS,
    DEFAULT_SCALE,
    END,
    MANIFEST_KIND,
    MAX_ATTEMPTS,
    MAX_CHOICE_OPTION_LENGTH,
    MAX_GENERATE_INSTRUCTIONS_LENGTH,
    MAX_NAME_LENGTH,
    MAX_OPTION_LENGTH,
    MAX_OPTIONS,
    MAX_POINTS,
    MAX_PROMPT_LENGTH,
    MAX_RUBRIC_LENGTH,
    MAX_SCALE,
    MAX_STEPS,
    MAX_TIME_LIMIT_MINUTES,
)
from .graph import find_loop, following_steps, reachable_steps

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"

PAIR = SAMInterviewStepType.PAIR.value
MULTIPLE_CHOICE = SAMInterviewStepType.MULTIPLE_CHOICE.value
RATING = SAMInterviewStepType.RATING.value
TEXT = SAMInterviewStepType.TEXT.value
CONTENT = SAMInterviewStepType.CONTENT.value

CORRECT = SAMInterviewCondition.CORRECT.value
INCORRECT = SAMInterviewCondition.INCORRECT.value
BOTH = SAMInterviewCondition.BOTH.value
NEITHER = SAMInterviewCondition.NEITHER.value


def answer_texts(value: Any, field: str) -> Any:
    """
    Return a list of answers as strings, as a manifest's author wrote them.

    YAML reads an answer such as ``3`` as a number, which becomes the text ``"3"``. It reads ``yes``, ``no``, ``on`` and
    ``off`` as booleans, whose original word is lost, so these are refused.

    :param value: An answer, or a list of them.
    :param field: The field's name, for the error message.
    :returns: The answers as strings. Anything else is returned as it is, for Pydantic to refuse.
    :raises SAMValidationError: If an answer is a boolean.
    """
    if value is None:
        return None
    if not isinstance(value, list):
        value = [value]
    texts = []
    for item in value:
        if isinstance(item, bool):
            raise SAMValidationError(f"{field}: put quotes around yes, no, true, false, on and off, e.g. 'yes'.")
        if isinstance(item, (int, float)):
            item = str(item)
        if isinstance(item, str):
            item = item.strip()
        texts.append(item)
    return texts


class SAMInterviewSpecPart(AbstractSAMSpecBase):
    """
    Base class of the objects in an Interview's spec.

    It refuses a field that it doesn't know. A misspelled ``when``, for example, would otherwise be ignored, and its
    rule would apply to every answer.
    """

    model_config = ConfigDict(extra="forbid")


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
        description=f"{class_identifier}.maxAttempts[int]: how often a person may take the quiz. Defaults to any number.",
    )
    timeLimitMinutes: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_TIME_LIMIT_MINUTES,
        description=f"{class_identifier}.timeLimitMinutes[int]: the minutes to finish the quiz in. Defaults to no limit.",
    )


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
    options: Optional[list[str]] = Field(
        default=None,
        description=(
            f"{class_identifier}.options[list]: the options of a {PAIR} (exactly 2, each at most {MAX_OPTION_LENGTH} "
            f"characters of Markdown) or a {MULTIPLE_CHOICE} (2 to {MAX_OPTIONS}, each at most "
            f"{MAX_CHOICE_OPTION_LENGTH} characters)."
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
    generate: Optional[SAMInterviewSpecGenerate] = Field(
        default=None,
        description=(
            f"{class_identifier}.generate[object]: how the LLM fills in a {PAIR}'s or a {MULTIPLE_CHOICE}'s options, or "
            f"a {CONTENT}'s text, when the person reaches the step. The step's own are shown if it fails."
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
        """How many options of a multiple choice the person may pick."""
        if self.maxPicks:
            return self.maxPicks
        if self.correct and len(self.correct) > 1:
            return len(self.options or [])
        return 1

    @field_validator("options", "correct", mode="before")
    @classmethod
    def validate_answer_texts(cls, v: Any) -> Any:
        """
        Read options as text.

        :param v: The options.
        :returns: The options as strings.
        :raises SAMValidationError: If one is a boolean.
        """
        return answer_texts(v, "options and correct")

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
        Validate that the step has only the fields of its type.

        :returns: The step.
        :raises SAMValidationError: If it has a field that its type doesn't use.
        """
        types_of_field = {
            "options": (PAIR, MULTIPLE_CHOICE),
            "maxPicks": (MULTIPLE_CHOICE,),
            "allowOther": (MULTIPLE_CHOICE,),
            "correct": (MULTIPLE_CHOICE,),
            "scale": (RATING,),
            "rubric": (TEXT,),
            "generate": (PAIR, MULTIPLE_CHOICE, CONTENT),
        }
        for field, types in types_of_field.items():
            if getattr(self, field) and self.type not in types:
                raise self.error(f"{field} is only for {' and '.join(types)} steps, not {self.type}.")
        if self.points and not self.is_scored:
            raise self.error("points need correct, for a multipleChoice, or rubric, for a text.")
        if self.generate and self.is_scored:
            raise self.error("generate is not for a scored step: the LLM would choose its right answer.")
        return self

    @model_validator(mode="after")
    def validate_options(self) -> "SAMInterviewSpecStep":
        """
        Validate the options of a pair or a multiple choice, and the right ones.

        :returns: The step.
        :raises SAMValidationError: If there are too few or too many, or one is blank, too long, repeated or a reserved
            word, or the right ones or the number of picks are wrong (see :meth:`validate_picks`).
        """
        if self.type not in (PAIR, MULTIPLE_CHOICE):
            return self
        if self.generate and self.options is None:
            # the LLM fills the options in, and a step without them of its own is skipped if it fails.
            if self.maxPicks and self.maxPicks > MAX_OPTIONS:
                raise self.error(f"maxPicks is more than {MAX_OPTIONS}, the most options that the LLM can fill in.")
            return self
        options = self.options or []
        if self.type == PAIR and len(options) != 2:
            raise self.error("a pair has exactly 2 options.")
        if not 2 <= len(options) <= MAX_OPTIONS:
            raise self.error(f"a multipleChoice has 2 to {MAX_OPTIONS} options.")
        if len(set(options)) != len(options):
            raise self.error("its options must differ from one another.")
        for option in options:
            self.validate_option_text(option)
        self.validate_picks(options)
        return self

    def validate_picks(self, options: list[str]) -> None:
        """
        Validate the right options, and how many options the person may pick.

        :param options: The step's options.
        :raises SAMValidationError: If a right option isn't one of them, or the person may pick more options than there
            are, or fewer than the right ones.
        """
        correct = self.correct or []
        for option in correct:
            if option not in options:
                raise self.error(f"correct: '{option}' is not one of its options.")
        if self.correct == []:
            raise self.error("correct: name at least one option, or leave it out.")
        if self.most_picks > len(options):
            raise self.error("maxPicks is more than the number of options.")
        if self.most_picks < len(correct):
            raise self.error("maxPicks is fewer than the number of correct options.")

    def validate_option_text(self, option: str) -> None:
        """
        Validate the text of an option.

        :param option: The option.
        :raises SAMValidationError: If it is blank, too long, or a word that has a meaning of its own in ``when``.
        """
        if not option:
            raise self.error("an option is blank.")
        longest = MAX_OPTION_LENGTH
        if self.type == MULTIPLE_CHOICE:
            longest = MAX_CHOICE_OPTION_LENGTH
        if len(option) > longest:
            raise self.error(f"an option is longer than {longest} characters.")
        if option in SAMInterviewCondition.all():
            raise self.error(f"'{option}' can't be an option, because it has a meaning of its own in when.")

    @model_validator(mode="after")
    def validate_rules(self) -> "SAMInterviewSpecStep":
        """
        Validate that each rule of ``next`` can apply.

        :returns: The step.
        :raises SAMValidationError: If a rule names an answer that the step can't have, or follows one that always applies.
        """
        possible_answers = self.possible_answers()
        for number, rule in enumerate(self.next, start=1):
            is_last = number == len(self.next)
            if rule.when is None and not is_last:
                raise self.error(f"next: rule {number} has no when, so the rules after it never apply.")
            for answer in rule.when or []:
                if answer not in possible_answers:
                    expected = ", ".join(possible_answers) or "none, so leave when out"
                    raise self.error(f"next: when: '{answer}' is not an answer of this step. Its answers: {expected}.")
        return self

    def possible_answers(self) -> list[str]:
        """
        Return the answers that a rule's ``when`` may name.

        :returns: The options, the ratings, and the conditions that the step's answer can meet. A step that the LLM
            fills in has none of its options, which aren't known until it is shown.
        """
        answers = []
        if not self.generate:
            answers.extend(self.options or [])
        if self.type == PAIR:
            answers.extend([BOTH, NEITHER])
        if self.type == RATING:
            for rating in range(1, self.highest_rating + 1):
                answers.append(str(rating))
        if self.is_scored:
            answers.extend([CORRECT, INCORRECT])
        return answers


class SAMInterviewSpec(AbstractSAMOwnedSpecBase):
    """Smarter API Interview Manifest Interview.spec."""

    model_config = ConfigDict(extra="forbid")

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    mode: Literal[tuple(SAMInterviewMode.all())] = Field(  # type: ignore[valid-type]
        ...,
        description=f"{class_identifier}.mode[str]: what the {MANIFEST_KIND} is for. One of: {SAMInterviewMode.all()}.",
    )
    start: Optional[str] = Field(
        default=None,
        description=f"{class_identifier}.start[str]: the name of the first step. Defaults to the first one of steps.",
    )
    quiz: Optional[SAMInterviewSpecQuiz] = Field(
        default=None,
        description=f"{class_identifier}.quiz[object]: the rules of a quiz. Only for mode: quiz.",
    )
    steps: list[SAMInterviewSpecStep] = Field(
        ...,
        min_length=1,
        max_length=MAX_STEPS,
        description=f"{class_identifier}.steps[list]: what the {MANIFEST_KIND} shows and asks. At most {MAX_STEPS}.",
    )

    @property
    def first_step(self) -> str:
        """The name of the step that the Interview starts with."""
        return self.start or self.steps[0].name

    @model_validator(mode="after")
    def validate_mode(self) -> "SAMInterviewSpec":
        """
        Validate that a quiz scores something, and that a survey scores nothing.

        :returns: The spec.
        :raises SAMValidationError: If it doesn't.
        """
        scored_steps = [step.name for step in self.steps if step.is_scored]
        if self.mode == SAMInterviewMode.QUIZ.value:
            if not scored_steps:
                raise SAMValidationError("steps: a quiz needs at least one step with correct or rubric.")
            return self
        if self.quiz is not None:
            raise SAMValidationError("quiz: is only for mode: quiz.")
        if scored_steps:
            raise SAMValidationError(f"step {scored_steps[0]}: correct and rubric are only for mode: quiz.")
        return self

    @model_validator(mode="after")
    def validate_paths(self) -> "SAMInterviewSpec":
        """
        Validate that every step can be reached, and that every path finishes.

        :returns: The spec.
        :raises SAMValidationError: If two steps have the same name, ``start`` or a ``goTo`` names no step, a path loops,
            or a step can't be reached.
        """
        names = [step.name for step in self.steps]
        for name in names:
            if names.count(name) > 1:
                raise SAMValidationError(f"steps: more than one step is named {name}.")
        if self.first_step not in names:
            raise SAMValidationError(f"start: there is no step named {self.first_step}.")
        for step in self.steps:
            for rule in step.next:
                if rule.goTo != END and rule.goTo not in names:
                    raise step.error(f"next: goTo: there is no step named {rule.goTo}.")

        following = following_steps(self.steps)
        loop = find_loop(following)
        if loop:
            path = " -> ".join(loop)
            raise SAMValidationError(f"steps: {path} is a loop, so the {MANIFEST_KIND} could never finish.")
        reachable = reachable_steps(following, self.first_step)
        unreachable = [name for name in names if name not in reachable]
        if unreachable:
            raise SAMValidationError(f"steps: no path from {self.first_step} leads to {', '.join(unreachable)}.")
        return self
