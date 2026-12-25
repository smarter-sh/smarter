"""
The search of a project's whole conversation, which its chat session keeps permanently.

The LLM reads the newest part of a long conversation as it was written, and a summary of the rest (ADR-051). When it needs the person's own
words from before that, it searches for them.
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
"""The most messages that a search returns."""

EXCERPT_LENGTH = 1200
"""The most characters of a message that a search returns."""

SPOKEN_ROLES = (OpenAIMessageKeys.USER_MESSAGE_KEY, OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY)
"""The roles of the messages that the person and App Builder wrote to each other."""


class HistoryMatch(BaseModel):
    """A message of the conversation that a search found."""

    position: int = Field(description="The message's place in the conversation, counting from 1.")
    role: str = Field(description="Who wrote it: user, the person, or assistant, you.")
    text: str = Field(description="What it says, or the part around the first word that was found.")


def excerpt(text: str, words: list[str]) -> str:
    """
    Return a message's text, or the part of a long one around the first word that was found.

    :param text: The message's text.
    :param words: The words that were searched for, in lower case.
    :returns: At most :data:`EXCERPT_LENGTH` characters.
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
    Return the messages of a conversation that hold the most words of a query.

    :param thread: The conversation's messages, in order.
    :param query: The words to search for.
    :returns: At most :data:`MAXIMUM_MATCHES` messages, in the order in which they were written.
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
    # the best matches first, and of two that are equally good, the newer one.
    scored.sort(key=lambda item: (item[0], item[1].position), reverse=True)
    best = [match for _, match in scored[:MAXIMUM_MATCHES]]
    best.sort(key=lambda match: match.position)
    return best


def search_history(prompt_id: int, query: str) -> list[HistoryMatch]:
    """
    Search a project's whole conversation: see :func:`search_thread`.

    :param prompt_id: The id of the project's chat session.
    :param query: The words to search for.
    :returns: The messages that were found.
    """
    thread = load_thread(prompt_id)
    return search_thread(thread, query)


__all__ = ["EXCERPT_LENGTH", "MAXIMUM_MATCHES", "HistoryMatch", "excerpt", "search_history", "search_thread"]
