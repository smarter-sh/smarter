"""
An attestation's signature: the full name with which a signed-in person agrees to a statement.

:func:`attest_error` refuses a name that is too short to be one. :func:`signature_of` builds the record's
:class:`~smarter.apps.frontoffice.interview.modes.models.InterviewRecordSignature` from the run's ``attest`` step: the name, and
when it was signed.

An attestation is evidence, so its record is never changed once it is saved, and only a signed-in person can sign one:
the harness refuses to start an attestation in an anonymous session.
"""

from typing import Optional

from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes.answers import latest_answers
from smarter.apps.frontoffice.interview.modes.checklists import step_types
from smarter.apps.frontoffice.interview.modes.const import ATTEST_MIN_NAME_LENGTH
from smarter.apps.frontoffice.interview.modes.models import InterviewRecordSignature


def attest_error(text: str) -> str:
    """
    Return what is wrong with the name that signs an attestation.

    :param text: The person's answer.
    :returns: What to fix, or empty for a name of at least :data:`~smarter.apps.frontoffice.interview.modes.const.ATTEST_MIN_NAME_LENGTH` characters.
    """
    if len(text.strip()) < ATTEST_MIN_NAME_LENGTH:
        return "To agree, please type your full name."
    return ""


def signature_of(run: InterviewSession) -> Optional[InterviewRecordSignature]:
    """
    Return the signature of an attestation's run.

    :param run: The run.
    :returns: The signature of its last attest step, or None if the person didn't sign.
    """
    types = step_types(run.interview)
    signature = None
    for name, answer in latest_answers(run).items():
        if types.get(name) != SAMInterviewStepType.ATTEST.value:
            continue
        signed_at = ""
        if answer.created_at is not None:
            signed_at = answer.created_at.isoformat()
        signature = InterviewRecordSignature(
            statement=answer.content_choice.question,
            name=answer.other.strip(),
            version=run.interview.version or "",
            signed_at=signed_at,
        )
    return signature


__all__ = ["attest_error", "signature_of"]
