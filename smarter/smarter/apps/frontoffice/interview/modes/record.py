"""
The record of a finished run, built from its answers and from what its mode adds.

:func:`run_record` gathers the run's answers (:mod:`smarter.apps.frontoffice.interview.modes.answers`), and for each mode what it
adds: an order's lines and total (:mod:`smarter.apps.frontoffice.interview.modes.orders`), a triage's outcome and route, an
attestation's signature (:mod:`smarter.apps.frontoffice.interview.modes.attestations`), and a checklist's failed checks
(:mod:`smarter.apps.frontoffice.interview.modes.checklists`).

The harness saves the record in :attr:`InterviewSession.result <smarter.apps.frontoffice.interview.models.InterviewSession.result>`
and sends it to the Interview's ``submit.tool``. This module sits at the top of the package, because it reads all the
others.
"""

from typing import Optional

from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewMode,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes.answers import record_answers
from smarter.apps.frontoffice.interview.modes.attestations import signature_of
from smarter.apps.frontoffice.interview.modes.checklists import failures_of
from smarter.apps.frontoffice.interview.modes.models import InterviewRecord
from smarter.apps.frontoffice.interview.modes.orders import order_of


def run_record(run: InterviewSession, outcome: Optional[SAMInterviewSpecStep] = None) -> InterviewRecord:
    """
    Return a run's record.

    :param run: The run, which is over.
    :param outcome: A triage's outcome step, which ended it.
    :returns: The record.
    """
    interview = run.interview
    user = run.prompt.end_user or ""
    if interview.poll_settings.get("anonymous"):
        user = ""
    record = InterviewRecord(
        interview=interview.name,
        version=interview.version or "",
        mode=interview.mode,
        run=run.pk,
        user=user,
        answers=record_answers(run),
    )
    if interview.mode == SAMInterviewMode.ORDER.value:
        record.order = order_of(run)
    if outcome is not None:
        record.outcome = outcome.name
        record.route = outcome.route or ""
    if interview.mode == SAMInterviewMode.ATTESTATION.value:
        record.signature = signature_of(run)
    if interview.mode == SAMInterviewMode.CHECKLIST.value:
        record.failures = failures_of(run)
    return record


__all__ = ["run_record"]
