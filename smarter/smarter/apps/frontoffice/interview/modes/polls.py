"""
A poll's votes and totals.

A signed-in person votes in a poll once on each LLMClient: :func:`has_voted` finds an earlier vote, and the harness
refuses a second one. An anonymous person votes once in each chat session, because their run is over once they have
voted.

:func:`poll_totals` counts how often each option of a step was picked, in every run of the poll, and
:func:`poll_totals_text` writes the totals in words. The poll's ``showResults`` says when the person sees them: after
their vote (the default), at the end of their run, or never (:func:`shows_totals`).
"""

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


def poll_totals(interview: Interview, step: str) -> list[tuple[str, int]]:
    """
    Return how often each option of a poll's step was picked, in every run of the poll.

    :param interview: The poll.
    :param step: The step's name.
    :returns: Each option's title and its votes, in the order of the options that the step showed last.
    """
    rows = ContentChoice.objects.filter(interview_session__interview=interview, step=step)
    latest = rows.order_by("-id").first()
    if latest is None:
        return []
    titles = []
    for option in latest.options:
        titles.append(str(option.get("title") or ""))
    votes = [0] * len(titles)
    answers = ContentChoiceAnswer.objects.filter(content_choice__in=rows)
    for answer in answers:
        for number in answer.picks:
            if 1 <= number <= len(votes):
                votes[number - 1] += 1
    totals = list(zip(titles, votes))
    return totals


def poll_totals_text(interview: Interview, step: SAMInterviewSpecStep) -> str:
    """
    Return the totals of a poll's step, in words.

    :param interview: The poll.
    :param step: The step.
    :returns: The question and each option's votes, in Markdown, or empty for a step without options.
    """
    totals = poll_totals(interview, step.name)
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
