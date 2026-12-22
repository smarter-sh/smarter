"""
The checks of one step of an Interview, which :class:`~.step.SAMInterviewSpecStep`'s validators run.

Each check raises :class:`~smarter.lib.manifest.exceptions.SAMValidationError`, with the step's name, through the
step's ``error()``.
"""

from typing import TYPE_CHECKING

from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewCheckResult,
    SAMInterviewCondition,
    SAMInterviewFieldFormat,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    MAX_CHOICE_OPTION_LENGTH,
    MAX_OPTION_LENGTH,
    MAX_OPTIONS,
)

from .base import (
    BOTH,
    CART,
    CHECK,
    CONTENT,
    CORRECT,
    FIELD,
    INCORRECT,
    MULTIPLE_CHOICE,
    NEITHER,
    OUTCOME,
    PAIR,
    RATING,
    TEXT,
)

if TYPE_CHECKING:
    # step.py imports this module, so the step's class is imported only for the type checker.
    from .step import SAMInterviewSpecStep

TYPES_OF_FIELD = {
    "options": (PAIR, MULTIPLE_CHOICE),
    "maxPicks": (MULTIPLE_CHOICE,),
    "allowOther": (MULTIPLE_CHOICE,),
    "correct": (MULTIPLE_CHOICE,),
    "scale": (RATING,),
    "rubric": (TEXT,),
    "generate": (PAIR, MULTIPLE_CHOICE, CONTENT),
    "format": (FIELD,),
    "pattern": (FIELD,),
    "validator": (FIELD,),
    "route": (OUTCOME,),
    "instructions": (CART,),
}
"""The step types that use each of the fields that only some types have."""


def check_fields_of_type(step: "SAMInterviewSpecStep") -> None:
    """
    Check that a step has only the fields of its type.

    :param step: The step.
    :raises SAMValidationError: If it has a field that its type doesn't use, points without a way to score them, or
        ``generate`` on a scored step.
    """
    for field, types in TYPES_OF_FIELD.items():
        if getattr(step, field) and step.type not in types:
            raise step.error(f"{field} is only for {' and '.join(types)} steps, not {step.type}.")
    if step.required is not None and step.type != FIELD:
        raise step.error(f"required is only for {FIELD} steps, not {step.type}.")
    if step.points and not step.is_scored:
        raise step.error("points need correct, for a multipleChoice, or rubric, for a text.")
    if step.generate and step.is_scored:
        raise step.error("generate is not for a scored step: the LLM would choose its right answer.")


def check_field_settings(step: "SAMInterviewSpecStep") -> None:
    """
    Check that a field's range and time settings fit its format.

    :param step: The step.
    :raises SAMValidationError: If a range is on a step that isn't a number field, or is upside down, or if a time zone
        or ``future`` is on a step that isn't a datetime field.
    """
    has_range = step.minValue is not None or step.maxValue is not None
    is_number = step.type == FIELD and step.field_format == SAMInterviewFieldFormat.NUMBER.value
    if has_range and not is_number:
        raise step.error("minValue and maxValue are only for a field whose format is number.")
    if step.minValue is not None and step.maxValue is not None and step.minValue > step.maxValue:
        raise step.error("minValue is more than maxValue.")
    has_time_settings = step.timezone is not None or step.future is not None
    is_datetime = step.type == FIELD and step.field_format == SAMInterviewFieldFormat.DATETIME.value
    if has_time_settings and not is_datetime:
        raise step.error("timezone and future are only for a field whose format is datetime.")


def check_settings(step: "SAMInterviewSpecStep") -> None:
    """
    Check that a field's settings, an outcome's end and an order's prices fit the step.

    :param step: The step.
    :raises SAMValidationError: If a field's settings don't fit its format (see :func:`check_field_settings`); if an
        outcome has ``next``; or if options with a price are on a step that isn't an unscored multiple choice of the
        manifest's own.
    """
    check_field_settings(step)
    if step.type == OUTCOME and step.next:
        raise step.error("an outcome ends the Interview, so it has no next.")
    if not step.has_prices:
        return
    if step.type != MULTIPLE_CHOICE:
        raise step.error(f"options with a price are only for {MULTIPLE_CHOICE} steps.")
    if step.is_scored:
        raise step.error("an order's step isn't scored.")
    if step.generate:
        raise step.error("options with a price are the manifest's own: generate can't fill them in.")


def check_options(step: "SAMInterviewSpecStep") -> None:
    """
    Check the options of a pair or a multiple choice, and the right ones.

    :param step: The step.
    :raises SAMValidationError: If there are too few or too many, or one is blank, too long, repeated or a reserved
        word, or the right ones or the number of picks are wrong (see :func:`check_picks`).
    """
    if step.type not in (PAIR, MULTIPLE_CHOICE):
        return
    if step.generate and step.options is None:
        # the LLM fills the options in, and a step without them of its own is skipped if it fails.
        if step.maxPicks and step.maxPicks > MAX_OPTIONS:
            raise step.error(f"maxPicks is more than {MAX_OPTIONS}, the most options that the LLM can fill in.")
        return
    options = step.option_texts
    if step.type == PAIR and len(options) != 2:
        raise step.error("a pair has exactly 2 options.")
    if not 2 <= len(options) <= MAX_OPTIONS:
        raise step.error(f"a multipleChoice has 2 to {MAX_OPTIONS} options.")
    if len(set(options)) != len(options):
        raise step.error("its options must differ from one another.")
    for option in options:
        check_option_text(step, option)
    check_picks(step, options)


def check_picks(step: "SAMInterviewSpecStep", options: list[str]) -> None:
    """
    Check the right options, and how many options the person may pick.

    :param step: The step.
    :param options: The step's options.
    :raises SAMValidationError: If a right option isn't one of them, or the person may pick more options than there
        are (more items than an order's quantities allow), or fewer than the right ones.
    """
    correct = step.correct or []
    for option in correct:
        if option not in options:
            raise step.error(f"correct: '{option}' is not one of its options.")
    if step.correct == []:
        raise step.error("correct: name at least one option, or leave it out.")
    if step.has_prices:
        if step.most_picks > step.most_items:
            raise step.error("maxPicks is more than the items that the options let the person pick.")
    elif step.most_picks > len(options):
        raise step.error("maxPicks is more than the number of options.")
    if step.most_picks < len(correct):
        raise step.error("maxPicks is fewer than the number of correct options.")


def check_option_text(step: "SAMInterviewSpecStep", option: str) -> None:
    """
    Check the text of an option.

    :param step: The step.
    :param option: The option.
    :raises SAMValidationError: If it is blank, too long, or a word that has a meaning of its own in ``when``.
    """
    if not option:
        raise step.error("an option is blank.")
    longest = MAX_OPTION_LENGTH
    if step.type == MULTIPLE_CHOICE:
        longest = MAX_CHOICE_OPTION_LENGTH
    if len(option) > longest:
        raise step.error(f"an option is longer than {longest} characters.")
    if option in SAMInterviewCondition.all():
        raise step.error(f"'{option}' can't be an option, because it has a meaning of its own in when.")


def check_rules(step: "SAMInterviewSpecStep") -> None:
    """
    Check that each rule of a step's ``next`` can apply.

    :param step: The step.
    :raises SAMValidationError: If a rule names an answer that the step can't have, or follows one that always applies.
    """
    answers = possible_answers(step)
    for number, rule in enumerate(step.next, start=1):
        is_last = number == len(step.next)
        if rule.when is None and not is_last:
            raise step.error(f"next: rule {number} has no when, so the rules after it never apply.")
        for answer in rule.when or []:
            if answer not in answers:
                expected = ", ".join(answers) or "none, so leave when out"
                raise step.error(f"next: when: '{answer}' is not an answer of this step. Its answers: {expected}.")


def possible_answers(step: "SAMInterviewSpecStep") -> list[str]:
    """
    Return the answers that a rule's ``when`` may name.

    :param step: The step.
    :returns: The options, a check's results, the ratings, and the conditions that the step's answer can meet. A step
        that the LLM fills in has none of its options, which aren't known until it is shown.
    """
    answers = []
    if not step.generate:
        answers.extend(step.option_texts)
    if step.type == CHECK:
        answers.extend(SAMInterviewCheckResult.all())
    if step.type == PAIR:
        answers.extend([BOTH, NEITHER])
    if step.type == RATING:
        for rating in range(1, step.highest_rating + 1):
            answers.append(str(rating))
    if step.is_scored:
        answers.extend([CORRECT, INCORRECT])
    return answers


__all__ = [
    "TYPES_OF_FIELD",
    "check_field_settings",
    "check_fields_of_type",
    "check_option_text",
    "check_options",
    "check_picks",
    "check_rules",
    "check_settings",
    "possible_answers",
]
