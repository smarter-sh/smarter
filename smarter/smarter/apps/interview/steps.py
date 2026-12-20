"""
How the chat shows an Interview's steps, and reads the person's answers to them.

Each step that the chat shows is saved as a :class:`~smarter.apps.prompt.models.ContentChoice` of the run's
:class:`~smarter.apps.interview.models.InterviewSession`, and its answer as the question's
:class:`~smarter.apps.prompt.models.ContentChoiceAnswer`, as the LLM's own questions are. A chat that can display
questions (see :mod:`smarter.apps.prompt.content_choices`) answers with the options' numbers. Any other chat, e.g. the
cli, sends the person's words, which :func:`answer_from_text` reads.

The harness that runs the steps in a prompt is
:mod:`~smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interviews`.
"""

from typing import Optional

from django.db.models import Count, Sum

from smarter.apps.interview.engine import picked_options, steps_of
from smarter.apps.interview.manifest.enum import (
    SAMInterviewCondition,
    SAMInterviewMode,
    SAMInterviewShowAnswers,
    SAMInterviewStepType,
)
from smarter.apps.interview.manifest.models.interview.const import (
    DEFAULT_PASSING_SCORE,
)
from smarter.apps.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.interview.models import Interview, InterviewSession
from smarter.apps.prompt.content_choices import check_answer
from smarter.apps.prompt.contract.models import (
    PromptChatApiContentChoice,
    PromptChatApiContentChoiceAnswer,
    PromptChatApiContentChoiceKind,
    PromptChatApiContentChoiceOption,
    PromptChatApiInterviewProgress,
)
from smarter.apps.prompt.models import ContentChoice
from smarter.common.exceptions import SmarterValueError

KINDS: dict[str, PromptChatApiContentChoiceKind] = {
    SAMInterviewStepType.PAIR.value: "pair",
    SAMInterviewStepType.MULTIPLE_CHOICE.value: "multiple_choice",
    SAMInterviewStepType.RATING.value: "rating",
    SAMInterviewStepType.TEXT.value: "text",
    SAMInterviewStepType.CONTENT.value: "content",
}
"""The kind of question that shows each type of step."""

PICK_AN_OPTION_TEXT = "Please answer the question: pick one of its options."
"""What a quiz says to a message that doesn't answer the step that waits."""


def content_choice_for(step: SAMInterviewSpecStep, message_id: str) -> PromptChatApiContentChoice:
    """
    Return the question that shows a step.

    A pair's options are named Option 1 and Option 2, and show their text in full. A multiple choice's options are
    their text, and a rating's are its numbers. A content step is answered with no picks, once the person has read it.

    :param step: The step.
    :param message_id: The id of the message that shows it.
    :returns: The question, which waits for its answer.
    """
    options = []
    min_picks = 1
    max_picks = 1
    scale = None
    allow_other = False
    if step.type == SAMInterviewStepType.PAIR.value:
        for number, text in enumerate(step.options or [], start=1):
            options.append(PromptChatApiContentChoiceOption(title=f"Option {number}", content=text))
        min_picks = 0
        max_picks = len(options)
    elif step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        for text in step.options or []:
            options.append(PromptChatApiContentChoiceOption(title=text))
        max_picks = step.most_picks
        allow_other = step.allowOther
    elif step.type == SAMInterviewStepType.RATING.value:
        # a rating's options are its numbers, so that its answer is checked and saved as a choice's.
        scale = step.highest_rating
        for rating in range(1, scale + 1):
            options.append(PromptChatApiContentChoiceOption(title=str(rating)))
    elif step.type == SAMInterviewStepType.TEXT.value:
        allow_other = True
    else:
        min_picks = 0
        max_picks = 0
    choice = PromptChatApiContentChoice(
        smarter_message_id=message_id,
        kind=KINDS[step.type],
        question=step.prompt,
        options=options,
        min_picks=min_picks,
        max_picks=max_picks,
        allow_other=allow_other,
        scale=scale,
        status="waiting",
    )
    return choice


def step_as_shown(step: SAMInterviewSpecStep, row: ContentChoice) -> SAMInterviewSpecStep:
    """
    Return a step as its question showed it, so that its answer is read against what the person saw.

    A step that the LLM filled in (``generate``) showed the LLM's options, or a content's text, which its question
    holds. Any other step showed what its manifest says.

    :param step: The step, as the manifest has it.
    :param row: The question that showed it.
    :returns: The step, with the options and the text that it showed, and without ``generate``.
    """
    if not step.generate:
        return step
    options = None
    if step.type == SAMInterviewStepType.PAIR.value:
        options = []
        for option in row.options:
            options.append(option["content"])
    if step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        options = []
        for option in row.options:
            options.append(option["title"])
    shown = step.model_copy(update={"prompt": row.question, "options": options, "generate": None})
    return shown


def step_text(step: SAMInterviewSpecStep, shown: bool) -> str:
    """
    Return the text of the message that shows a step.

    :param step: The step.
    :param shown: Whether the chat displays the question's options itself. Otherwise the text lists them, numbered, or
        says how to answer.
    :returns: The text, in Markdown.
    """
    if shown:
        return step.prompt
    lines = [step.prompt, ""]
    if step.type in (SAMInterviewStepType.PAIR.value, SAMInterviewStepType.MULTIPLE_CHOICE.value):
        for number, option in enumerate(step.options or [], start=1):
            lines.append(f"{number}. {option}")
    if step.type == SAMInterviewStepType.PAIR.value:
        lines.append("")
        lines.append("Answer with the number of the one that you prefer, both or neither.")
    if step.type == SAMInterviewStepType.RATING.value:
        lines.append(f"Answer with a number from 1 to {step.highest_rating}.")
    if step.type == SAMInterviewStepType.CONTENT.value:
        lines.append("Send any message to continue.")
    text = "\n".join(lines).strip()
    return text


def answer_from_text(
    step: SAMInterviewSpecStep, message_id: str, text: str
) -> Optional[PromptChatApiContentChoiceAnswer]:
    """
    Read the answer to a step from the person's words, for a chat that doesn't send the options' numbers.

    A text step's answer is the whole message, and a content step is answered by any message. A choice is an option's
    text, whatever its case, or else its number, and a pair is also answered with ``both`` or ``neither``. A rating is
    a number.

    :param step: The step that waits.
    :param message_id: The id of the message that shows it.
    :param text: The person's message.
    :returns: The answer, or None if the message doesn't answer the step.
    """
    words = text.strip()
    if step.type == SAMInterviewStepType.TEXT.value:
        if not words:
            return None
        return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=[], other=text)
    if step.type == SAMInterviewStepType.CONTENT.value:
        return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=[])
    picks = picks_from_words(step, words.casefold())
    if picks is None:
        return None
    return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=picks)


def picks_from_words(step: SAMInterviewSpecStep, words: str) -> Optional[list[int]]:
    """
    Return the picks that a person's words name.

    :param step: A pair, multiple choice or rating step.
    :param words: The person's message, case-folded, without the whitespace around it.
    :returns: The picks, or None if the words name none.
    """
    if step.type == SAMInterviewStepType.RATING.value:
        if words.isdigit() and 1 <= int(words) <= step.highest_rating:
            return [int(words)]
        return None
    options = step.options or []
    if step.type == SAMInterviewStepType.PAIR.value:
        if words == SAMInterviewCondition.BOTH.value:
            return [1, 2]
        if words == SAMInterviewCondition.NEITHER.value:
            return []
    # an option's own text comes first, so that an option such as "3" is never read as option number 3.
    for number, option in enumerate(options, start=1):
        if option.casefold() == words:
            return [number]
    if words.isdigit() and 1 <= int(words) <= len(options):
        return [int(words)]
    return None


def check_step_answer(row: ContentChoice, answer: PromptChatApiContentChoiceAnswer) -> None:
    """
    Check that an answer fits the step that it answers.

    :param row: The step's question.
    :param answer: The answer.
    :raises SmarterValueError: If it doesn't fit, e.g. a rating out of the scale, or an empty text.
    """
    if row.kind == ContentChoice.Kinds.TEXT:
        if answer.picks or not answer.other.strip():
            raise SmarterValueError("The answer to this question is the person's own words, in other.")
        return
    if row.kind == ContentChoice.Kinds.CONTENT:
        if answer.picks or answer.other:
            raise SmarterValueError("This step asks nothing, so its answer has no picks.")
        return
    check_answer(row, answer)


def answer_summary(step: SAMInterviewSpecStep, picks: list[int], other: str) -> str:
    """
    Return the person's answer to a step, in words.

    :param step: The step.
    :param picks: The answer's picks.
    :param other: The answer of the person's own, if any.
    :returns: The answer.
    """
    if step.type == SAMInterviewStepType.RATING.value:
        return str(picks[0]) if picks else ""
    if step.type in (SAMInterviewStepType.TEXT.value, SAMInterviewStepType.CONTENT.value):
        return other
    texts = []
    if step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        texts = picked_options(step, picks)
    else:
        for number in picks:
            texts.append(f"option {number}")
    if other:
        texts.append(other)
    if not texts:
        return SAMInterviewCondition.NEITHER.value
    return ", ".join(texts)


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
    right one.

    :param run: The run, which is over.
    :returns: The text, in Markdown.
    """
    interview = run.interview
    if interview.mode == SAMInterviewMode.SURVEY.value:
        return "Thank you. That's the end of the survey."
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
        line = f"- {step.prompt} Your answer: {given}."
        if step.correct:
            line += f" The right answer: {', '.join(step.correct)}."
        if step.rubric:
            line += f" Points: {format_points(row.points or 0)} of {step.score}."
        lines.append(line)
    return lines


def progress_of(run: InterviewSession) -> PromptChatApiInterviewProgress:
    """
    Return how far a person is through a run, for the chat's progress bar.

    :param run: The run.
    :returns: The progress.
    """
    answered = ContentChoice.objects.filter(interview_session=run, answer__isnull=False).aggregate(count=Count("id"))
    deadline = run.deadline.isoformat() if run.deadline else None
    progress = PromptChatApiInterviewProgress(
        name=run.interview.name,
        mode=run.interview.mode,  # type: ignore[arg-type]
        status=run.status,  # type: ignore[arg-type]
        answered=answered["count"],
        steps=len(run.interview.steps),
        deadline=deadline,
        score=run.score,
        max_score=run.max_score,
        passed=run.passed,
    )
    return progress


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
    "KINDS",
    "PICK_AN_OPTION_TEXT",
    "answer_from_text",
    "answer_summary",
    "answers_review",
    "attempts_left",
    "check_step_answer",
    "content_choice_for",
    "feedback_text",
    "format_points",
    "picks_from_words",
    "progress_of",
    "result_text",
    "score_of",
    "step_as_shown",
    "step_text",
]
