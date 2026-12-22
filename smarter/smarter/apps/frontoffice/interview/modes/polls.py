"""
A poll's votes and totals.

A signed-in person votes in a poll once on each LLMClient: :func:`has_voted` finds an earlier vote, and the harness
refuses a second one. An anonymous person votes once in each chat session, because their run is over once they have
voted.

:func:`poll_totals` counts how often each option of a step was picked, in every run of the poll, and
:func:`poll_totals_text` writes the totals in words. The poll's ``showResults`` says when the person sees them: after
their vote (the default), at the end of their run, or never (:func:`shows_totals`).
"""

from typing import Optional

from smarter.apps.backoffice.prompt.models import ContentChoice, ContentChoiceAnswer
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewMode,
    SAMInterviewShowResults,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession


def has_voted(interview: Interview, llmclient_id: int, end_user: str) -> bool:
    """
    Return whether a signed-in person has voted in a poll already.

    An anonymous person votes once in each chat session, as their run is over once they have voted.

    :param interview: The poll.
    :param llmclient_id: The id of the LLMClient that holds it.
    :param end_user: The hash of the session's user, or empty for an anonymous session.
    :returns: True if the user finished a run of it on the LLMClient.
    """
    if not end_user:
        return False
    voted = InterviewSession.objects.filter(
        interview=interview,
        prompt__llmclient_id=llmclient_id,
        prompt__end_user=end_user,
        status=InterviewSession.Statuses.FINISHED,
    ).exists()
    return voted


def poll_totals(interview: Interview, step: str, run: Optional[InterviewSession] = None) -> list[tuple[str, int]]:
    """
    Return how often each option of a poll's step was picked, in every run of the poll.

    :param interview: The poll.
    :param step: The step's name.
    :param run: The prompt's own run, whose questions and votes the prompt holds in memory until the worker saves them,
        or None.
    :returns: Each option's title and its votes, in the order of the options that the step showed last.
    """
    rows = ContentChoice.objects.filter(interview_session__interview=interview, step=step)
    if run is not None and run.pk is not None:
        rows = rows.exclude(interview_session=run)
    questions = list(rows.select_related("answer").order_by("id"))
    if run is not None:
        for question in run.questions():
            if question.step == step:
                questions.append(question)
    if not questions:
        return []
    latest = questions[-1]
    titles = []
    for option in latest.options:
        titles.append(str(option.get("title") or ""))
    votes = votes_of(questions, len(titles))
    totals = list(zip(titles, votes))
    return totals


def votes_of(questions: list[ContentChoice], option_count: int) -> list[int]:
    """
    Count the votes for each option of a poll's step.

    :param questions: Every time that the step was asked, in every run.
    :param option_count: How many options the step has.
    :returns: The votes of each option, in order. A pick of an option that the step no longer has isn't counted.
    """
    votes = [0] * option_count
    for question in questions:
        # the related name of ContentChoiceAnswer.content_choice, which select_related() fetched, or the prompt set.
        answer: Optional[ContentChoiceAnswer] = getattr(question, "answer", None)
        if answer is None:
            continue
        for number in answer.picks:
            if 1 <= number <= len(votes):
                votes[number - 1] += 1
    return votes


def poll_totals_text(interview: Interview, step: SAMInterviewSpecStep, run: Optional[InterviewSession] = None) -> str:
    """
    Return the totals of a poll's step, in words.

    :param interview: The poll.
    :param step: The step.
    :param run: The prompt's own run, or None: see :func:`poll_totals`.
    :returns: The question and each option's votes, in Markdown, or empty for a step without options.
    """
    totals = poll_totals(interview, step.name, run)
    if not totals:
        return ""
    lines = [f"Votes so far, for {step.prompt}", ""]
    for title, votes in totals:
        word = "vote" if votes == 1 else "votes"
        lines.append(f"- {title}: {votes} {word}")
    text = "\n".join(lines)
    return text


def shows_totals(interview: Interview, when: str) -> bool:
    """
    Return whether a poll shows its totals at a moment.

    :param interview: The Interview.
    :param when: ``afterVote`` or ``atEnd``.
    :returns: True for a poll whose ``showResults`` is that moment.
    """
    if interview.mode != SAMInterviewMode.POLL.value:
        return False
    show_results = interview.poll_settings.get("showResults") or SAMInterviewShowResults.AFTER_VOTE.value
    return show_results == when


__all__ = ["has_voted", "poll_totals", "poll_totals_text", "shows_totals"]
