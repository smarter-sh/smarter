"""
The words and patterns that the modes besides survey and quiz use to read a person's answers.

An order or a booking ends with a confirmation, whose two options are :data:`CONFIRM` and :data:`CHANGE`. A field that
isn't required is skipped with :data:`SKIP_WORD`. A checklist's check is answered with one of :data:`CHECK_RESULTS`,
or, in a chat that doesn't show its buttons, with one of the :data:`CHECK_WORDS`. An email or a phone field is checked
against :data:`EMAIL_PATTERN` or :data:`PHONE_PATTERN`, and an attestation's signature must be at least
:data:`ATTEST_MIN_NAME_LENGTH` characters long.

The patterns are deliberately loose. They catch a typing mistake, such as a phone number with a letter in it, and let
through the many ways that people write real addresses and numbers. The submit tool's word for a record that it
refused, :data:`REJECTED`, is here too, because both the record and the reply to the person read it.
"""

import re

from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewCheckResult,
)

CONFIRM = "Confirm"
"""The option that confirms an order or a booking."""


CHANGE = "Change"
"""The option that goes back to the first step, to change an order or a booking."""


SKIP_WORD = "skip"
"""What a person says to skip a field that isn't required."""


CHECK_RESULTS = (
    SAMInterviewCheckResult.PASS.value,
    SAMInterviewCheckResult.FAIL.value,
    SAMInterviewCheckResult.NA.value,
)
"""A check's results, in the order of its options: see :data:`smarter.apps.frontoffice.interview.steps.const.CHECK_TITLES`."""


CHECK_WORDS = {
    "pass": SAMInterviewCheckResult.PASS.value,
    "fail": SAMInterviewCheckResult.FAIL.value,
    "na": SAMInterviewCheckResult.NA.value,
    "n/a": SAMInterviewCheckResult.NA.value,
    "doesn't apply": SAMInterviewCheckResult.NA.value,
}
"""The words that answer a check, in a chat that doesn't show its buttons."""


EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
"""An email address: something, an @, then a domain with a dot in it."""


PHONE_PATTERN = re.compile(r"\+?[0-9][0-9 ()./-]{5,22}[0-9]")
"""A phone number: digits, spaces, parentheses, dots, slashes and dashes, with an optional + in front."""


ATTEST_MIN_NAME_LENGTH = 3
"""The fewest characters of the full name that signs an attestation."""


REJECTED = "rejected"
"""The status in a submit tool's result that says that it refused the record."""


__all__ = [
    "CONFIRM",
    "CHANGE",
    "SKIP_WORD",
    "CHECK_RESULTS",
    "CHECK_WORDS",
    "EMAIL_PATTERN",
    "PHONE_PATTERN",
    "ATTEST_MIN_NAME_LENGTH",
    "REJECTED",
]
