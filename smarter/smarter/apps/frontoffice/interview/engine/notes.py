"""
Write the notes that tell a prompt engineer what an Interview did, one at a time.

Smarter Chat displays each one as a Smarter message in sandbox mode, as it does the notes of tool calls, so that the
prompt engineer can follow a run from the chat window: when it started, which step it asked, what it saved as each
answer, how the LLM graded it, which rule chose the next step, and how it ended. They are never sent to an LLM.
"""

from typing import Final, Optional

from smarter_types.messages import SmarterNoteSource

from smarter.apps.frontoffice.interview.engine.outcomes import Outcome
from smarter.apps.frontoffice.interview.manifest.models.interview.const import END
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecRule,
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.steps import format_points

NOTE_SOURCE: Final[SmarterNoteSource] = "interview"
"""The ``smarter_source`` of an Interview's notes, which Smarter Chat displays in a style of their own."""


def started_note(run: InterviewSession) -> str:
    """
    Return the note that a run started.

    :param run: The run.
    :returns: The note.
    """
    interview = run.interview
    # "an attestation", "an order" and "an application", and "a survey" and the other modes.
    article = "an" if interview.mode[0] in "aeiou" else "a"
    note = f"Smarter started the Interview {interview.name}, {article} {interview.mode}: attempt {run.attempt}."
    if run.deadline is not None:
        note += f" It ends at {run.deadline.isoformat(timespec='seconds')}."
    return note


def no_attempts_note(interview: Interview) -> str:
    """
    Return the note that a quiz isn't started, because the user has used up its attempts.

    :param interview: The quiz.
    :returns: The note.
    """
    attempts = interview.quiz_settings.get("maxAttempts")
    return f"Smarter didn't start the Interview {interview.name}: this user has taken it {attempts} times."


def asked_note(step: SAMInterviewSpecStep) -> str:
    """
    Return the note that Smarter asked a step.

    :param step: The step.
    :returns: The note.
    """
    return f"Smarter asked step {step.name}, a {step.type} step."


def generated_note(step: SAMInterviewSpecStep, tools_called: list[str], tokens: int) -> str:
    """
    Return the note that the LLM filled in a step, with its ``generate``.

    :param step: The step.
    :param tools_called: The names of the tools that the LLM called first, in order.
    :param tokens: The tokens of its requests.
    :returns: The note.
    """
    note = f"The LLM filled in step {step.name} ({tokens} tokens)"
    if tools_called:
        note += f", after calling {', '.join(tools_called)}"
    note += "."
    return note


def generation_failed_note(step: SAMInterviewSpecStep, reason: str, has_fallback: bool) -> str:
    """
    Return the note that the LLM failed to fill in a step.

    :param step: The step.
    :param reason: Why it failed.
    :param has_fallback: Whether the step shows its own options, or its own text, instead of being skipped.
    :returns: The note.
    """
    note = f"The LLM failed to fill in step {step.name}: {reason}"
    if not note.endswith("."):
        note += "."
    if has_fallback:
        note += " Smarter shows the step as its manifest declares it."
    else:
        note += " Smarter skips the step."
    return note


def unanswered_note(step: SAMInterviewSpecStep, is_survey: bool) -> str:
    """
    Return the note that a message doesn't answer the step that waits.

    :param step: The step.
    :param is_survey: Whether the Interview is a survey, whose LLM replies to the message.
    :returns: The note.
    """
    if is_survey:
        return f"The message doesn't answer step {step.name}, so the LLM replies to it, and the step still waits."
    return f"The message doesn't answer step {step.name}, so Smarter asks it again."


def answered_note(step: SAMInterviewSpecStep, summary: str, outcome: Outcome) -> str:
    """
    Return the note that Smarter saved the answer to a step, and what it is worth.

    :param step: The step.
    :param summary: The answer, in words.
    :param outcome: What the answer means.
    :returns: The note.
    """
    note = f"Smarter saved the answer to step {step.name}: {summary or 'nothing to answer'}."
    if outcome.points is not None:
        verdict = "right" if outcome.correct else "wrong"
        points = format_points(outcome.points)
        score = format_points(step.score)
        note += f" It is {verdict}: {points} of {score} points."
    return note


def graded_note(step: SAMInterviewSpecStep, points: float, tokens: int) -> str:
    """
    Return the note that the LLM graded the answer to a quiz's text step against its rubric.

    :param step: The step.
    :param points: The points that the LLM gave.
    :param tokens: The tokens of the grading, which the prompt is charged with.
    :returns: The note.
    """
    given = format_points(points)
    score = format_points(step.score)
    return (
        f"The LLM graded the answer to step {step.name} against its rubric: {given} of {score} points, {tokens} tokens."
    )


def sorted_address_note(step: SAMInterviewSpecStep, found: bool, tokens: int) -> str:
    """
    Return the note that the LLM sorted the answer to an address field into its parts.

    The note leaves the address out: the workbench shows the person's answer already.

    :param step: The field.
    :param found: Whether the LLM found an address in the answer.
    :param tokens: The tokens of the sorting, which the prompt is charged with.
    :returns: The note.
    """
    if not found:
        return f"The LLM found no address in the answer to step {step.name}, {tokens} tokens."
    return f"The LLM sorted the address of step {step.name} into its parts, {tokens} tokens."


def next_step_note(step: SAMInterviewSpecStep, rule: Optional[SAMInterviewSpecRule], following: str) -> str:
    """
    Return the note that says why a step follows the one that was answered.

    :param step: The step that was answered.
    :param rule: Its rule that matched the answer, or None.
    :param following: The name of the step that follows, or ``end``.
    :returns: The note.
    """
    goes_to = "the Interview ends" if following == END else f"step {following} follows"
    if rule is None:
        if following == END:
            return f"No rule of step {step.name} matches the answer, and it is the last step, so the Interview ends."
        return f"No rule of step {step.name} matches the answer, so {goes_to}, the next one in the list."
    if rule.when is None:
        return f"Step {step.name}'s rule for every answer says that {goes_to}."
    answers = ", ".join(rule.when)
    return f"Step {step.name}'s rule for the answers {answers} says that {goes_to}."


def ended_note(run: InterviewSession, reason: str) -> str:
    """
    Return the note that a run ended, and its result.

    :param run: The run, once it is saved as over.
    :param reason: Why it ended, as a clause, e.g. that its time ran out.
    :returns: The note.
    """
    note = f"The Interview {run.interview.name} ended: {reason}."
    if run.score is not None and run.max_score is not None:
        result = "passed" if run.passed else "failed"
        note += f" Score {format_points(run.score)} of {format_points(run.max_score)}: {result}."
    return note
