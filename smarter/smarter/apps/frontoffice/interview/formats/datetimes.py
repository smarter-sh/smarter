"""
The date and time that answer a ``field`` step whose format is ``datetime``, e.g. when to deliver an order.

A person writes the time as ``YYYY-MM-DD HH:MM``, e.g. ``2026-12-24 18:30``, or with a ``T`` between the date and the
time, as ISO 8601 does. Smarter reads it in the step's ``timezone``, an IANA name such as ``America/Toronto``
(:data:`~smarter.apps.frontoffice.interview.manifest.models.interview.const.DEFAULT_TIMEZONE` when the step names none),
because a time without its zone means different moments to a shop in Toronto and a customer in Vancouver. The format is
strict on purpose: ``03/04`` is March 4 in one country and April 3 in another, and an order delivered on the wrong day
is worse than a question asked twice.

:func:`datetime_error` says what is wrong with an answer, including a time that has passed, for a step with
``future: true``. :func:`datetime_value` gives the moment as ISO 8601 with its offset from UTC, e.g.
``2026-12-24T18:30:00-05:00``, which the run keeps beside the person's own words and the record gives to the submit tool
as the answer's ``value``.
"""

import re
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from django.utils import timezone

from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    DEFAULT_TIMEZONE,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)

DATETIME_PATTERN = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})")
"""
A date and time as a person writes them, e.g. ``2026-12-24 18:30`` or ``2026-12-24T18:30``.

The date is four digits of the year, two of the month and two of the day, separated by dashes. Then come a space or a T,
and two digits of the hour and two of the minute, separated by a colon. The pattern's two groups are the date and the
time. It checks the form only: :func:`moment_of` refuses a day or an hour that doesn't exist.
"""

DATETIME_EXAMPLE = "2026-12-24 18:30"
"""The example in the messages that ask for a date and time."""


def zone_of(step: SAMInterviewSpecStep) -> ZoneInfo:
    """
    Return the time zone in which a step reads its answer.

    :param step: A field whose format is datetime.
    :returns: Its ``timezone``, or :data:`DEFAULT_TIMEZONE`. The manifest's validation checked the name.
    """
    name = step.timezone or DEFAULT_TIMEZONE
    zone = ZoneInfo(name)
    return zone


def moment_of(step: SAMInterviewSpecStep, text: str) -> Optional[datetime]:
    """
    Return the moment that an answer names, in the step's time zone.

    :param step: A field whose format is datetime.
    :param text: The answer, e.g. 2026-12-24 18:30.
    :returns: The moment, with its time zone, or None for an answer that isn't a date and time as
        :data:`DATETIME_PATTERN` writes it, or names a day or an hour that doesn't exist, e.g. 2026-02-30.
    """
    match = DATETIME_PATTERN.fullmatch(text.strip())
    if match is None:
        return None
    day = match.group(1)
    hour = match.group(2)
    try:
        naive = datetime.strptime(f"{day} {hour}", "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    moment = naive.replace(tzinfo=zone_of(step))
    return moment


def datetime_error(step: SAMInterviewSpecStep, text: str) -> str:
    """
    Return what is wrong with a date and time.

    :param step: A field whose format is datetime.
    :param text: The answer.
    :returns: What to fix, as a sentence for the person, or empty for a date and time written as
        :data:`DATETIME_PATTERN` writes it, which is still to come if the step has ``future: true``.
    """
    moment = moment_of(step, text)
    if moment is None:
        return f"Please answer with a date and time, as year-month-day hour:minute, e.g. {DATETIME_EXAMPLE}."
    if step.future and moment <= timezone.now():
        return "Please answer with a date and time that is still to come."
    return ""


def datetime_value(step: SAMInterviewSpecStep, text: str) -> str:
    """
    Return the moment that an answer names, as ISO 8601 with its offset from UTC.

    :param step: A field whose format is datetime.
    :param text: An answer that :func:`datetime_error` accepted.
    :returns: The moment, e.g. 2026-12-24T18:30:00-05:00 for 2026-12-24 18:30 in America/Toronto, or empty for an
        answer that isn't a date and time.
    """
    moment = moment_of(step, text)
    if moment is None:
        return ""
    value = moment.isoformat()
    return value


__all__ = ["DATETIME_PATTERN", "datetime_error", "datetime_value", "moment_of", "zone_of"]
