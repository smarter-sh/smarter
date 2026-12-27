"""
Recall: how App Builder retrieves what was said earlier in the conversation.

A conversation about an app can continue for weeks. In a long conversation, Smarter sends the LLM the most recent messages in full, and
a summary of the older messages (ADR-051). The summary omits details that App Builder may need later, such as a clinic's opening
hours. Smarter stores every message in the database, so App Builder can look up a detail instead of asking the user again. App Builder
does so with its ``smarter_app_search_history`` tool.

**How it works**

The LLM gives the ``smarter_app_search_history`` tool a few search terms. :func:`search_history` loads the entire conversation from
the database, and :func:`search_thread` searches the messages that the user and App Builder wrote:

1. :func:`search_thread` counts how many of the search terms each message contains.
2. :func:`search_thread` selects the messages with the highest counts, at most :data:`MAXIMUM_MATCHES`. If two messages have the same
   count, the more recent message ranks higher.
3. :func:`excerpt` shortens each long message to the part around the first search term that it contains.
4. :func:`search_thread` returns the selected messages in chronological order.

For example, App Builder needs the clinic's opening hours, which the user gave in the first message of the conversation. The search
finds the first message because it contains two of the three search terms, "clinic" and "open":

.. code-block:: python

   from smarter.lib.openai.messages import assistant_message, user_message

   thread = [
       user_message("The clinic is open from 8 to 18, and closed on Sunday."),
       assistant_message("Thank you. Who answers emergencies?"),
       user_message("The doctor on call."),
   ]
   matches = search_thread(thread, "clinic open hours")
   matches[0].position  # 1
   matches[0].text  # "The clinic is open from 8 to 18, and closed on Sunday."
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
    """
    A message that matches a search: its text, its author, and its position in the conversation.

    :func:`search_thread` creates one :class:`HistoryMatch` for each of the best matches, and the
    ``smarter_app_search_history`` tool returns them to the LLM. ``role`` is ``user`` or ``assistant``. ``text`` is an
    excerpt if the message is longer than :data:`EXCERPT_LENGTH`.

    If two messages contradict each other, the LLM compares their positions to determine which message is more recent.
    """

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
