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

from typing import TYPE_CHECKING, Optional, Union

from django.db import transaction
from smarter_types.messages import SmarterThreadMessage

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .attachments import prepare_prompt_attachment
from .content_choices import (
    content_choice_fields,
    save_content_choice,
    save_content_choice_answer,
)
from .history import (
    create_prompt_plugin_usage,
    create_prompt_tool_call_history,
    save_prompt_message,
)
from .media import delete_prompt_media_object, save_prompt_media

if TYPE_CHECKING:
    from smarter.apps.backoffice.prompt.models import ContentChoice

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)


def queue_save_prompt_message(prompt_id: int, sequence: int, message: SmarterThreadMessage) -> None:
    """
    Queue the task that saves one message of a chat session's thread.

    The task is :func:`~smarter.apps.backoffice.prompt.tasks.history.save_prompt_message`.
    :func:`~smarter.apps.backoffice.prompt.thread.save_message` calls this function, after it wrote the message to
    Redis.

    :param prompt_id: The Prompt's id.
    :param sequence: The message's place in the thread, counting from 0.
    :param message: The message.
    """
    transaction.on_commit(lambda: save_prompt_message.delay(prompt_id, sequence, message))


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
    Queue the task that records a tool call of a prompt.

    The task is :func:`~smarter.apps.backoffice.prompt.tasks.history.create_prompt_tool_call_history`. The harness calls
    this function for each tool call: see
    :meth:`~smarter.apps.backoffice.harness.base.tool_calls.ToolCallsMixin.handle_tool_called`.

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
    Queue the task that records that a prompt used a plugin.

    The task is :func:`~smarter.apps.backoffice.prompt.tasks.history.create_prompt_plugin_usage`. The harness calls this
    function when a plugin answers a tool call: see
    :meth:`~smarter.apps.backoffice.harness.base.tool_calls.ToolCallsMixin.handle_plugin_called`.

    :param prompt_id: The Prompt's id.
    :param plugin_id: The plugin's id.
    :param input_text: The text that the plugin was selected for.
    """
    transaction.on_commit(
        lambda: create_prompt_plugin_usage.delay(prompt_id=prompt_id, plugin_id=plugin_id, input_text=input_text)
    )


def queue_save_content_choice(row: "ContentChoice", interview: bool = False) -> None:
    """
    Queue the task that saves a question that a chat session asked.

    The task is :func:`~smarter.apps.backoffice.prompt.tasks.content_choices.save_content_choice`. The harness calls
    this function when it asks a question, which it keeps in memory for the rest of the prompt: see
    :meth:`~smarter.apps.backoffice.harness.base.content_choices.ContentChoicesMixin.pause_for_answer`.

    :param row: The question, unsaved, with its prompt and its message id.
    :param interview: Whether the chat session's Interview run asked it, e.g. one of its steps.
    """
    prompt_id = row.prompt_id  # type: ignore[attr-defined]
    message_id = row.message_id
    fields = content_choice_fields(row)
    transaction.on_commit(lambda: save_content_choice.delay(prompt_id, message_id, fields, interview=interview))


def queue_save_content_choice_answer(  # pylint: disable=too-many-arguments
    prompt_id: int,
    message_id: str,
    picks: list[int],
    other: str = "",
    no_opinion: bool = False,
    correct: Optional[bool] = None,
    points: Optional[float] = None,
) -> None:
    """
    Queue the task that saves a person's answer to a question.

    The task is :func:`~smarter.apps.backoffice.prompt.tasks.content_choices.save_content_choice_answer`.

    :param prompt_id: The id of the Prompt, the chat session.
    :param message_id: The id of the message that shows the question.
    :param picks: The numbers of the options that the person picked, from 1.
    :param other: The answer that the person wrote themselves, as the LLM read it, or empty.
    :param no_opinion: Whether the person answered a pair that they have no opinion either way.
    :param correct: Whether a quiz's answer earned all of its points, or None for anything else.
    :param points: The points that it earned, or None for anything else.
    """
    transaction.on_commit(
        lambda: save_content_choice_answer.delay(
            prompt_id,
            message_id,
            picks,
            other=other,
            no_opinion=no_opinion,
            correct=correct,
            points=points,
        )
    )


def queue_prepare_prompt_attachment(prompt_id: int, token: str, name: str) -> None:
    """
    Queue the task that prepares an attached file.

    The task is :func:`~smarter.apps.backoffice.prompt.tasks.attachments.prepare_prompt_attachment`.
    :func:`~smarter.apps.backoffice.llmtool.attachments.service.upload_attachment` calls this function, once the upload
    is in the storage.

    :param prompt_id: The chat session's Prompt id.
    :param token: The file's token.
    :param name: The file's name.
    """
    logger.debug("queueing an attached file of prompt %s", prompt_id)
    transaction.on_commit(lambda: prepare_prompt_attachment.delay(prompt_id, token, name))


def queue_delete_prompt_media_object(object_key: str) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.prompt.tasks.media.delete_prompt_media_object`, which deletes a media file.

    The receiver of a deleted :class:`~smarter.apps.backoffice.prompt.models.PromptMedia` calls it, so that the file in
    the platform's storage goes with its row.

    :param object_key: The file's key in the storage.
    """
    transaction.on_commit(lambda: delete_prompt_media_object.delay(object_key))


def queue_save_prompt_media(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    prompt_id: int,
    kind: str,
    token: str,
    object_key: str,
    content_type: str,
    extension: str,
    size: int,
) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.prompt.tasks.media.save_prompt_media`, which inserts the row of a media file.

    A media tool (:mod:`smarter.apps.backoffice.llmtool.media`) calls it, once the file is in the storage.

    :param prompt_id: The id of the Prompt that made it.
    :param kind: ``image`` or ``speech``.
    :param token: The secret part of its url.
    :param object_key: Its key in the storage.
    :param content_type: Its MIME type.
    :param extension: Its extension.
    :param size: Its size, in bytes.
    """
    transaction.on_commit(
        lambda: save_prompt_media.delay(prompt_id, kind, token, object_key, content_type, extension, size)
    )


__all__ = [
    "queue_create_prompt_plugin_usage",
    "queue_delete_prompt_media_object",
    "queue_prepare_prompt_attachment",
    "queue_create_prompt_tool_call_history",
    "queue_save_content_choice",
    "queue_save_content_choice_answer",
    "queue_save_prompt_media",
    "queue_save_prompt_message",
]
