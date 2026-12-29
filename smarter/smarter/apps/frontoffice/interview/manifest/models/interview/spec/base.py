"""
The names that the modules of an Interview's spec share, and the base class of the spec's parts.

The names are the values of the step types, the modes and the conditions, as plain strings, because the fields of the
manifest's models hold strings. :func:`answer_texts` reads the answers that a manifest's author wrote as text.
"""

from typing import Any

from pydantic import ConfigDict

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewCondition,
    SAMInterviewMode,
    SAMInterviewStepType,
)
from smarter.lib.manifest.exceptions import SAMValidationError

from ..const import MANIFEST_KIND

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec"
"""The prefix of the spec's field descriptions, e.g. Interview.spec.quiz.passingScore."""

# The types of a step.
PAIR = SAMInterviewStepType.PAIR.value
MULTIPLE_CHOICE = SAMInterviewStepType.MULTIPLE_CHOICE.value
RATING = SAMInterviewStepType.RATING.value
TEXT = SAMInterviewStepType.TEXT.value
CONTENT = SAMInterviewStepType.CONTENT.value
FIELD = SAMInterviewStepType.FIELD.value
CHECK = SAMInterviewStepType.CHECK.value
OUTCOME = SAMInterviewStepType.OUTCOME.value
ATTEST = SAMInterviewStepType.ATTEST.value
CART = SAMInterviewStepType.CART.value

# The modes of an Interview.
ORDER = SAMInterviewMode.ORDER.value
BOOKING = SAMInterviewMode.BOOKING.value
APPLICATION = SAMInterviewMode.APPLICATION.value
TRIAGE = SAMInterviewMode.TRIAGE.value
ATTESTATION = SAMInterviewMode.ATTESTATION.value
POLL = SAMInterviewMode.POLL.value
CHECKLIST = SAMInterviewMode.CHECKLIST.value
QUIZ = SAMInterviewMode.QUIZ.value

SUBMITTING_MODES = (ORDER, BOOKING, APPLICATION, TRIAGE, CHECKLIST)
"""The modes whose record ``submit.tool`` receives."""

MODES_OF_STEP_TYPE = {
    OUTCOME: (TRIAGE,),
    ATTEST: (ATTESTATION,),
    CHECK: (CHECKLIST,),
    CART: (ORDER,),
}
"""The step types that only some modes have."""

# The conditions that the when of a rule may name.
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


__all__ = [
    "APPLICATION",
    "ATTEST",
    "ATTESTATION",
    "BOOKING",
    "BOTH",
    "CART",
    "CHECK",
    "CHECKLIST",
    "CONTENT",
    "CORRECT",
    "FIELD",
    "INCORRECT",
    "MODES_OF_STEP_TYPE",
    "MODULE_IDENTIFIER",
    "MULTIPLE_CHOICE",
    "NEITHER",
    "ORDER",
    "OUTCOME",
    "PAIR",
    "POLL",
    "QUIZ",
    "RATING",
    "SAMInterviewSpecPart",
    "SUBMITTING_MODES",
    "TEXT",
    "TRIAGE",
    "answer_texts",
]
