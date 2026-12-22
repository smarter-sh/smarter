"""
Celery tasks of the facts that an LLMClient remembers about its visitors, which its ``spec.config.memory`` turns on.

- :func:`save_visitor_memory` saves a fact that the LLM's remember tool gave it, and deletes the visitor's oldest facts
  beyond the LLMClient's ``maxMemories``.
- :func:`delete_visitor_memory` deletes a fact that the LLM's forget tool named.

:func:`~smarter.apps.backoffice.visitor.tasks.queue.queue_save_visitor_memory` and
:func:`~smarter.apps.backoffice.visitor.tasks.queue.queue_delete_visitor_memory` queue them. See
:mod:`smarter.apps.backoffice.visitor.memories`.
"""

from typing import Optional

from smarter.apps.backoffice.visitor.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.visitor.memories.storage import delete_memory, save_memory
from smarter.common.conf import smarter_settings
from smarter.workers.celery import app


@app.task(name=f"{TASK_NAME_PREFIX}.save_visitor_memory", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def save_visitor_memory(visitor_id: int, prompt_id: Optional[int], text: str, max_memories: int) -> Optional[int]:
    """
    Save a fact about a visitor: see :func:`smarter.apps.backoffice.visitor.memories.storage.save_memory`.

    :param visitor_id: The visitor's id.
    :param prompt_id: The id of the chat session in which they told it, or None.
    :param text: The fact.
    :param max_memories: The most facts that the LLMClient keeps for a visitor.
    :returns: The new fact's id, or None for a visitor who was forgotten in the meantime.
    """
    memory_id = save_memory(visitor_id, prompt_id, text, max_memories)
    return memory_id


@app.task(
    name=f"{TASK_NAME_PREFIX}.delete_visitor_memory", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def delete_visitor_memory(visitor_id: int, memory_id: int) -> bool:
    """
    Delete one of a visitor's facts: see :func:`smarter.apps.backoffice.visitor.memories.storage.delete_memory`.

    :param visitor_id: The visitor's id.
    :param memory_id: The fact's id.
    :returns: True if the visitor had the fact.
    """
    deleted = delete_memory(visitor_id, memory_id)
    return deleted


__all__ = ["delete_visitor_memory", "save_visitor_memory"]
