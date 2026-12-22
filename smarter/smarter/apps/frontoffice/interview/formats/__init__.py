"""
The field formats whose answers have a typed value: a postal address, and a date and time.

Most of a ``field`` step's formats are a check of the person's words: an email address, a phone number, a date, a
number or a web address either fits or it doesn't, and the words are the answer (see
:mod:`smarter.apps.frontoffice.interview.modes.fields`). Two formats need more, because a program that receives the answer can't
use the words as they are:

- :mod:`~smarter.apps.frontoffice.interview.formats.addresses`: a postal address, which the LLM sorts into its parts, and of which
  Smarter requires a first line, a city and a country.
- :mod:`~smarter.apps.frontoffice.interview.formats.datetimes`: a date and time, read in the step's time zone and kept as ISO 8601
  with its offset from UTC.

The run keeps each typed value beside the person's own words, in :attr:`InterviewSession.values
<smarter.apps.frontoffice.interview.models.InterviewSession.values>`, and the run's record gives it to the submit tool as the
answer's ``value``. A new format with a typed value gets a module here.

Every public name is imported here too, so that callers may import from ``smarter.apps.frontoffice.interview.formats``.
"""

from smarter.apps.frontoffice.interview.formats.addresses import (
    ADDRESS_INSTRUCTIONS,
    InterviewAddress,
    address_error,
    address_from,
    address_messages,
)
from smarter.apps.frontoffice.interview.formats.datetimes import (
    DATETIME_PATTERN,
    datetime_error,
    datetime_value,
    moment_of,
    zone_of,
)

__all__ = [
    "ADDRESS_INSTRUCTIONS",
    "DATETIME_PATTERN",
    "InterviewAddress",
    "address_error",
    "address_from",
    "address_messages",
    "datetime_error",
    "datetime_value",
    "moment_of",
    "zone_of",
]
