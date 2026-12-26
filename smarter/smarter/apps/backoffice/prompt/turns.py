"""
Coordinate the prompts of a chat session, which may be sent by the user or by the platform itself.

Smarter sometimes sends a session's next prompt on its own initiative, e.g. when App Builder reports what its team
accomplished while the user was away. Concurrent prompts in the same session would overwrite each other's messages, so
they are coordinated as follows:

- Every prompt registers itself as running for its duration (:func:`answering`). A worker that intends to send a
  platform prompt first waits until no prompt is running (:func:`is_answering`).
- A user's prompt waits for a running platform prompt to finish, for up to :data:`MAXIMUM_WAIT_SECONDS`.

The user message of a platform prompt identifies its source in the ``smarter_source`` field. The chat does not display
the message, because the user did not write it.

The state is stored in Redis with an expiry, so that a process that terminates abnormally does not block the session
indefinitely.
"""

import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from cache_results import lazy_cache

from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import SmarterDictType

from .signals import platform_turn_changed

KEY_PREFIX = "smarter.prompt.turn"
"""The prefix of all Redis keys that store the state of a session's prompts."""

RUNNING_SECONDS = 20 * 60
"""The expiry, in seconds, of the Redis keys that mark a prompt as running.

It limits how long a session remains blocked if the prompt's process terminates without removing them.
"""

COUNT_SECONDS = 60 * 60 * 24
"""The expiry, in seconds, of a session's count of platform prompts.

Each platform prompt renews it.
"""

MAXIMUM_WAIT_SECONDS = 90
"""The maximum time, in seconds, that a user's prompt waits for a platform prompt to finish.

The user's prompt then proceeds regardless.
"""

POLL_SECONDS = 1
"""The interval, in seconds, between checks while a user's prompt waits."""

_source: ContextVar[str] = ContextVar("smarter_prompt_source", default="")


def running_key(session_id: int) -> str:
    """
    Return the Redis key that marks a session as having a running prompt.

    :param session_id: The id of the session's Prompt.
    :returns: The key.
    """
    return f"{KEY_PREFIX}.{session_id}.running"


def platform_key(session_id: int) -> str:
    """
    Return the Redis key that marks a session as having a running platform prompt.

    :param session_id: The id of the session's Prompt.
    :returns: The key.
    """
    return f"{KEY_PREFIX}.{session_id}.platform"


def count_key(session_id: int) -> str:
    """
    Return the Redis key of the number of platform prompts that have finished in a session.

    :param session_id: The id of the session's Prompt.
    :returns: The key.
    """
    return f"{KEY_PREFIX}.{session_id}.count"


def current_source() -> str:
    """
    Return the source of the prompt that is running in the current context.

    :returns: The source, e.g. ``team``, or an empty string for a user's prompt.
    """
    return _source.get()


def is_answering(session_id: int) -> bool:
    """
    Return whether a prompt is running in a session, regardless of who sent it.

    :param session_id: The id of the session's Prompt.
    :returns: True if a prompt is running.
    """
    return lazy_cache.get(running_key(session_id)) is not None


def is_answering_platform(session_id: int) -> bool:
    """
    Return whether a platform prompt is running in a session.

    :param session_id: The id of the session's Prompt.
    :returns: True if a platform prompt is running.
    """
    return lazy_cache.get(platform_key(session_id)) is not None


def platform_turns(session_id: int) -> int:
    """
    Return the number of platform prompts that have finished in a session.

    A change in the count indicates to the session's page that it must reload the conversation.

    :param session_id: The id of the session's Prompt.
    :returns: The count, which resets to 0 after :data:`COUNT_SECONDS` without a platform prompt.
    """
    count = lazy_cache.get(count_key(session_id))
    return count if isinstance(count, int) else 0


def wait_for_platform(session_id: int) -> None:
    """
    Block until no platform prompt is running in a session, or :data:`MAXIMUM_WAIT_SECONDS` have elapsed.

    :param session_id: The id of the session's Prompt.
    """
    deadline = time.monotonic() + MAXIMUM_WAIT_SECONDS
    while is_answering_platform(session_id) and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)


@contextmanager
def answering(session_id: int, source: str = "") -> Generator[None]:
    """
    Mark a prompt as running in a session for the duration of a ``with`` block.

    A user's prompt first waits for any running platform prompt (:func:`wait_for_platform`). A platform prompt sends the
    ``platform_turn_changed`` signal when it starts and when it finishes, and increments the session's count.

    :param session_id: The id of the session's Prompt.
    :param source: The source of a platform prompt, e.g. ``team``, or an empty string for a user's prompt.
    :yields: Nothing.
    """
    if not source:
        wait_for_platform(session_id)
    # a unique id, so that a prompt removes only the keys that it set itself, and not those of a later prompt.
    turn = uuid.uuid4().hex
    keys = [running_key(session_id)]
    if source:
        keys.append(platform_key(session_id))
    for key in keys:
        lazy_cache.set(key, turn, timeout=RUNNING_SECONDS)
    if source:
        platform_turn_changed.send(sender=answering, session_id=session_id, is_answering=True)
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
        if source:
            platform_turn_changed.send(sender=answering, session_id=session_id, is_answering=False)


def is_from_platform(message: SmarterDictType) -> bool:
    """
    Return whether a message is a user message that the platform, rather than the user, wrote.

    :param message: A message of a thread.
    :returns: True if the message has the user role and identifies a source.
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
