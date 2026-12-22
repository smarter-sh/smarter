"""
The one place that queues the prompt app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else: not by the prompt's receivers, and not by the provider's chat, which records
each tool call and plugin use (ADR-030, rule 10, issue #1098). So this module is where to look for what queues a
task, and the one place that a test patches so that nothing reaches a real worker. Celery Beat sends the prompt's
scheduled tasks by their names.

Each is a record, so there is nothing to check. Each queues its task once the current transaction commits, so that
the worker finds the prompt.
"""

from typing import Optional, Union

from django.core.handlers.asgi import ASGIRequest
from django.db import transaction

from smarter.common.utils.request_to_json import RequestData
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .history import (
    create_prompt_history,
    create_prompt_plugin_usage,
    create_prompt_tool_call_history,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)


def queue_create_prompt_history(
    prompt_id: int,
    request_data: Optional[Union[RequestData, ASGIRequest, SmarterDictType, list]],
    response_data: Optional[Union[SmarterDictType, list]],
    messages: Optional[list],
) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.prompt.tasks.history.create_prompt_history`, which saves a finished prompt's history.

    The ``prompt_finished`` receiver saves the history at once, and calls this only when that failed, so that the
    history is still saved, with the task's retries.

    :param prompt_id: The Prompt's id.
    :param request_data: The request sent to the LLM.
    :param response_data: The LLM's response.
    :param messages: The conversation's messages.
    """
    transaction.on_commit(lambda: create_prompt_history.delay(prompt_id, request_data, response_data, messages))


def queue_create_prompt_tool_call_history(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    prompt_id: int,
    plugin_meta_id: Optional[int],
    function_name: Optional[str],
    function_args: Optional[Union[str, SmarterDictType]],
    request: Optional[SmarterDictType],
    response: Optional[SmarterDictType],
    message_id: str = "",
    resource_locator: str = "",
    output: str = "",
) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.prompt.tasks.history.create_prompt_tool_call_history`, which records a tool call of a prompt.

    The provider's chat (:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.mixins.ChatDbMixin`) calls it.

    :param prompt_id: The Prompt's id.
    :param plugin_meta_id: The id of the plugin that the tool belongs to, if any.
    :param function_name: The tool's name.
    :param function_args: The tool's arguments, as JSON text or a dict.
    :param request: The request that the tool call was part of.
    :param response: The LLM's response, which made the tool call.
    :param message_id: The id of the LLM's message that made the call.
    :param resource_locator: The record locator of the resource that answered it, e.g. a plugin or an MCPClient.
    :param output: What the tool returned.
    """
    transaction.on_commit(
        lambda: create_prompt_tool_call_history.delay(
            prompt_id,
            plugin_meta_id,
            function_name,
            function_args,
            request,
            response,
            message_id=message_id,
            resource_locator=resource_locator,
            output=output,
        )
    )


def queue_create_prompt_plugin_usage(prompt_id: int, plugin_id: Optional[int], input_text: Optional[str]) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.prompt.tasks.history.create_prompt_plugin_usage`, which records that a prompt used a plugin.

    The provider's chat (:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.mixins.ChatDbMixin`) calls it.

    :param prompt_id: The Prompt's id.
    :param plugin_id: The plugin's id.
    :param input_text: The text that the plugin was selected for.
    """
    transaction.on_commit(
        lambda: create_prompt_plugin_usage.delay(prompt_id=prompt_id, plugin_id=plugin_id, input_text=input_text)
    )


__all__ = [
    "queue_create_prompt_history",
    "queue_create_prompt_plugin_usage",
    "queue_create_prompt_tool_call_history",
]
