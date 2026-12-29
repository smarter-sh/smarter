"""
Run the parts of an Interview that its mode adds, besides the steps that a survey and a quiz have.

These are who may start it; what the answer to a field, a check or an attest step must be; the confirmation of an order
or a booking; the price of an order's fees and taxes, from its ``quote.tool``; a poll's totals; and the submission of
the run's record to the Interview's ``submit.tool``.

The record is sent to each tool as the arguments of a call of the tool, as though the LLM had made it, so that it takes
the path of every tool call: the arguments Guardrails screen it, the tool's charges are recorded and journaled, and the
call and its result join the thread, where the workbench shows them and the LLM reads them. The plain logic is in
:mod:`smarter.apps.frontoffice.interview.modes`.
"""

from typing import Optional
from uuid import uuid4

from smarter.apps.backoffice.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.harness.utils import prompt_id
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewMode,
    SAMInterviewShowResults,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.modes import (
    QUOTE_CALL_ID_PREFIX,
    InterviewRecord,
    InterviewRecordSubmission,
    attest_error,
    check_error,
    failures_of,
    field_error,
    has_voted,
    order_text,
    poll_totals_text,
    quote_failed,
    quote_of,
    run_record,
    save_quote,
    shows_totals,
    submission_message,
    submission_of,
)
from smarter.lib import logging

from .fields import (
    InterviewFields,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)

SIGN_IN_TO_ATTEST_TEXT = "Please sign in to sign this attestation: it records who agreed to it."
"""What an attestation says to a person in an anonymous session."""

SIGN_IN_TO_TAKE_QUIZ_TEXT = "Please sign in to take this quiz."
"""What a quiz with ``requireSignIn`` says to a person in an anonymous session."""

ALREADY_VOTED_TEXT = "You have voted in this poll already."
"""What a poll says to a signed-in person who voted in it before."""

SUBMIT_TOOL_MISSING_TEXT = "Smarter couldn't send it: the LLMClient has no tool named {tool}."
"""What a run says when the Interview's submit.tool isn't one of the LLMClient's tools."""

SUBMIT_TOOL_FAILED_TEXT = "Smarter couldn't send it: the tool failed. Please try again later."
"""What a run says when the Interview's submit.tool raised an error."""

SUBMIT_CALL_ID = "smarter_interview_submit"
"""The id of the tool call that submits a run's record."""


class InterviewModes(InterviewFields):
    """
    Run the parts of an Interview that its mode adds.

    See the module's docstring.
    """

    def mode_refusal(self, interview: Interview, prompt: Prompt) -> str:
        """
        Return why a person may not start an Interview, if its mode forbids it.

        :param interview: The Interview.
        :param prompt: The chat session.
        :returns: What to tell them: an attestation, and a quiz with ``requireSignIn``, need a signed-in person, and
            a poll takes one vote from each. Empty if they may start it.
        """
        if interview.mode == SAMInterviewMode.QUIZ.value:
            requires_sign_in = interview.quiz_settings.get("requireSignIn", False)
            if requires_sign_in and not prompt.end_user:
                return SIGN_IN_TO_TAKE_QUIZ_TEXT
        if interview.mode == SAMInterviewMode.ATTESTATION.value and not prompt.end_user:
            return SIGN_IN_TO_ATTEST_TEXT
        if interview.mode == SAMInterviewMode.POLL.value:
            llmclient_id = prompt.llmclient_id  # type: ignore[attr-defined]
            if has_voted(interview, llmclient_id, prompt.end_user):
                return ALREADY_VOTED_TEXT
        return ""

    def mode_answer_error(self, step: SAMInterviewSpecStep, answer: PromptChatApiContentChoiceAnswer) -> str:
        """
        Return what is wrong with the answer to a field, a check or an attest step.

        :param step: The step that waits.
        :param answer: The person's answer.
        :returns: What they should fix, which Smarter asks them before it asks the step again, or empty.
        """
        if step.type == SAMInterviewStepType.FIELD.value:
            return field_error(step, answer.other)
        if step.type == SAMInterviewStepType.CHECK.value:
            return check_error(answer.picks, answer.other)
        if step.type == SAMInterviewStepType.ATTEST.value:
            return attest_error(answer.other)
        return ""

    def vote_lines(self, run: InterviewSession, step: SAMInterviewSpecStep) -> list[str]:
        """
        Return a poll's totals for a step that was just answered, if the poll shows them after each vote.

        :param run: The run.
        :param step: The step.
        :returns: The totals, as one paragraph, or nothing.
        """
        if not shows_totals(run.interview, SAMInterviewShowResults.AFTER_VOTE.value):
            return []
        text = poll_totals_text(run.interview, step, run)
        if not text:
            return []
        return [text]

    def submit_record(self, run: InterviewSession, record: InterviewRecord) -> Optional[InterviewRecordSubmission]:
        """
        Send a run's record to the Interview's ``submit.tool``, as a call of the tool.

        :param run: The run, which is over.
        :param record: Its record.
        :returns: What the tool answered, or None for an Interview without ``submit``.
        """
        tool = run.interview.submit_tool
        if not tool:
            return None
        arguments = record.model_dump(mode="json", exclude={"submission"})
        call = self.call_tool(tool, SUBMIT_CALL_ID, arguments, run.interview.name)
        if not call.offered:
            logger.warning(
                "prompt %s: Interview %s names a submit tool that isn't offered.",
                prompt_id(self.harness.prompt),
                run.interview.pk,
            )
            reason = SUBMIT_TOOL_MISSING_TEXT.format(tool=tool)
            return InterviewRecordSubmission(tool=tool, status="rejected", reason=reason)
        if call.blocked:
            return InterviewRecordSubmission(tool=tool, status="rejected", reason="A Guardrail blocked it.")
        if call.error:
            return InterviewRecordSubmission(tool=tool, status="rejected", reason=SUBMIT_TOOL_FAILED_TEXT)
        result = call.result
        submission = submission_of(tool, result)
        logger.info(
            "prompt %s: the submit tool %s the record of its Interview run.",
            prompt_id(self.harness.prompt),
            submission.status,
        )
        return submission

    def quote_order(self, run: InterviewSession) -> None:
        """
        Have an order's ``quote.tool`` price it, and keep the quote on the run, for its confirmation.

        The tool receives the order's record so far, without a quote's charges. A tool that is missing, blocked or
        failed, or a result that Smarter can't read, leaves a ``failed`` quote, and the confirmation asks the person
        to try again: see :func:`~smarter.apps.frontoffice.interview.modes.orders.confirmation_question`.

        :param run: A run of an order whose last step is answered.
        """
        tool = run.interview.quote_tool
        if not tool:
            return
        # the record that the tool prices is the order alone: an earlier quote's charges stay out of it.
        save_quote(run, None)
        record = run_record(run)
        arguments = record.model_dump(mode="json", exclude={"submission"})
        call_id = f"{QUOTE_CALL_ID_PREFIX}{uuid4().hex[:12]}"
        call = self.call_tool(tool, call_id, arguments, run.interview.name)
        if not call.offered:
            quote = quote_failed(f"the LLMClient has no tool named {tool}")
        elif call.blocked:
            quote = quote_failed("a Guardrail blocked the call")
        elif call.error:
            quote = quote_failed(f"the tool failed: {call.error}")
        else:
            quote = quote_of(call.result)
        save_quote(run, quote)
        if quote.status == "failed":
            logger.warning(
                "prompt %s: the quote tool of its Interview run failed: %s.",
                prompt_id(self.harness.prompt),
                quote.reason,
            )
            self.append_note(f"The quote tool {tool} failed: {quote.reason}. The person may try again.")
            return
        logger.info(
            "prompt %s: the quote tool of its Interview run said %s.", prompt_id(self.harness.prompt), quote.status
        )
        self.append_note(f"The quote tool {tool} said: {quote.status}, with {len(quote.charges)} charges.")

    def result_lines(self, run: InterviewSession, record: InterviewRecord) -> list[str]:
        """
        Return what a run's mode adds to the reply that ends it.

        The reply starts with :func:`~smarter.apps.frontoffice.interview.steps.results.result_text`.

        :param run: The run, which is over.
        :param record: Its record.
        :returns: An order and its total, a checklist's failures, a poll's totals, an attestation's signature, and what
            the submit tool said.
        """
        lines = []
        if record.order is not None:
            lines.append(f"Your order:\n\n{order_text(record.order)}")
        if run.interview.mode == SAMInterviewMode.CHECKLIST.value:
            lines.append(failures_text(run))
        if shows_totals(run.interview, SAMInterviewShowResults.AT_END.value):
            for step_name in totals_steps(record):
                question = question_of(record, step_name)
                step = SAMInterviewSpecStep.model_construct(name=step_name, type="multipleChoice", prompt=question)
                text = poll_totals_text(run.interview, step, run)
                if text:
                    lines.append(text)
        if record.signature is not None:
            lines.append(f"Signed by {record.signature.name}.")
        submission = record.submission
        if submission is not None:
            message = submission_message(submission)
            if message:
                lines.append(message)
            if submission.reason:
                lines.append(f"It wasn't accepted: {submission.reason}")
        return lines


def failures_text(run: InterviewSession) -> str:
    """
    Return a checklist's report of its failures.

    :param run: The run.
    :returns: The failed checks and their notes, in Markdown, or that every check passed.
    """
    failures = failures_of(run)
    if not failures:
        return "Every check passed."
    lines = ["These checks failed:", ""]
    for failure in failures:
        lines.append(f"- {failure.check} {failure.note}")
    text = "\n".join(lines)
    return text


def totals_steps(record: InterviewRecord) -> list[str]:
    """
    Return the steps of a poll's record that have votes.

    :param record: The record.
    :returns: The names of the steps that the person picked an option of.
    """
    names = []
    for answer in record.answers:
        if answer.picks:
            names.append(answer.step)
    return names


def question_of(record: InterviewRecord, step_name: str) -> str:
    """
    Return the question of a step in a record.

    :param record: The record.
    :param step_name: The step's name.
    :returns: Its question, or empty.
    """
    for answer in record.answers:
        if answer.step == step_name:
            return answer.question
    return ""


__all__ = [
    "ALREADY_VOTED_TEXT",
    "InterviewModes",
    "SIGN_IN_TO_ATTEST_TEXT",
    "SIGN_IN_TO_TAKE_QUIZ_TEXT",
    "SUBMIT_CALL_ID",
    "SUBMIT_TOOL_MISSING_TEXT",
    "failures_text",
]
