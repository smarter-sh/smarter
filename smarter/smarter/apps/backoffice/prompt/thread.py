"""
A chat session's thread: saved one message at a time, read from Redis, and kept in MariaDB.

A thread is the session's messages in order. Each message is saved when it is added, at its place in the thread,
its ``sequence``:

1. The request writes the message to Redis, under the session's id and the message's sequence, and raises the
   thread's length, which Redis keeps beside it.
2. The request queues :func:`~smarter.apps.backoffice.prompt.tasks.messages.save_prompt_message`, and
   smarter-worker inserts the message's :class:`~smarter.apps.backoffice.prompt.models.PromptMessage` row.

The next prompt of the session reads the thread from Redis, which the request that added each message wrote before
it returned its response, so a quick follow-up finds every message, even before smarter-worker has inserted them. When
Redis no longer has the thread, after :data:`THREAD_CACHE_TIMEOUT`, or has lost one of its messages, the thread is
read from the rows, ``ORDER BY sequence``, and written to Redis again.

A message is saved without its ``smarter_is_new`` mark, which says only whether the prompt that returns it added it.
"""

from typing import Optional, Sequence, cast

from cache_results import lazy_cache
from smarter_types.messages import SmarterThreadMessage

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.enum import OpenAIMessageKeys

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

THREAD_CACHE_TIMEOUT = 60 * 60 * 24
"""How long Redis keeps a thread after its last message was saved, in seconds: one day."""

THREAD_CACHE_KEY_PREFIX = "smarter.prompt.thread"
"""The start of every Redis key of a thread."""


def length_cache_key(prompt_id: int) -> str:
    """
    Return the Redis key of a thread's length.

    :param prompt_id: The session's Prompt id.
    :returns: The key, ``smarter.prompt.thread.<prompt id>.length``.
    """
    return f"{THREAD_CACHE_KEY_PREFIX}.{prompt_id}.length"


def message_cache_key(prompt_id: int, sequence: int) -> str:
    """
    Return the Redis key of one message of a thread.

    :param prompt_id: The session's Prompt id.
    :param sequence: The message's place in the thread, counting from 0.
    :returns: The key, ``smarter.prompt.thread.<prompt id>.<sequence>``.
    """
    return f"{THREAD_CACHE_KEY_PREFIX}.{prompt_id}.{sequence}"


def stored_message(message: SmarterThreadMessage) -> SmarterThreadMessage:
    """
    Return a message as the thread saves it: a copy, without its ``smarter_is_new`` mark.

    :param message: A message of the thread.
    :returns: The copy.
    """
    copy = dict(message)
    copy.pop(OpenAIMessageKeys.SMARTER_IS_NEW_KEY, None)
    stored = cast(SmarterThreadMessage, copy)
    return stored


def role_of_stored(message: SmarterThreadMessage) -> str:
    """
    Return a message's role, or an empty string when it has none.

    :param message: A message of the thread.
    :returns: The role, e.g. ``user``.
    """
    role = message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY)
    if isinstance(role, str):
        return role
    return ""


def cached_thread(prompt_id: int) -> Optional[list[SmarterThreadMessage]]:
    """
    Return a thread from Redis, or None when Redis doesn't have all of it.

    :param prompt_id: The session's Prompt id.
    :returns: The messages in order, or None.
    """
    length = lazy_cache.get(length_cache_key(prompt_id))
    if not isinstance(length, int):
        return None
    keys = [message_cache_key(prompt_id, sequence) for sequence in range(length)]
    found = lazy_cache.get_many(keys)
    thread: list[SmarterThreadMessage] = []
    for key in keys:
        message = found.get(key)
        if not isinstance(message, dict):
            logger.debug("Redis has lost message %s of prompt %s's thread", key, prompt_id)
            return None
        thread.append(cast(SmarterThreadMessage, message))
    return thread


def cache_thread(prompt_id: int, thread: list[SmarterThreadMessage]) -> None:
    """
    Write a whole thread to Redis, as it was read from its rows.

    :param prompt_id: The session's Prompt id.
    :param thread: The messages in order.
    """
    values = {}
    for sequence, message in enumerate(thread):
        values[message_cache_key(prompt_id, sequence)] = message
    lazy_cache.set_many(values, timeout=THREAD_CACHE_TIMEOUT)
    lazy_cache.set(length_cache_key(prompt_id), len(thread), timeout=THREAD_CACHE_TIMEOUT)


def stored_thread_rows(prompt_id: int) -> list[SmarterThreadMessage]:
    """
    Return a thread from its PromptMessage rows, in order.

    :param prompt_id: The session's Prompt id.
    :returns: The messages in order, or an empty list.
    """
    # imported here: the models module imports the prompt app's receivers, which import this module.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.prompt.models import PromptMessage

    rows = PromptMessage.objects.filter(prompt_id=prompt_id).order_by("sequence")
    thread: list[SmarterThreadMessage] = []
    for row in rows:
        thread.append(row.message)
    return thread


def load_thread(prompt_id: int) -> list[SmarterThreadMessage]:
    """
    Return a session's thread: from Redis, or else from its rows, which are then written to Redis.

    :param prompt_id: The session's Prompt id.
    :returns: The messages in order, or an empty list for a session that has none.
    """
    thread = cached_thread(prompt_id)
    if thread is not None:
        return thread
    thread = stored_thread_rows(prompt_id)
    if thread:
        cache_thread(prompt_id, thread)
    return thread


def save_message(prompt_id: int, sequence: int, message: SmarterThreadMessage) -> None:
    """
    Save one message of a thread: write it to Redis now, and queue its row for smarter-worker.

    :param prompt_id: The session's Prompt id.
    :param sequence: The message's place in the thread, counting from 0.
    :param message: The message.
    """
    # imported here: the queue module imports the tasks, which import the models.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.prompt.tasks.queue import queue_save_prompt_message

    stored = stored_message(message)
    lazy_cache.set(message_cache_key(prompt_id, sequence), stored, timeout=THREAD_CACHE_TIMEOUT)
    length_key = length_cache_key(prompt_id)
    length = lazy_cache.get(length_key)
    if not isinstance(length, int):
        length = 0
    new_length = max(length, sequence + 1)
    lazy_cache.set(length_key, new_length, timeout=THREAD_CACHE_TIMEOUT)
    queue_save_prompt_message(prompt_id, sequence, stored)


def save_changes(
    prompt_id: int, saved: Sequence[SmarterThreadMessage], thread: Sequence[SmarterThreadMessage]
) -> list[SmarterThreadMessage]:
    """
    Save each message of a thread that is new or has changed since the thread was last saved.

    A prompt calls this each time it adds a message, so each call usually saves that one message. A message that a
    step changed in place, e.g. a user message that an input guardrail redacted, is saved again at its sequence.

    :param prompt_id: The session's Prompt id.
    :param saved: The messages as they were last saved, without their ``smarter_is_new`` marks.
    :param thread: The thread now.
    :returns: The thread as it is now saved, to pass as ``saved`` next time.
    """
    now_saved: list[SmarterThreadMessage] = []
    for sequence, message in enumerate(thread):
        stored = stored_message(message)
        now_saved.append(stored)
        unchanged = sequence < len(saved) and saved[sequence] == stored
        if unchanged:
            continue
        save_message(prompt_id, sequence, stored)
    if len(thread) < len(saved):
        logger.warning(
            "prompt %s's thread has %s messages, fewer than the %s saved",
            prompt_id,
            len(thread),
            len(saved),
        )
    return now_saved
