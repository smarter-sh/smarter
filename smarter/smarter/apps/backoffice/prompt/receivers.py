"""Django Signal Receivers for prompt app."""

# pylint: disable=W0612,W0613,C0115
from typing import Any, Optional, Union

from django.core.handlers.asgi import ASGIRequest
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.signals import plugin_deleting
from smarter.common.conf import smarter_settings
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.common.utils import mask_url_query, request_to_json
from smarter.common.utils.request_to_json import RequestData
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.request import SmarterRequestType
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .models import Prompt, PromptHistory, PromptPluginUsage, PromptToolCall
from .signals import (
    chat_plugin_called,
    chat_request,
    chat_response,
    chat_response_failure,
    chat_tool_called,
    llm_provider_initialized,
    llm_tool_confirmation_answered,
    llm_tool_confirmation_requested,
    llm_tool_presented,
    llm_tool_requested,
    llm_tool_responded,
    prompt_config_invoked,
    prompt_finished,
    prompt_session_invoked,
    prompt_started,
)
from .tasks.history import create_prompt_history
from .tasks.queue import queue_create_prompt_history
from .views.detailviews import PromptConfigView, SmarterPromptSession


def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(SmarterWaffleSwitches.RECEIVER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)
logger_level = logger.getEffectiveLevel()
prefix = __name__


def get_sender_name(sender: Any) -> str:
    """Get a readable name for the sender of a signal, handling both class and instance methods."""
    if isinstance(sender, type):
        return sender.__name__
    return f"{sender.__self__.__class__.__name__}.{sender.__name__}"


def prompt_id(prompt: Optional[Prompt]) -> Optional[int]:
    """
    Return the id that a log shows for a prompt.

    A Prompt's string form includes the client's ip address and the request's url, so logs name a
    prompt by its id alone.

    :param prompt: The prompt, or None.
    :returns: The prompt's id, or None if there is no prompt.
    """
    if prompt is None:
        return None
    return prompt.id  # type: ignore[attr-defined]


def iteration_summary(iteration_data: Optional[SmarterDictType]) -> Optional[SmarterDictType]:
    """
    Return what a log may show of a prompt iteration's data: its model and its number of messages.

    An iteration's data holds the system prompt, the conversation's messages and the LLM's
    response. They are chat content, i.e. personal data, so they are never logged. The data is
    either the request itself, as the passthrough api sends it, or a dict whose ``request`` is the
    request, as the chat providers send it.

    :param iteration_data: The iteration's data.
    :returns: The request's model and number of messages, or None if there is no data.
    """
    if not isinstance(iteration_data, dict):
        return None
    request_data = iteration_data.get("request")
    if not isinstance(request_data, dict):
        request_data = iteration_data
    messages = request_data.get("messages")
    message_count = 0
    if isinstance(messages, list):
        message_count = len(messages)
    summary: SmarterDictType = {
        "model": request_data.get("model"),
        "messages": message_count,
    }
    return summary


@receiver(plugin_deleting, dispatch_uid=prefix + ".plugin_deleting")
def handle_plugin_deleting(sender, plugin, plugin_meta: PluginMeta, **kwargs):
    """
    Log that a plugin is being deleted.

    :param sender: The object that sent the signal.
    :param plugin: The plugin being deleted.
    :param plugin_meta: The plugin's PluginMeta.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info(
        "by %s %s is being deleted. Pruning its usage records.",
        get_sender_name(sender),
        plugin_meta.name,
    )


# prompt_session_invoked.send(sender=self.__class__, instance=self, request=request)
@receiver(prompt_session_invoked, dispatch_uid="prompt_session_invoked")
def handle_chat_session_invoked(
    sender, instance: SmarterPromptSession, request: Optional[ASGIRequest], *args, **kwargs
):
    """
    Log, at DEBUG, that a prompt session was invoked, with the request's url.

    :param sender: The object that sent the signal.
    :param instance: The prompt session.
    :param request: The request that invoked it.
    :param args: Unused positional arguments.
    :param kwargs: Other signal arguments, unused.
    """
    if isinstance(request, ASGIRequest):
        url: str = request.build_absolute_uri()
    else:
        url = "missing request object"

    # DEBUG, not INFO: the session's string form includes its session_key.
    logger.debug(
        "by %s %s - %s",
        get_sender_name(sender),
        instance,
        url,
    )


@receiver(prompt_config_invoked, dispatch_uid="prompt_config_invoked")
def handle_chat_config_invoked(
    sender, instance: PromptConfigView, request: SmarterRequestType, data: SmarterDictType, *args, **kwargs
):
    """
    Handle prompt config invoked signal.

    The url is logged with :func:`~smarter.common.utils.mask_url_query`, because clients send the
    chat's session key in its query string, and the key is a credential for the chat.

    prompt_config_invoked.send(sender=self.__class__, instance=self, request=self.smarter_request, data=retval)
    """
    url: Optional[str] = instance.url
    masked_url = mask_url_query(url)

    logger.info("%s", masked_url)
    # SmarterFormattedText.json() of the whole configuration is costly, and it is evaluated before the call, so only
    # when it will be logged.
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug("data: %s", SmarterFormattedText.json(data))


@receiver(prompt_started, dispatch_uid="prompt_started")
def handle_chat_started(sender, prompt: Optional[Prompt] = None, data: Optional[SmarterDictType] = None, **kwargs):
    """
    Log that a prompt started.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param data: The prompt's data, unused.
    :param kwargs: Other signal arguments, unused.
    """

    sender_name = get_sender_name(sender)
    logger.info("prompt %s by %s", prompt_id(prompt), sender_name)


@receiver(chat_request, dispatch_uid="chat_request")
def handle_chat_completion_request_sent(
    sender, prompt: Optional[Prompt] = None, iteration: int = 0, data: Optional[SmarterDictType] = None, **kwargs
):
    """
    Log a request sent to the LLM, and at DEBUG its body.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param iteration: The request's iteration.
    :param data: The request's body.
    :param kwargs: Other signal arguments, unused.
    """

    sender_name = get_sender_name(sender)

    logger.info("prompt %s iteration %s by %s", prompt_id(prompt), iteration, sender_name)
    if logger_level == logging.DEBUG:
        logger.debug(
            "prompt %s iteration %s request: %s",
            prompt_id(prompt),
            iteration,
            SmarterFormattedText.json(data) if data else None,
        )


@receiver(chat_response, dispatch_uid="chat_response")
def handle_chat_completion_response_received(
    sender,
    prompt: Optional[Prompt] = None,
    iteration: int = 0,
    request: Optional[Union[ASGIRequest, SmarterDictType, list]] = None,
    response: Optional[Union[ChatCompletion, SmarterDictType, list]] = None,
    messages: Optional[list] = None,
    **kwargs,
):
    """
    Handle prompt completion called signal.

    This is the primary
    source data for the web console dashboard server logs.
    """
    sender_name = get_sender_name(sender)

    logger.info("prompt %s iteration %s from %s", prompt_id(prompt), iteration, sender_name)
    if smarter_settings.app_dashboard_server_logs_enable or (logger_level == logging.DEBUG):
        request_data = request_to_json(request) if request else None
        if isinstance(request_data, (dict, list)):
            formatted_request_data = SmarterFormattedText.json(
                dict(request_data) if isinstance(request_data, dict) else request_data
            )
        else:
            formatted_request_data = str(request_data)

        response_data: Optional[Union[SmarterDictType, list]]
        if isinstance(response, ChatCompletion):
            response_data = response.model_dump()
        else:
            response_data = response
        # DEBUG: the request and response hold the system prompt and the user's conversation. The
        # dashboard's server logs stream DEBUG records, e.g. in Smarter Chat's Sandbox mode.
        logger.debug(
            "prompt %s iteration %s \nrequest: %s, \nresponse: %s",
            prompt_id(prompt),
            iteration,
            formatted_request_data,
            SmarterFormattedText.json(response_data) if response_data else None,
        )


@receiver(chat_plugin_called, dispatch_uid="chat_plugin_called")
def handle_chat_completion_plugin_called(
    sender,
    prompt: Optional[Prompt] = None,
    plugin: Optional[PluginMeta] = None,
    input_text: Optional[str] = None,
    **kwargs,
):
    """
    Log that the LLM called a plugin, and at DEBUG the input text.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param plugin: The plugin's PluginMeta.
    :param input_text: The user's input text.
    :param kwargs: Other signal arguments, unused.
    """

    plugin_name = plugin.name if plugin else None
    logger.info("prompt %s called plugin %s", prompt_id(prompt), plugin_name)
    # DEBUG: the input text is the user's prompt.
    logger.debug("input_text: %s", input_text)


@receiver(chat_tool_called, dispatch_uid="chat_tool_called")
def handle_chat_completion_tool_called(
    sender,
    prompt: Optional[Prompt] = None,
    plugin: Optional[PluginMeta] = None,
    function_name: Optional[str] = None,
    function_args: Optional[str] = None,
    request: Optional[Union[SmarterDictType, list]] = None,
    response: Optional[Union[SmarterDictType, list]] = None,
    **kwargs,
):
    """
    Log a tool call, with its function name, arguments and the prompt's id.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param plugin: The plugin's PluginMeta, unused.
    :param function_name: The called function's name.
    :param function_args: The function's arguments.
    :param request: The request, unused.
    :param response: The response, unused.
    :param kwargs: Other signal arguments, unused.
    """

    logger.info("prompt %s called %s %s", prompt_id(prompt), function_name, function_args)


def save_prompt_history(
    prompt_id: int,
    request_data: Optional[Union[RequestData, ASGIRequest, SmarterDictType, list]],
    response_data: Optional[Union[SmarterDictType, list]],
    messages: Optional[list],
) -> None:
    """
    Save a finished prompt's PromptHistory now, in the prompt's own thread, before its response is returned.

    The next prompt of the conversation rebuilds the conversation from the newest PromptHistory
    (``db_message_history``), so the history must be saved before the client can send it. It was saved by
    a Celery task, and a follow-up that arrived before the worker ran it found no history, started a new
    conversation with only its own message, and was answered without the earlier turns: a chat's "divide
    that by 4" no longer knew what "that" was. If the save fails, the Celery task is queued instead, so that
    the history is still saved, with the task's retries.

    :param prompt_id: The id of the Prompt.
    :param request_data: The request sent to the LLM, as :func:`~smarter.common.utils.request_to_json` returns it.
    :param response_data: The LLM's response, as JSON.
    :param messages: The conversation's messages.
    """
    try:
        create_prompt_history(prompt_id, request_data, response_data, messages)
    # pylint: disable=broad-exception-caught
    except Exception as e:
        logger.error(
            "could not save the history of prompt %s now, and queued it: %s",
            prompt_id,
            type(e).__name__,
        )
        queue_create_prompt_history(prompt_id, request_data, response_data, messages)


# pylint: disable=W0612
@receiver(prompt_finished, dispatch_uid="prompt_finished")
def handle_chat_response_success(
    sender,
    prompt: Optional[Prompt] = None,
    request: Optional[Union[ASGIRequest, SmarterDictType, list]] = None,
    response: Optional[Union[ChatCompletion, SmarterDictType, list]] = None,
    messages: Optional[list] = None,
    **kwargs,
):
    """
    Log a successful prompt, and save its PromptHistory, with :func:`save_prompt_history`.

    :param sender: The object that sent the signal.
    :param prompt: The prompt. Without one, no history is saved.
    :param request: The request sent to the LLM.
    :param response: The LLM's response.
    :param messages: The conversation's messages.
    :param kwargs: Other signal arguments, unused.
    """

    request_data = request_to_json(request) if request else None
    response_data: Optional[Union[SmarterDictType, list]]
    if isinstance(response, ChatCompletion):
        response_data = response.model_dump()
    else:
        response_data = response

    logger.info("prompt %s finished", prompt_id(prompt))
    if prompt:
        save_prompt_history(prompt.id, request_data, response_data, messages)
    else:
        # DEBUG, not WARNING: a provider call that runs without a Prompt is expected.
        logger.debug(
            "No prompt object provided, skipping prompt history creation",
        )

    if logger_level == logging.DEBUG:
        if isinstance(request_data, (dict, list)):
            formatted_request_data = SmarterFormattedText.json(
                dict(request_data) if isinstance(request_data, dict) else request_data
            )
        else:
            formatted_request_data = str(request_data)

        logger.debug(
            "prompt %s \nrequest: %s, \nresponse: %s",
            prompt_id(prompt),
            formatted_request_data,
            SmarterFormattedText.json(response_data) if response_data else None,
        )


@receiver(chat_response_failure, dispatch_uid="chat_response_failure")
def handle_chat_response_failure(
    sender,
    iteration: int = 0,
    prompt: Optional[Prompt] = None,
    request_meta_data: Optional[SmarterDictType] = None,
    exception: Optional[Exception] = None,
    first_iteration: Optional[SmarterDictType] = None,
    second_iteration: Optional[SmarterDictType] = None,
    messages: Optional[list] = None,
    stack_trace: Optional[str] = None,
    client_error: bool = False,
    **kwargs,
):
    """
    Log a failed prompt as an error, with the request's metadata and a summary of the iteration.

    The iteration's data holds the system prompt and the user's conversation, so only
    :func:`iteration_summary` of it is logged: its model and number of messages.

    When ``client_error`` is True, e.g. the provider rejected the request with a 4xx, the failure
    is the client's, so it is logged as one warning, without the stack trace.

    :param sender: The object that sent the signal.
    :param iteration: The iteration that failed.
    :param prompt: The prompt.
    :param request_meta_data: The request's metadata.
    :param exception: The exception raised.
    :param first_iteration: The first iteration's data, summarized when ``iteration`` is 1.
    :param second_iteration: The second iteration's data, summarized when ``iteration`` is 2 or more.
    :param messages: The conversation's messages, unused.
    :param stack_trace: The exception's stack trace.
    :param client_error: Whether the failure is the client's error, e.g. a provider's 4xx.
    :param kwargs: Other signal arguments, unused.
    """

    sender_name = get_sender_name(sender)

    if client_error:
        summary = None
        if first_iteration:
            summary = iteration_summary(first_iteration)
        logger.warning(
            "from %s during iteration %s: the provider rejected the request: %s, iteration: %s",
            sender_name,
            iteration,
            exception,
            summary,
        )
        return

    logger.error(
        "prompt %s iteration %s failed in %s, request_meta_data: %s, exception: %s %s",
        prompt_id(prompt),
        iteration,
        sender_name,
        SmarterFormattedText.json(request_meta_data) if request_meta_data else None,
        exception,
        stack_trace if stack_trace else "",
    )
    if iteration == 1 and first_iteration:
        logger.error(
            "prompt %s first_iteration: %s",
            prompt_id(prompt),
            iteration_summary(first_iteration),
        )
    if isinstance(iteration, int) and iteration >= 2 and second_iteration:
        logger.error(
            "prompt %s second_iteration: %s",
            prompt_id(prompt),
            iteration_summary(second_iteration),
        )


# ------------------------------------------------------------------------------
# prompt provider receivers.
# ------------------------------------------------------------------------------
@receiver(llm_provider_initialized, dispatch_uid="llm_provider_initialized")
def handle_chat_provider_initialized(sender, **kwargs):
    """Handle prompt provider initialized signal."""

    logger.debug(
        "with name: %s, base_url: %s",
        sender.provider,
        sender.base_url,
    )


# ------------------------------------------------------------------------------
# Custom function receivers.
# ------------------------------------------------------------------------------


@receiver(llm_tool_presented, dispatch_uid="llm_tool_presented")
def handle_llm_tool_presented(sender, tool: SmarterDictType, **kwargs):
    """
    Log a tool that was presented to the LLM.

    :param sender: The object that sent the signal.
    :param tool: The tool's definition.
    :param kwargs: Other signal arguments, unused.
    """

    function = tool.get("function") or {}
    tool_name = function.get("name")
    logger.info("%s", tool_name)
    # the whole definition is long, and costly to format: only when DEBUG is logged.
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug("%s: %s", tool_name, SmarterFormattedText.json(tool))


@receiver(llm_tool_requested, dispatch_uid="llm_tool_requested")
def handle_tool_requested(sender, tool_call: SmarterDictType, **kwargs):
    """
    Log, at DEBUG, a tool call that the LLM requested.

    :param sender: The object that sent the signal.
    :param tool_call: The tool call.
    :param kwargs: Other signal arguments, unused.
    """

    sender_name = sender.__name__

    # DEBUG: the tool call's arguments come from the user's conversation.
    logger.debug(
        "from %s: %s",
        sender_name,
        SmarterFormattedText.json(tool_call),
    )


@receiver(llm_tool_responded, dispatch_uid="llm_tool_responded")
def handle_llm_tool_responded(sender, tool_call: SmarterDictType, tool_response: SmarterDictType, **kwargs):
    """
    Log, at DEBUG, a tool call and its response.

    :param sender: The object that sent the signal.
    :param tool_call: The tool call.
    :param tool_response: The tool's response.
    :param kwargs: Other signal arguments, unused.
    """
    sender_name = sender.__name__

    # DEBUG: the tool's response is data that the conversation asked for.
    logger.debug(
        "from %s, tool_call: %s, tool_response: %s",
        sender_name,
        SmarterFormattedText.json(tool_call),
        SmarterFormattedText.json(tool_response),
    )


@receiver(llm_tool_confirmation_requested, dispatch_uid="llm_tool_confirmation_requested")
def handle_llm_tool_confirmation_requested(
    sender, prompt: Optional[Prompt], tool_call_id: str, server: str, tool: str, **kwargs
):
    """
    Log a tool call that waits for the user to allow or deny it.

    The call's arguments are not logged: they come from the user's conversation.

    :param sender: The object that sent the signal.
    :param prompt: The prompt that paused.
    :param tool_call_id: The id of the LLM's tool call.
    :param server: The name of the MCPClient whose tool the LLM called.
    :param tool: The tool's name.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info(
        "prompt %s waits for the user to allow %s of %s (tool call %s)",
        prompt_id(prompt),
        tool,
        server,
        tool_call_id,
    )


@receiver(llm_tool_confirmation_answered, dispatch_uid="llm_tool_confirmation_answered")
def handle_llm_tool_confirmation_answered(
    sender, prompt: Optional[Prompt], tool_call_id: str, tool: str, decision: str, **kwargs
):
    """
    Log the user's answer to a tool call that waited for it.

    :param sender: The object that sent the signal.
    :param prompt: The prompt that answered it.
    :param tool_call_id: The id of the LLM's tool call.
    :param tool: The tool's name.
    :param decision: ``allow``, ``deny``, or ``declined`` when the user sent a new message instead.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info(
        "prompt %s: the user's answer to %s (tool call %s) is %s",
        prompt_id(prompt),
        tool,
        tool_call_id,
        decision,
    )


# ------------------------------------------------------------------------------
# Django model receivers.
# ------------------------------------------------------------------------------
@receiver(post_save, sender=Prompt)
def handle_chat_post_save(sender, instance, created, **kwargs):
    """
    Log, at DEBUG, that a Prompt was created or updated.

    :param sender: The Prompt model class.
    :param instance: The saved Prompt.
    :param created: True if the row was created, False if updated.
    :param kwargs: Other signal arguments, unused.
    """
    if created:
        logger.debug("Prompt record created.")
    else:
        logger.debug("Prompt record updated.")


@receiver(post_save, sender=PromptHistory)
def handle_chat_history_post_save(sender, instance, created, **kwargs):
    """
    Log, at DEBUG, that a PromptHistory was created or updated.

    :param sender: The PromptHistory model class.
    :param instance: The saved PromptHistory.
    :param created: True if the row was created, False if updated.
    :param kwargs: Other signal arguments, unused.
    """
    if created:
        logger.debug("PromptHistory record created.")
    else:
        logger.debug("PromptHistory record updated.")


@receiver(post_save, sender=PromptToolCall)
def handle_chat_tool_call_post_save(sender, instance, created, **kwargs):
    """
    Log, at DEBUG, that a PromptToolCall was created or updated.

    :param sender: The PromptToolCall model class.
    :param instance: The saved PromptToolCall.
    :param created: True if the row was created, False if updated.
    :param kwargs: Other signal arguments, unused.
    """
    if created:
        logger.debug("PromptToolCall record created.")
    else:
        logger.debug("PromptToolCall record updated.")


@receiver(post_save, sender=PromptPluginUsage)
def handle_chat_plugin_usage_post_save(sender, instance, created, **kwargs):
    """
    Log, at DEBUG, that a PromptPluginUsage was created or updated.

    :param sender: The PromptPluginUsage model class.
    :param instance: The saved PromptPluginUsage.
    :param created: True if the row was created, False if updated.
    :param kwargs: Other signal arguments, unused.
    """
    if created:
        logger.debug("PromptPluginUsage record created.")
    else:
        logger.debug("PromptPluginUsage record updated.")


@receiver(pre_delete, sender=PromptToolCall)
def handle_chat_tool_call_post_delete(sender, instance, **kwargs):
    """
    Log that a PromptToolCall is being deleted (a ``pre_delete`` receiver).

    :param sender: The PromptToolCall model class.
    :param instance: The PromptToolCall being deleted.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("PromptToolCall record %s deleting", instance)


@receiver(pre_delete, sender=PromptPluginUsage)
def handle_chat_plugin_usage_post_delete(sender, instance, **kwargs):
    """
    Log that a PromptPluginUsage is being deleted (a ``pre_delete`` receiver).

    :param sender: The PromptPluginUsage model class.
    :param instance: The PromptPluginUsage being deleted.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("PromptPluginUsage record %s deleting", instance)
