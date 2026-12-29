# pylint: disable=W0613,C0115,R0913
"""
Celery tasks that record and purge the prompt history.

Writing the history in a worker means that a person's answer never waits for the database. Each task is queued by a
function of :mod:`smarter.apps.backoffice.prompt.tasks.queue`, never with ``.delay()`` (ADR-030, rule 10), or sent by
Celery Beat:

- :func:`save_prompt_message` saves one message of a chat session's thread.
- :func:`create_prompt_tool_call_history` records a tool call, and :func:`create_prompt_plugin_usage` a use of a plugin.
- :func:`purge_prompt_history` deletes the history that is older than ``smarter_settings.prompt_history_max_age`` days.
  Celery Beat runs it daily.
- :func:`aggregate_prompt_history` is a placeholder, which does nothing.
"""

import datetime
from typing import Optional, cast

from cache_results import lazy_cache
from django.db import DataError
from django.db.models import Max, QuerySet
from django.utils import timezone
from smarter_types.messages import SmarterThreadMessage

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.prompt.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    Feedback,
    Prompt,
    PromptMessage,
    PromptPluginUsage,
    PromptToolCall,
)
from smarter.apps.backoffice.prompt.thread import message_cache_key, role_of_stored
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.workers.celery import app


def should_log(level):
    """
    Return whether the tasks' DEBUG and INFO messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if the ``TASK_LOGGING`` or ``PROMPT_LOGGING`` waffle switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.TASK_LOGGING) or waffle.switch_is_active(
        waffle.SmarterWaffleSwitches.PROMPT_LOGGING
    )


logger = logging.getSmarterLogger(__name__, condition_func=should_log)
logger_level = logger.getEffectiveLevel()

NOT_RETRYABLE = (DataError,)
"""The errors that fail the same way on every retry, e.g. a value too long for its column."""

PROMPT_HISTORY_PURGE_BATCH_SIZE = 1000
"""The most rows that :func:`purge_prompt_history` deletes from a table in one statement."""


@app.task(
    name=f"{TASK_NAME_PREFIX}.save_prompt_message",
    autoretry_for=(Exception,),
    dont_autoretry_for=NOT_RETRYABLE,
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def save_prompt_message(prompt_id: int, sequence: int, message: SmarterThreadMessage) -> None:
    """
    Celery task: insert, or update, the PromptMessage row of one message of a chat session's thread.

    The request that added the message wrote it to Redis, and queued this task with it. A message that changed
    after it was added, e.g. a user message that an input guardrail redacted, is queued again, and the two tasks may
    run in either order, so the task saves the message that Redis holds now, which is the newest, and the message it
    was queued with only when Redis no longer has one. See :mod:`smarter.apps.backoffice.prompt.thread`.

    Logs an error and saves nothing if the Prompt does not exist.

    :param prompt_id: The id of the Prompt, the chat session.
    :param sequence: The message's place in the thread, counting from 0.
    :param message: The message, as it was when the task was queued.
    """
    current = lazy_cache.get(message_cache_key(prompt_id, sequence))
    if isinstance(current, dict):
        message = cast(SmarterThreadMessage, current)
    if not Prompt.objects.filter(id=prompt_id).exists():
        logger.error("prompt_id: %s does not exist", prompt_id)
        return
    PromptMessage.objects.update_or_create(
        prompt_id=prompt_id,
        sequence=sequence,
        defaults={"role": role_of_stored(message), "message": message},
    )


@app.task(
    name=f"{TASK_NAME_PREFIX}.aggregate_prompt_history",
    autoretry_for=(Exception,),
    dont_autoretry_for=NOT_RETRYABLE,
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def aggregate_prompt_history():
    """
    Summarize the prompt history into aggregate records.

    It is a placeholder: it logs that it was called, and does nothing else.
    """
    logger.debug("called")


@app.task(
    name=f"{TASK_NAME_PREFIX}.create_prompt_tool_call_history",
    autoretry_for=(Exception,),
    dont_autoretry_for=NOT_RETRYABLE,
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def create_prompt_tool_call_history(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    prompt_id,
    plugin_meta_id,
    function_name,
    function_args,
    request,
    response,
    message_id="",
    resource_locator="",
    output="",
):
    """
    Celery task: save a PromptToolCall row for a tool call made during a prompt.

    :param prompt_id: The id of the Prompt.
    :param plugin_meta_id: The id of the called plugin's PluginMeta, or None for a tool that is not a plugin.
    :param function_name: The called function's name.
    :param function_args: The function's arguments.
    :param request: The tool call's request.
    :param response: The LLM's response, which made the tool call.
    :param message_id: The id of the LLM's message that made the call.
    :param resource_locator: The record locator of the resource that answered it, e.g. a plugin or an MCPClient.
    :param output: What the tool returned.
    :raises SmarterValueError: when the Prompt, or a given PluginMeta, does not exist.
    """
    logger.debug("called")
    prompt = None
    plugin_meta = None

    try:
        prompt = Prompt.objects.get(id=prompt_id)
    except Prompt.DoesNotExist as e:
        raise SmarterValueError(f"Prompt with id {prompt_id} does not exist") from e

    try:
        if plugin_meta_id:
            plugin_meta = PluginMeta.objects.get(id=plugin_meta_id)
    except PluginMeta.DoesNotExist as e:
        raise SmarterValueError(f"PluginMeta with id {plugin_meta_id} does not exist") from e

    PromptToolCall.objects.create(
        prompt=prompt,
        plugin=plugin_meta,
        function_name=function_name,
        function_args=function_args,
        request=request,
        response=response,
        message_id=message_id,
        resource_locator=resource_locator,
        output=output,
    )


@app.task(
    name=f"{TASK_NAME_PREFIX}.create_prompt_plugin_usage",
    autoretry_for=(Exception,),
    dont_autoretry_for=NOT_RETRYABLE,
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def create_prompt_plugin_usage(*args, **kwargs):
    """
    Celery task: save a PromptPluginUsage row for a use of a plugin during a prompt.

    :param args: Unused.
    :param kwargs: ``prompt_id``, the id of the Prompt; ``plugin_id``, the id of the plugin's PluginMeta; and
        ``input_text``, what the plugin was called with. All three are required.
    :raises SmarterValueError: If one of them is missing, or the Prompt or the PluginMeta does not exist.
    """
    prompt_id = kwargs.get("prompt_id", None)
    plugin_id = kwargs.get("plugin_id", None)

    logger.debug(
        "prompt_id=%s, plugin_id=%s",
        prompt_id,
        plugin_id,
    )
    if prompt_id is None:
        raise SmarterValueError("prompt_id is required")

    if plugin_id is None:
        raise SmarterValueError("plugin_id is required")

    input_text = kwargs.get("input_text", None)
    if input_text is None:
        raise SmarterValueError("input_text is required")
    try:
        prompt = Prompt.objects.get(id=prompt_id)
    except Prompt.DoesNotExist as e:
        raise SmarterValueError(f"Prompt with id {prompt_id} does not exist") from e

    try:
        plugin_meta = PluginMeta.objects.get(id=plugin_id)
    except PluginMeta.DoesNotExist as e:
        raise SmarterValueError(f"PluginMeta with id {plugin_id} does not exist") from e

    PromptPluginUsage.objects.create(
        prompt=prompt,
        plugin=plugin_meta,
        input_text=input_text,
    )


def delete_in_batches(queryset: QuerySet) -> int:
    """
    Delete the rows of a queryset in batches of :data:`PROMPT_HISTORY_PURGE_BATCH_SIZE`.

    A large table isn't locked in one long delete, e.g. on the first purge of a platform that has kept its prompt
    history for years.

    :param queryset: The rows to delete.
    :returns: The number of rows deleted, including those deleted by a cascade.
    """
    model = queryset.model
    ordered = queryset.order_by("pk")
    ids = ordered.values_list("pk", flat=True)
    deleted = 0
    while True:
        batch = list(ids[:PROMPT_HISTORY_PURGE_BATCH_SIZE])
        if not batch:
            break
        rows = model.objects.filter(pk__in=batch)
        batch_deleted, _ = rows.delete()
        deleted += batch_deleted
    return deleted


@app.task(name=f"{TASK_NAME_PREFIX}.purge_prompt_history", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def purge_prompt_history(days: Optional[int] = None) -> dict[str, int]:
    """
    Delete the prompt history that is older than a number of days.

    Celery Beat runs it daily.

    It deletes, in this order:

    1. The thread of each session whose newest message is older. A thread is deleted whole, so a session that is still
       in use never starts in the middle.
    2. The PromptToolCall, PromptPluginUsage, Feedback and ContentChoice rows that are older, with the questions'
       answers.
    3. The Prompts, i.e. the chat sessions, that are older and have none of these rows left. Each is deleted with
       :meth:`Prompt.delete`, which clears its cached lookup, and its OrchestrationSteps are deleted with it.

    A session that is :attr:`Prompt.is_permanent` is left alone, with all of its rows.

    :param days: The number of days of prompt history to keep. Defaults to ``smarter_settings.prompt_history_max_age``.
    :returns: The number of rows deleted, by model name.
    """
    if days is None:
        days = smarter_settings.prompt_history_max_age
    cutoff = timezone.now() - datetime.timedelta(days=days)

    deleted: dict[str, int] = {}
    # a thread is deleted whole, once its newest message is older than the cutoff: deleting its older messages
    # alone would leave a session that is still in use with a thread that starts in the middle.
    temporary_sessions = Prompt.objects.filter(is_permanent=False)
    sessions = temporary_sessions.annotate(newest_message=Max("promptmessage__created_at"))
    expired_sessions = sessions.filter(newest_message__lt=cutoff)
    expired_messages = PromptMessage.objects.filter(prompt__in=expired_sessions.values("pk"))
    deleted[PromptMessage.__name__] = delete_in_batches(expired_messages)
    for model in (PromptToolCall, PromptPluginUsage, Feedback, ContentChoice):
        expired_rows = model.objects.filter(created_at__lt=cutoff, prompt__is_permanent=False)
        deleted[model.__name__] = delete_in_batches(expired_rows)

    idle_prompts = temporary_sessions.filter(
        created_at__lt=cutoff,
        promptmessage__isnull=True,
        prompttoolcall__isnull=True,
        promptpluginusage__isnull=True,
        feedback__isnull=True,
        contentchoice__isnull=True,
    )
    deleted_prompts = 0
    for prompt in idle_prompts.iterator():
        prompt.delete()
        deleted_prompts += 1
    deleted[Prompt.__name__] = deleted_prompts

    logger.info(
        "deleted the prompt history older than %s days: %s",
        days,
        deleted,
    )
    return deleted


__all__ = [
    "aggregate_prompt_history",
    "create_prompt_plugin_usage",
    "create_prompt_tool_call_history",
    "delete_in_batches",
    "purge_prompt_history",
    "save_prompt_message",
]
