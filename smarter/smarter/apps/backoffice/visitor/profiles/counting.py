"""
Counting a visitor's profile again from their votes, and saving it in place of the old one.

:func:`count_profile` is what the worker runs after each of a visitor's votes
(:func:`smarter.apps.backoffice.visitor.tasks.profiles.count_visitor_profile`). It recounts from scratch rather than adding the new
vote: it reads the visitor's latest :data:`MAXIMUM_VOTES` votes across all their sessions, finds each voted answer in
its session's thread, feeds it to a :class:`~smarter.apps.backoffice.visitor.profiles.counter.ProfileCounter`, and replaces the
visitor's preferences with the result in one transaction.

Recounting keeps the profile true to the votes as they are now: a vote changed from like to dislike, or withdrawn,
counts as it stands; old votes beyond the limit fall away as tastes change; and a vote on an answer that is gone from
its thread counts for nothing. It costs little, because each piece of content is analyzed once, and later counts reuse
its dossier.
"""

from django.db import transaction

from smarter.apps.backoffice.prompt.models import Feedback
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    message_id_of,
)
from smarter.apps.backoffice.visitor.models import Visitor, VisitorPreference
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.messages import content_text

from .counter import ProfileCounter
from .threads import latest_threads

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


MAXIMUM_VOTES = 200
"""The most recent votes of a visitor that their profile counts: a taste changes, and old votes cost time."""


def count_profile(visitor: Visitor) -> int:
    """
    Count a visitor's profile again, from their latest votes, and replace the profile with it.

    :param visitor: The visitor.
    :returns: How many traits' values the profile has.
    """
    votes = list(
        Feedback.objects.filter(prompt__visitor=visitor)
        .select_related("prompt")
        .order_by("-updated_at")[:MAXIMUM_VOTES]
    )
    prompt_ids = {vote.prompt_id for vote in votes}  # type: ignore[attr-defined]
    threads = latest_threads(prompt_ids)
    counter = ProfileCounter(visitor)
    for vote in votes:
        messages = threads.get(vote.prompt_id, [])  # type: ignore[attr-defined]
        # a vote of no opinion says nothing about what the visitor likes, so it moves no preference.
        if vote.vote == Feedback.Votes.NEUTRAL:
            continue
        liked = vote.vote == Feedback.Votes.LIKE
        answer = None
        for message in messages:
            if message_id_of(message) == vote.message_id:
                answer = message
                break
        if answer is None:
            continue
        text = content_text(content_of(answer))
        counter.count_content(vote.prompt, text, liked)
        counter.count_tool_calls(vote.prompt, messages, vote.message_id, liked)
    rows = counter.preferences()
    with transaction.atomic():
        VisitorPreference.objects.filter(visitor=visitor).delete()
        VisitorPreference.objects.bulk_create(rows)
    logger.info("visitor %s: counted %s votes into %s preferences", visitor.pk, len(votes), len(rows))
    return len(rows)


__all__ = [
    "MAXIMUM_VOTES",
    "count_profile",
]
