"""
Full-text search of a project's conversation, which its chat session retains permanently.

In a long conversation, the LLM receives only the most recent messages verbatim, and a summary of the older ones
(ADR-051). It uses this search to retrieve the exact wording of earlier messages.
"""

from typing import cast

from pydantic import BaseModel, Field

from smarter.apps.backoffice.prompt.thread import load_thread
from smarter.apps.backoffice.prompt.turns import is_from_platform
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
)
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text
from smarter.lib.typing import SmarterDictType

MAXIMUM_MATCHES = 8
"""The maximum number of messages that a search returns."""

EXCERPT_LENGTH = 1200
"""The maximum number of characters that a search returns from each message."""

SPOKEN_ROLES = (OpenAIMessageKeys.USER_MESSAGE_KEY, OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY)
"""The roles of the messages to search: those of the user and of App Builder, but not system or tool messages."""


class HistoryMatch(BaseModel):
    """A message that matches a search."""

    position: int = Field(description="The message's place in the conversation, counting from 1.")
    role: str = Field(description="Who wrote it: user, the person, or assistant, you.")
    text: str = Field(description="What it says, or the part around the first word that was found.")


def excerpt(text: str, words: list[str]) -> str:
    """
    Return a message's text, or an excerpt of it if it is long.

    :param text: The message's text.
    :param words: The search terms, in lower case.
    :returns: At most :data:`EXCERPT_LENGTH` characters, including the first occurrence of a search term.
    """
    if len(text) <= EXCERPT_LENGTH:
        return text
    lowered = text.lower()
    places = []
    for word in words:
        place = lowered.find(word)
        if place >= 0:
            places.append(place)
    first = min(places, default=0)
    start = max(0, first - EXCERPT_LENGTH // 4)
    end = start + EXCERPT_LENGTH
    return text[start:end]


def search_thread(thread: list[SmarterThreadMessage], query: str) -> list[HistoryMatch]:
    """
    Find the messages that contain the most words of a query.

    Messages are ranked by the number of query words that they contain and, where that is equal, by recency. The search
    is case-insensitive. Messages that the platform sent in the user's role are excluded.

    :param thread: The conversation's messages, in chronological order.
    :param query: The words to search for.
    :returns: The best matches, at most :data:`MAXIMUM_MATCHES`, in chronological order.
    """
    words = query.lower().split()
    scored = []
    for index, message in enumerate(thread):
        role = role_of(message)
        if role not in SPOKEN_ROLES or is_from_platform(cast(SmarterDictType, message)):
            continue
        text = content_text(content_of(message))
        lowered = text.lower()
        score = sum(1 for word in words if word in lowered)
        if score == 0:
            continue
        match = HistoryMatch(position=index + 1, role=str(role), text=excerpt(text, words))
        scored.append((score, match))
    # sort by score, then by recency, both in descending order.
    scored.sort(key=lambda item: (item[0], item[1].position), reverse=True)
    best = [match for _, match in scored[:MAXIMUM_MATCHES]]
    best.sort(key=lambda match: match.position)
    return best


def search_history(prompt_id: int, query: str) -> list[HistoryMatch]:
    """
    Search a project's entire conversation, as described in :func:`search_thread`.

    :param prompt_id: The id of the project's chat session.
    :param query: The words to search for.
    :returns: The best matches, in chronological order.
    """
    thread = load_thread(prompt_id)
    return search_thread(thread, query)


__all__ = ["EXCERPT_LENGTH", "MAXIMUM_MATCHES", "HistoryMatch", "excerpt", "search_history", "search_thread"]
