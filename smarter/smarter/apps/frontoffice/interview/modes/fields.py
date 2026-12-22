"""
The checks of a ``field`` step's answer, which Smarter runs before it saves the answer.

A field takes the person's words and checks them against its ``format``: an email address, a phone number, a date, a
date and time, a number within the step's ``minValue`` and ``maxValue``, or a web address. A step's ``pattern``, a
regular expression, is checked after the format. :func:`field_error` returns what the person should fix, as a sentence
for them, and the harness asks the step again with it.

A field that isn't required is skipped by saying :data:`~smarter.apps.frontoffice.interview.modes.const.SKIP_WORD`
(:func:`is_skipped`). An address is checked once the LLM has sorted it into its parts, by the harness: see
:mod:`smarter.apps.frontoffice.interview.formats.addresses`. A date and time is read in the step's time zone: see
:mod:`smarter.apps.frontoffice.interview.formats.datetimes`.
"""

import re
from datetime import date
from urllib.parse import urlparse

from smarter.apps.frontoffice.interview.formats.datetimes import datetime_error
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewFieldFormat,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.modes.const import (
    EMAIL_PATTERN,
    PHONE_PATTERN,
    SKIP_WORD,
)


def is_skipped(step: SAMInterviewSpecStep, text: str) -> bool:
    """
    Return whether a person skips a field.

    :param step: A field.
    :param text: Their answer.
    :returns: True if the field isn't required, and they said :data:`~smarter.apps.frontoffice.interview.modes.const.SKIP_WORD`, or nothing.
    """
    if step.is_required:
        return False
    words = text.strip().casefold()
    return words in ("", SKIP_WORD)


def field_error(step: SAMInterviewSpecStep, text: str) -> str:
    """
    Return what is wrong with the answer to a field.

    :param step: A field.
    :param text: The person's answer.
    :returns: What the person should fix, as a sentence for them, or empty if the answer fits.
    """
    if is_skipped(step, text):
        return ""
    value = text.strip()
    if not value:
        return "Please answer the question."
    error = format_error(step, value)
    if error:
        return error
    if step.pattern and not re.fullmatch(step.pattern, value):
        return "Please check the format of your answer."
    return ""


def format_error(step: SAMInterviewSpecStep, value: str) -> str:
    """
    Return what is wrong with the answer to a field, for its format.

    An address's parts are checked by the harness, once the LLM has sorted them: see
    :func:`~smarter.apps.frontoffice.interview.formats.addresses.address_error`.

    :param step: A field.
    :param value: The person's answer, without the spaces around it.
    :returns: What the person should fix, as a sentence for them, or empty if the answer fits the format.
    """
    field_format = step.field_format
    error = ""
    if field_format == SAMInterviewFieldFormat.EMAIL.value and not EMAIL_PATTERN.fullmatch(value):
        error = "Please answer with an email address, e.g. name@example.com."
    elif field_format == SAMInterviewFieldFormat.PHONE.value and not PHONE_PATTERN.fullmatch(value):
        error = "Please answer with a phone number."
    elif field_format == SAMInterviewFieldFormat.DATE.value:
        error = date_error(value)
    elif field_format == SAMInterviewFieldFormat.DATETIME.value:
        error = datetime_error(step, value)
    elif field_format == SAMInterviewFieldFormat.NUMBER.value:
        error = number_error(step, value)
    elif field_format == SAMInterviewFieldFormat.URL.value:
        error = url_error(value)
    return error


def date_error(value: str) -> str:
    """
    Return what is wrong with a date.

    :param value: The answer.
    :returns: What to fix, or empty for a date written as year-month-day, e.g. 2026-12-20.
    """
    try:
        date.fromisoformat(value)
    except ValueError:
        return "Please answer with a date, as year-month-day, e.g. 2026-12-20."
    return ""


def number_error(step: SAMInterviewSpecStep, value: str) -> str:
    """
    Return what is wrong with a number.

    :param step: A field whose format is number.
    :param value: The answer.
    :returns: What to fix, or empty for a number between the field's minValue and maxValue.
    """
    try:
        number = float(value)
    except ValueError:
        return "Please answer with a number."
    if step.minValue is not None and number < step.minValue:
        return f"Please answer with a number of at least {format_number(step.minValue)}."
    if step.maxValue is not None and number > step.maxValue:
        return f"Please answer with a number of at most {format_number(step.maxValue)}."
    return ""


def url_error(value: str) -> str:
    """
    Return what is wrong with a url.

    :param value: The answer.
    :returns: What to fix, or empty for an http or https url with a host.
    """
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "Please answer with a web address, e.g. https://example.com."
    return ""


def format_number(number: float) -> str:
    """
    Return a number as a person writes it: 3 rather than 3.0.

    :param number: The number.
    :returns: The text.
    """
    if number == int(number):
        return str(int(number))
    return str(number)


__all__ = ["is_skipped", "field_error", "format_error", "date_error", "number_error", "url_error", "format_number"]
