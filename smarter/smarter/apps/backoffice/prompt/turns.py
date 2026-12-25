"""
Whose turn it is in a chat session: whether a prompt of it runs now, and whether the platform sent it.

Smarter itself may send a session's next prompt, e.g. App Builder's, to report what its team did while the person was
away. Two prompts at once would write over each other's messages, so:

- every prompt says that it runs, for its length (:func:`answering`), and a worker that wants to send one waits until none
  does (:func:`is_answering`);
- a person's prompt waits, for a while, until one that the platform sent has ended.

The message of a prompt that the platform sent names its source in ``smarter_source``. The chat doesn't show it, because the
person didn't write it. The states are in Redis, and expire if their process dies.
"""

import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from cache_results import lazy_cache

from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import SmarterDictType

KEY_PREFIX = "smarter.prompt.turn"
"""The start of every Redis key of a session's turns."""

RUNNING_SECONDS = 20 * 60
"""How long a prompt counts as running if its process dies before it ends."""

COUNT_SECONDS = 60 * 60 * 24
"""How long the count of the platform's prompts is kept."""

MAXIMUM_WAIT_SECONDS = 90
"""How long a person's prompt waits for one that the platform sent."""

POLL_SECONDS = 1
"""How often it looks."""

_source: ContextVar[str] = ContextVar("smarter_prompt_source", default="")


def running_key(session_id: int) -> str:
    """
    Return the Redis key of the prompt that runs in a session.

    :param session_id: The session's Prompt id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}.{session_id}.running"


def platform_key(session_id: int) -> str:
    """
    Return the Redis key of the prompt that the platform sent in a session, and that runs.

    :param session_id: The session's Prompt id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}.{session_id}.platform"


def count_key(session_id: int) -> str:
    """
    Return the Redis key of how many prompts of the platform's have ended in a session.

    :param session_id: The session's Prompt id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}.{session_id}.count"


def current_source() -> str:
    """
    Return what sent the prompt that runs in this context.

    :returns: The source, e.g. ``team``, or empty for a person's prompt.
    """
    return _source.get()


def is_answering(session_id: int) -> bool:
    """
    Return whether a prompt of a session runs now, whoever sent it.

    :param session_id: The session's Prompt id.
    :returns: True if one does.
    """
    return lazy_cache.get(running_key(session_id)) is not None


def is_answering_platform(session_id: int) -> bool:
    """
    Return whether a prompt that the platform sent runs now in a session.

    :param session_id: The session's Prompt id.
    :returns: True if one does.
    """
    return lazy_cache.get(platform_key(session_id)) is not None


def platform_turns(session_id: int) -> int:
    """
    Return how many prompts of the platform's have ended in a session, by which its page knows to read it again.

    :param session_id: The session's Prompt id.
    :returns: The count, which starts again from 0 after a day without one.
    """
    count = lazy_cache.get(count_key(session_id))
    return count if isinstance(count, int) else 0


def wait_for_platform(session_id: int) -> None:
    """
    Wait until no prompt of the platform's runs in a session, for :data:`MAXIMUM_WAIT_SECONDS` at most.

    :param session_id: The session's Prompt id.
    """
    deadline = time.monotonic() + MAXIMUM_WAIT_SECONDS
    while is_answering_platform(session_id) and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)


@contextmanager
def answering(session_id: int, source: str = "") -> Generator[None]:
    """
    Say that a prompt of a session runs, for the length of the block.

    :param session_id: The session's Prompt id.
    :param source: What sent it, e.g. ``team``, or empty for a person's, which first waits for the platform's.
    :yields: Nothing.
    """
    if not source:
        wait_for_platform(session_id)
    # a random id, so that a prompt that ends doesn't end another's turn.
    turn = uuid.uuid4().hex
    keys = [running_key(session_id)]
    if source:
        keys.append(platform_key(session_id))
    for key in keys:
        lazy_cache.set(key, turn, timeout=RUNNING_SECONDS)
    token = _source.set(source)
    try:
        yield
    finally:
        _source.reset(token)
        if source:
            lazy_cache.set(count_key(session_id), platform_turns(session_id) + 1, timeout=COUNT_SECONDS)
        for key in keys:
            if lazy_cache.get(key) == turn:
                lazy_cache.delete(key)


def is_from_platform(message: SmarterDictType) -> bool:
    """
    Return whether a user message was sent by the platform, so that no person wrote it.

    :param message: A message of a thread.
    :returns: True if it names a source.
    """
    is_user = message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.USER_MESSAGE_KEY
    return is_user and bool(message.get(OpenAIMessageKeys.SMARTER_SOURCE_KEY))


__all__ = [
    "answering",
    "current_source",
    "is_answering",
    "is_answering_platform",
    "is_from_platform",
    "platform_turns",
]
