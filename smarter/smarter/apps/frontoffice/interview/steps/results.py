"""
The end of a run: a quiz's feedback and score, and the message that closes the run.

A quiz may say after each step whether the answer was right (:func:`feedback_text`). At the end, :func:`score_of` adds
up the points of the scored steps that the run showed, and :func:`result_text` writes the closing message: the mode's
thanks, a quiz's score and whether it passed, and, for a quiz that shows the answers at the end, a review of each
scored answer with the right one (:func:`answers_review`, :func:`review_item`).

A quiz may limit how often a person takes it, with ``maxAttempts``: :func:`attempts_left` counts a signed-in person's
attempts on the LLMClient. An anonymous person's attempts can't be told apart, so the limit doesn't apply to them.
"""

from typing import Optional

from django.db.models import Sum

from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.apps.frontoffice.interview.engine import steps_of
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewMode,
    SAMInterviewShowAnswers,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    DEFAULT_PASSING_SCORE,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.steps.answers import answer_summary
from smarter.apps.frontoffice.interview.steps.const import CLOSING_TEXTS


def feedback_text(step: SAMInterviewSpecStep, correct: Optional[bool], points: Optional[float]) -> str:
    """
    Return what a quiz that shows the answers after each step says about an answer.

    :param step: The step.
    :param correct: Whether the answer earned all of the step's points, or None for a step that isn't scored.
    :param points: The points that it earned.
    :returns: The text, or empty for a step that isn't scored.
    """
    if correct is None:
        return ""
    if step.rubric:
        return f"That answer earned {format_points(points or 0)} of {step.score} points."
    if correct:
        return "That's right."
    right_answer = ", ".join(step.correct or [])
    return f"Not quite. The right answer is: {right_answer}."


def format_points(points: float) -> str:
    """
    Return points as a person writes them: 2 rather than 2.0.

    :param points: The points.
    :returns: The text.
    """
    if points == int(points):
        return str(int(points))
    return f"{points:.1f}"


def score_of(run: InterviewSession) -> tuple[float, float]:
    """
    Return the points that a run's answers earned, and the points of the scored steps that it showed.

    :param run: The run.
    :returns: The score, and the highest score that it could have had.
    """
    rows = ContentChoice.objects.filter(interview_session=run)
    earned = rows.aggregate(total=Sum("points"))["total"] or 0.0
    # a step that a quiz asked again, because a message didn't answer it, counts once.
    shown_steps = set(rows.values_list("step", flat=True))
    highest = 0.0
    for step in steps_of(run.interview):
        if step.name in shown_steps:
            highest += step.score
    return float(earned), highest


def result_text(run: InterviewSession) -> str:
    """
    Return the message that ends a run.

    A quiz's says the score and whether it passes, and, if the quiz shows them at the end, each scored answer and the
    right one. Every other mode's thanks the person: see :data:`~smarter.apps.frontoffice.interview.steps.const.CLOSING_TEXTS`, and what
    :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_modes.InterviewModesMixin.result_lines`
    adds.

    :param run: The run, which is over.
    :returns: The text, in Markdown.
    """
    interview = run.interview
    if interview.mode != SAMInterviewMode.QUIZ.value:
        closing = CLOSING_TEXTS.get(interview.mode, "Thank you.")
        return closing
    lines = []
    if run.status == InterviewSession.Statuses.TIMED_OUT:
        lines.append("The time for this quiz is up.")
    score = run.score or 0.0
    max_score = run.max_score or 0.0
    passing_score = interview.quiz_settings.get("passingScore", DEFAULT_PASSING_SCORE)
    lines.append(f"You scored {format_points(score)} of {format_points(max_score)} points.")
    if run.passed:
        lines.append(f"You passed: the passing score is {passing_score}%.")
    else:
        lines.append(f"You didn't pass: the passing score is {passing_score}%.")
    if interview.quiz_settings.get("showAnswers") == SAMInterviewShowAnswers.AT_END.value:
        lines.append("")
        lines.extend(answers_review(run))
    text = "\n".join(lines)
    return text


def answers_review(run: InterviewSession) -> list[str]:
    """
    Return the lines that review a quiz's scored answers, with the right ones.

    :param run: The run.
    :returns: One line for each scored step that it showed, in order.
    """
    steps = {step.name: step for step in steps_of(run.interview)}
    # the last time that each step was shown, which is the one that was answered if any was: a quiz asks a step again
    # when a message doesn't answer it.
    last_rows: dict[str, ContentChoice] = {}
    rows = ContentChoice.objects.filter(interview_session=run).select_related("answer").order_by("id")
    for row in rows:
        last_rows[row.step] = row
    lines = []
    for row in last_rows.values():
        step = steps.get(row.step)
        if step is None or not step.is_scored:
            continue
        answer_row = getattr(row, "answer", None)
        given = "no answer"
        if answer_row is not None:
            given = answer_summary(step, answer_row.picks, answer_row.other)
        notes = []
        if step.correct:
            notes.append(f"The right answer: {', '.join(step.correct)}.")
        if step.rubric:
            notes.append(f"Points: {format_points(row.points or 0)} of {step.score}.")
        item = review_item(step.prompt, given, notes)
        lines.append(item)
    return lines


def review_item(prompt: str, given: str, notes: list[str]) -> str:
    """
    Return one Markdown list item of a quiz's review: the question, the person's answer, and the notes on it.

    A question and an answer of one line each make one line, as in
    ``- What is 1 + 2? Your answer: 2. The right answer: 3.``. A question of several lines, e.g. one with a code
    block, puts the answer on a line of its own, and an answer of several lines, e.g. a function that the person
    wrote, goes in a code block, so that the chat shows it as they typed it. Markdown keeps a line in a list item
    only when it is indented, so every line after the first is indented by two spaces.

    :param prompt: The step's question.
    :param given: The person's answer, in words.
    :param notes: What to say after the answer, e.g. the right answer, or the points.
    :returns: The list item, whose lines are separated by newlines.
    """
    question = prompt.strip()
    answer = given.strip()
    note_text = " ".join(notes)
    if "\n" not in question and "\n" not in answer:
        line = f"- {question} Your answer: {answer}."
        if note_text:
            line += f" {note_text}"
        return line
    item_lines = [f"- {question}"]
    if "\n" in answer:
        # a fence of three backticks ends at the first line of three backticks, so an answer that holds such a line
        # gets a fence of four.
        fence = "```"
        if "```" in answer:
            fence = "````"
        item_lines.append("")
        item_lines.append("Your answer:")
        item_lines.append("")
        item_lines.append(fence)
        item_lines.extend(answer.split("\n"))
        item_lines.append(fence)
        if note_text:
            item_lines.append("")
            item_lines.append(note_text)
    else:
        item_lines.append("")
        answer_line = f"Your answer: {answer}."
        if note_text:
            answer_line += f" {note_text}"
        item_lines.append(answer_line)
    text_lines = "\n".join(item_lines).split("\n")
    indented = [text_lines[0]]
    for text_line in text_lines[1:]:
        if text_line:
            indented.append(f"  {text_line}")
        else:
            indented.append("")
    item = "\n".join(indented)
    return item


def attempts_left(interview: Interview, llmclient_id: int, end_user: str) -> bool:
    """
    Return whether a person may start a quiz again.

    Only a known user is counted. An anonymous person may start it in every chat session: see
    https://github.com/smarter-sh/smarter/issues/1320.

    :param interview: The Interview.
    :param llmclient_id: The id of the LLMClient that holds it.
    :param end_user: The hash of the session's user, or empty for an anonymous session.
    :returns: False if a quiz with ``maxAttempts`` was taken that often by the user.
    """
    max_attempts = interview.quiz_settings.get("maxAttempts")
    if not max_attempts or not end_user:
        return True
    taken = InterviewSession.objects.filter(
        interview=interview, prompt__llmclient_id=llmclient_id, prompt__end_user=end_user
    ).count()
    return taken < max_attempts


__all__ = [
    "feedback_text",
    "format_points",
    "score_of",
    "result_text",
    "answers_review",
    "review_item",
    "attempts_left",
]
