"""
Run the parts of an Interview that its mode adds, besides a survey's and a quiz's: who may start it, what a field, a.

check or a signature must be, the confirmation of an order or a booking, a poll's totals, and the submission of the
run's record to the Interview's ``submit.tool``.

The record is sent as the arguments of a call of the tool, as though the LLM had made it, so that it takes the path
of every tool call: the arguments Guardrails screen it, the tool's charges are recorded and journaled, and the call
and its result join the thread, where the workbench shows them and the LLM reads them. The plain logic is in
:mod:`smarter.apps.interview.modes`.
"""

import json
from typing import Optional

from openai.types.chat import ChatCompletionMessage, ChatCompletionMessageToolCall
from openai.types.chat.chat_completion_message_tool_call import Function

from smarter.apps.interview.manifest.enum import (
    SAMInterviewMode,
    SAMInterviewShowResults,
    SAMInterviewStepType,
)
from smarter.apps.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.interview.models import Interview, InterviewSession
from smarter.apps.interview.modes import (
    InterviewRecord,
    InterviewRecordSubmission,
    attest_error,
    check_error,
    failures_of,
    field_error,
    has_voted,
    order_text,
    poll_totals_text,
    shows_totals,
    submission_message,
    submission_of,
)
from smarter.apps.prompt.contract.models import PromptChatApiContentChoiceAnswer
from smarter.apps.prompt.models import Prompt
from smarter.apps.prompt.receivers import prompt_id
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.const import (
    should_log,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interview_generation import (
    InterviewGenerationMixin,
)
from smarter.apps.provider.services.text_completion.lib.thread import (
    content_of,
    tool_call_id_of,
)
from smarter.lib import logging
from smarter.lib.logging import WaffleSwitchedLoggerWrapper
from smarter.lib.openai.messages import assistant_message_of

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)

SIGN_IN_TO_ATTEST_TEXT = "Please sign in to sign this attestation: it records who agreed to it."
"""What an attestation says to a person in an anonymous session."""

ALREADY_VOTED_TEXT = "You have voted in this poll already."
"""What a poll says to a signed-in person who voted in it before."""

SUBMIT_TOOL_MISSING_TEXT = "Smarter couldn't send it: the LLMClient has no tool named {tool}."
"""What a run says when the Interview's submit.tool isn't one of the LLMClient's tools."""

SUBMIT_CALL_ID = "smarter_interview_submit"
"""The id of the tool call that submits a run's record."""


class InterviewModesMixin(InterviewGenerationMixin):
    """
    Run the parts of an Interview that its mode adds.

    See the module's docstring.
    """

    def mode_refusal(self, interview: Interview, prompt: Prompt) -> str:
        """
        Return why a person may not start an Interview, if its mode forbids it.

        :param interview: The Interview.
        :param prompt: The chat session.
        :returns: What to tell them: an attestation needs a signed-in person, and a poll takes one vote from each.
            Empty if they may start it.
        """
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
        text = poll_totals_text(run.interview, step)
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
        function_name = self.submit_function(tool, run.interview.name)
        if function_name is None:
            logger.warning(
                "prompt %s: Interview %s names a submit tool that isn't offered.",
                prompt_id(self.prompt),
                run.interview.pk,
            )
            reason = SUBMIT_TOOL_MISSING_TEXT.format(tool=tool)
            return InterviewRecordSubmission(tool=tool, status="rejected", reason=reason)
        arguments = record.model_dump(mode="json", exclude={"submission"})
        tool_call = ChatCompletionMessageToolCall(
            id=SUBMIT_CALL_ID,
            type="function",
            function=Function(name=function_name, arguments=json.dumps(arguments)),
        )
        # the call joins the thread as the LLM's own would, so that its result answers it.
        message = ChatCompletionMessage(role="assistant", content=None, tool_calls=[tool_call])
        self.append_message(assistant_message_of(message))
        if self.serialized_tool_calls is None:
            self.serialized_tool_calls = []
        screened = self.screen_tool_call(tool_call)
        if screened is None:
            return InterviewRecordSubmission(tool=tool, status="rejected", reason="A Guardrail blocked it.")
        self.process_tool_call(screened)
        result = self.tool_result_of(SUBMIT_CALL_ID)
        submission = submission_of(tool, result)
        logger.info(
            "prompt %s: the submit tool %s the record of run %s.", prompt_id(self.prompt), submission.status, run.pk
        )
        return submission

    def submit_function(self, tool: str, instructions: str) -> Optional[str]:
        """
        Return the function name of the LLMClient's tool that a submit names.

        :param tool: The tool's name, as its users know it: a plugin's, or an MCP or extension tool's own.
        :param instructions: The text that selects the plugins, e.g. the Interview's name.
        :returns: The name that the tool is called by, or None if the LLMClient has no such tool.
        """
        if not self.resource_tools_offered:
            self.offer_resource_tools(instructions)
            self.resource_tools_offered = True
        for plugin in self.plugins or []:
            # a plugin is offered when its search terms match, which a submission's text may not do.
            is_submit_plugin = str(plugin.name) == tool
            if is_submit_plugin and plugin.function_calling_identifier not in self.available_functions:
                self.handle_plugin_selected(plugin=plugin)
        for function_name in self.available_functions:
            if function_name == tool or self.tool_display_name(function_name) == tool:
                return function_name
        return None

    def tool_result_of(self, tool_call_id: str) -> str:
        """
        Return the result of a tool call, from the thread.

        :param tool_call_id: The call's id.
        :returns: The result, as the LLM reads it, or empty if the thread has none.
        """
        for message in reversed(self.messages or []):
            if tool_call_id_of(message) != tool_call_id:
                continue
            content = content_of(message)
            if isinstance(content, str):
                return content
            return json.dumps(content)
        return ""

    def result_lines(self, run: InterviewSession, record: InterviewRecord) -> list[str]:
        """
        Return what the reply that ends a run says, besides :func:`~smarter.apps.interview.steps.result_text`.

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
                text = poll_totals_text(run.interview, step)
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
    "InterviewModesMixin",
    "SIGN_IN_TO_ATTEST_TEXT",
    "SUBMIT_CALL_ID",
    "SUBMIT_TOOL_MISSING_TEXT",
    "failures_text",
]
