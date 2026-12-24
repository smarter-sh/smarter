"""
Saving and deleting a visitor's facts, which the worker does for the LLM's memory tools.

The memory tools answer the LLM at once, and queue the change (:mod:`smarter.apps.backoffice.visitor.tasks.queue`), so that
a prompt never waits for a database insert. A fact that the LLM saved in a prompt is already in that conversation's
thread, so the LLM has it before the worker does.

:func:`save_memory` keeps at most the LLMClient's ``maxMemories`` facts for each visitor, the newest, and deletes the
rest, so that the facts the LLM reads in a prompt are all the facts there are. Neither function logs a fact: it is
personal data.
"""

from typing import Optional

from django.db import transaction

from smarter.apps.backoffice.visitor.models import Visitor, VisitorMemory
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def save_memory(visitor_id: int, prompt_id: Optional[int], text: str, max_memories: int) -> Optional[int]:
    """
    Save a fact about a visitor, and delete their oldest facts beyond the most that the LLMClient keeps.

    :param visitor_id: The visitor's id.
    :param prompt_id: The id of the chat session in which they told it, or None.
    :param text: The fact.
    :param max_memories: The most facts to keep: the LLMClient's ``spec.config.memory.maxMemories``.
    :returns: The new fact's id, or None for a visitor who was forgotten in the meantime.
    """
    with transaction.atomic():
        visitor = Visitor.objects.select_for_update().filter(pk=visitor_id).first()
        if visitor is None:
            logger.info("visitor %s was forgotten before a fact about them was saved", visitor_id)
            return None
        memory = VisitorMemory.objects.create(visitor=visitor, prompt_id=prompt_id, text=text)
        newest = VisitorMemory.objects.filter(visitor=visitor).order_by("-created_at", "-pk")
        kept_ids = list(newest.values_list("pk", flat=True)[:max_memories])
        older = VisitorMemory.objects.filter(visitor=visitor).exclude(pk__in=kept_ids)
        deleted, _ = older.delete()
    logger.info("visitor %s: saved fact %s, deleted %s older ones", visitor_id, memory.pk, deleted)
    return memory.pk


def delete_memory(visitor_id: int, memory_id: int) -> bool:
    """
    Delete one of a visitor's facts.

    :param visitor_id: The visitor's id. A fact of another visitor is never deleted, whatever its id.
    :param memory_id: The fact's id.
    :returns: True if the visitor had the fact.
    """
    deleted, _ = VisitorMemory.objects.filter(visitor_id=visitor_id, pk=memory_id).delete()
    logger.info("visitor %s: deleted fact %s: %s", visitor_id, memory_id, bool(deleted))
    return bool(deleted)


__all__ = ["delete_memory", "save_memory"]
