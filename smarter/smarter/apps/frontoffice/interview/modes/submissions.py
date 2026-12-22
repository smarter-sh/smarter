"""
What the Interview's ``submit.tool`` said about a run's record.

The harness sends the record to the submit tool as the arguments of a tool call, as though the LLM had made it, and the
tool answers with JSON or text. :func:`submission_of` reads the answer. A JSON object whose ``status`` is
:data:`~smarter.apps.frontoffice.interview.modes.const.REJECTED` refuses the record, for its ``reason``, e.g. a delivery address
outside the shop's area. Any other answer accepts it, and the record keeps the answer as it came.

:func:`submission_message` turns the submission into what the person reads at the end of the run, e.g. an order's final
price or a booking's reference. A submit tool is any of the LLMClient's tools, so its answer is free-form: only a
refusal needs a shape.
"""

import json

from pydantic import JsonValue

from smarter.apps.frontoffice.interview.modes.const import REJECTED
from smarter.apps.frontoffice.interview.modes.models import InterviewRecordSubmission


def submission_of(tool: str, result: str) -> InterviewRecordSubmission:
    """
    Return what a submit tool's result says.

    A result that is a JSON object whose ``status`` is ``rejected`` refuses the record, for its ``reason``. Any other
    result accepts it.

    :param tool: The tool's name.
    :param result: The tool's result, as the LLM would read it.
    :returns: The submission.
    """
    parsed: JsonValue = result
    try:
        parsed = json.loads(result)
    except ValueError:
        parsed = result
    status = "accepted"
    reason = ""
    if isinstance(parsed, dict) and parsed.get("status") == REJECTED:
        status = REJECTED
        reason = str(parsed.get("reason") or "")
    submission = InterviewRecordSubmission(tool=tool, status=status, reason=reason, result=parsed)
    return submission


def submission_message(submission: InterviewRecordSubmission) -> str:
    """
    Return what a submit tool said to the person, e.g. an order's final price or a booking's reference.

    :param submission: The submission.
    :returns: The result's ``message``, if it is a JSON object with one, or empty.
    """
    result = submission.result
    if isinstance(result, dict):
        message = result.get("message")
        if isinstance(message, str):
            return message
    return ""


__all__ = ["submission_of", "submission_message"]
