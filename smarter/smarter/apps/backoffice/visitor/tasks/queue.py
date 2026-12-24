"""
The one place that queues the visitor app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). So this module is where to look for what
queues a task, and the one place that a test patches so that nothing reaches a real worker. Celery Beat sends
:func:`~smarter.apps.backoffice.visitor.tasks.profiles.purge_visitor_profiles` by its name.
"""

from typing import Optional

from django.db import transaction

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .memories import delete_visitor_memory, save_visitor_memory
from .profiles import count_visitor_profile

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)


def queue_count_visitor_profile(visitor_id: Optional[int]) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.visitor.tasks.profiles.count_visitor_profile`, which counts a visitor's profile again.

    The feedback api calls it after each vote of a session that names a visitor. A session without one profiles
    nobody, so nothing is queued. The task is queued once the current transaction commits, so that the worker finds
    the vote.

    :param visitor_id: The id of the visitor whom the vote's chat session names, or None.
    """
    if visitor_id is None:
        logger.debug("the vote's session names no visitor: no profile to count")
        return
    transaction.on_commit(lambda: count_visitor_profile.delay(visitor_id))


def queue_save_visitor_memory(visitor_id: int, prompt_id: Optional[int], text: str, max_memories: int) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.visitor.tasks.memories.save_visitor_memory`, which saves a fact about a visitor.

    The LLM's remember tool calls it, and answers the LLM without waiting: the fact is already in the conversation's
    thread. The task is queued once the current transaction commits. The fact is never logged.

    :param visitor_id: The visitor's id.
    :param prompt_id: The id of the chat session in which they told it, or None.
    :param text: The fact.
    :param max_memories: The most facts that the LLMClient keeps for a visitor.
    """
    transaction.on_commit(lambda: save_visitor_memory.delay(visitor_id, prompt_id, text, max_memories))


def queue_delete_visitor_memory(visitor_id: int, memory_id: int) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.visitor.tasks.memories.delete_visitor_memory`, which deletes a visitor's fact.

    The LLM's forget tool calls it, and answers the LLM without waiting. The task is queued once the current
    transaction commits.

    :param visitor_id: The visitor's id.
    :param memory_id: The fact's id.
    """
    transaction.on_commit(lambda: delete_visitor_memory.delay(visitor_id, memory_id))


__all__ = ["queue_count_visitor_profile", "queue_delete_visitor_memory", "queue_save_visitor_memory"]
