"""
The harness's signal receivers, which write each of its signals to the log.

The log is the primary source of the web console's server logs. It names a prompt by its id, and shows the
conversation at DEBUG alone. The receivers write only while the ``RECEIVER_LOGGING`` waffle switch is on, warnings
and errors excepted.
"""

# pylint: disable=W0613
from typing import Optional, Union

from django.core.handlers.asgi import ASGIRequest
from django.dispatch import receiver
from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.common.conf import smarter_settings
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.common.utils import request_to_json
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.signals import get_sender_name
from smarter.lib.typing import SmarterDictType

from .signals import (
    chat_plugin_called,
    chat_request,
    chat_response,
    chat_response_failure,
    chat_tool_called,
    llm_context_compacted,
    llm_context_compaction_failed,
    llm_provider_initialized,
    llm_request_retried,
    llm_tool_confirmation_answered,
    llm_tool_confirmation_requested,
    llm_tool_presented,
    llm_tool_refused,
    llm_tool_requested,
    llm_tool_responded,
    llm_tool_round_finished,
    llm_tool_round_started,
    llm_tool_rounds_exhausted,
    llm_tools_withdrawn,
    prompt_answered_locally,
    prompt_cache_hit,
    prompt_cache_stored,
    prompt_finished,
    prompt_paused,
    prompt_prepared,
    prompt_resumed,
    prompt_started,
    side_by_side_offered,
)
from .utils import prompt_id


def should_log(level):
    """
    Return whether the receivers write to the log: while the ``RECEIVER_LOGGING`` waffle switch is on.

    :param level: The level of the log entry, unused.
    :returns: True if the switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.RECEIVER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)
logger_level = logger.getEffectiveLevel()
"""The logger's effective level when this module was imported."""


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
    Log a response of the LLM, and at DEBUG the request and the response themselves.

    The web console's server logs show these entries. The request and the response contain the conversation, so they are
    written at DEBUG only.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param iteration: The number of the request that the response answers.
    :param request: The request's body.
    :param response: The LLM's response.
    :param messages: The conversation's messages, unused.
    :param kwargs: Other signal arguments, unused.
    """
    sender_name = get_sender_name(sender)

    logger.info("prompt %s iteration %s from %s", prompt_id(prompt), iteration, sender_name)
    if smarter_settings.app_console_server_logs_enable or (logger_level == logging.DEBUG):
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
    Log a tool call, with its function name and the prompt's id, never its arguments.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param plugin: The plugin's PluginMeta, unused.
    :param function_name: The called function's name.
    :param function_args: The function's arguments.
    :param request: The request, unused.
    :param response: The response, unused.
    :param kwargs: Other signal arguments, unused.
    """

    # the arguments come from the conversation, e.g. a fact that the person told the LLM, so only the name is logged.
    logger.info("prompt %s called %s", prompt_id(prompt), function_name)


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
    Log a finished prompt.

    Its messages were saved as they were added: see :mod:`smarter.apps.backoffice.prompt.thread`.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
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


@receiver(llm_provider_initialized, dispatch_uid="llm_provider_initialized")
def handle_chat_provider_initialized(sender, **kwargs):
    """
    Log, at DEBUG, that a harness was created, with its Provider's name and base url.

    :param sender: The harness.
    :param kwargs: Other signal arguments, unused.
    """

    logger.debug(
        "with name: %s, base_url: %s",
        sender.provider,
        sender.base_url,
    )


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
    :param server: The name of the resource whose tool the LLM called, e.g. its MCPClient's.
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


@receiver(prompt_cache_hit, dispatch_uid="prompt_cache_hit")
def handle_prompt_cache_hit(sender, prompt: Optional[Prompt], **kwargs):
    """
    Log, at INFO, a prompt that the prompt cache answered without the LLM.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("prompt %s was answered from the prompt cache", prompt_id(prompt))


@receiver(prompt_cache_stored, dispatch_uid="prompt_cache_stored")
def handle_prompt_cache_stored(sender, prompt: Optional[Prompt], **kwargs):
    """
    Log, at DEBUG, a prompt whose answer was cached.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param kwargs: Other signal arguments, unused.
    """
    logger.debug("prompt %s: its answer is cached", prompt_id(prompt))


@receiver(llm_tool_refused, dispatch_uid="llm_tool_refused")
def handle_llm_tool_refused(sender, prompt: Optional[Prompt], function_name: str, reason: str, **kwargs):
    """
    Log, at WARNING, a tool call that the harness refused.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param function_name: The function that the LLM called.
    :param reason: Why it was refused: ``not_offered``, ``withdrawn`` or ``budget``.
    :param kwargs: Other signal arguments, unused.
    """
    logger.warning("prompt %s: the call of %s was refused: %s", prompt_id(prompt), function_name, reason)


@receiver(llm_tool_rounds_exhausted, dispatch_uid="llm_tool_rounds_exhausted")
def handle_llm_tool_rounds_exhausted(sender, prompt: Optional[Prompt], tool_rounds: int, **kwargs):
    """
    Log, at WARNING, a prompt whose LLM still called tools after the most rounds that offer them.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param tool_rounds: How many requests offered tools.
    :param kwargs: Other signal arguments, unused.
    """
    logger.warning(
        "prompt %s: tools were offered %s times, so the last request offers none", prompt_id(prompt), tool_rounds
    )


@receiver(llm_tools_withdrawn, dispatch_uid="llm_tools_withdrawn")
def handle_llm_tools_withdrawn(sender, prompt: Optional[Prompt], function_names: list[str], **kwargs):
    """
    Log, at INFO, tools that a toolkit withdrew from the prompt's requests.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param function_names: The functions whose tools left the requests.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("prompt %s: withdrew %s", prompt_id(prompt), ", ".join(function_names))


@receiver(side_by_side_offered, dispatch_uid="side_by_side_offered")
def handle_side_by_side_offered(sender, prompt: Optional[Prompt], experiment: str, variant: str, model: str, **kwargs):
    """
    Log, at INFO, a prompt whose answer was paired with a side-by-side variant's.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param experiment: The experiment's name.
    :param variant: The variant.
    :param model: The variant's model.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info(
        "prompt %s: experiment %s paired its answer with variant %s (%s)", prompt_id(prompt), experiment, variant, model
    )


@receiver(prompt_prepared, dispatch_uid="prompt_prepared")
def handle_prompt_prepared(
    sender, prompt: Optional[Prompt], model: str, function_names: list[str], is_resumed: bool, **kwargs
):
    """
    Log, at INFO, a prompt that is ready for the LLM.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param model: The model that is asked.
    :param function_names: The functions of the tools that it offers.
    :param is_resumed: Whether it continues a prompt that paused.
    :param kwargs: Other signal arguments, unused.
    """
    prepared = "resumed" if is_resumed else "prepared"
    logger.info("prompt %s: %s for model %s with %s tools", prompt_id(prompt), prepared, model, len(function_names))


@receiver(prompt_answered_locally, dispatch_uid="prompt_answered_locally")
def handle_prompt_answered_locally(sender, prompt: Optional[Prompt], answered_by: str, **kwargs):
    """
    Log, at INFO, a prompt that Smarter answered rather than the LLM.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param answered_by: What answered it, e.g. ``budget``.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("prompt %s: answered by Smarter: %s", prompt_id(prompt), answered_by)


@receiver(prompt_paused, dispatch_uid="prompt_paused")
def handle_prompt_paused(sender, prompt: Optional[Prompt], waits_for: str, **kwargs):
    """
    Log, at INFO, a prompt that paused.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param waits_for: What it waits for: ``user``, ``approver`` or ``answer``.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("prompt %s: paused, waiting for: %s", prompt_id(prompt), waits_for)


@receiver(prompt_resumed, dispatch_uid="prompt_resumed")
def handle_prompt_resumed(sender, prompt: Optional[Prompt], decision: str, **kwargs):
    """
    Log, at INFO, a prompt that continues one that paused.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param decision: ``allow`` or ``deny``.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("prompt %s: resumed, with the decision: %s", prompt_id(prompt), decision)


@receiver(llm_tool_round_started, dispatch_uid="llm_tool_round_started")
def handle_llm_tool_round_started(
    sender, prompt: Optional[Prompt], tool_round: int, function_names: list[str], **kwargs
):
    """
    Log, at INFO, the tools that the LLM called in a round.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param tool_round: The round's number.
    :param function_names: The functions that the LLM called.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("prompt %s: tool round %s calls %s", prompt_id(prompt), tool_round, ", ".join(function_names))


@receiver(llm_tool_round_finished, dispatch_uid="llm_tool_round_finished")
def handle_llm_tool_round_finished(sender, prompt: Optional[Prompt], tool_round: int, **kwargs):
    """
    Log, at DEBUG, a tool round whose calls are all answered.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param tool_round: The round's number.
    :param kwargs: Other signal arguments, unused.
    """
    logger.debug("prompt %s: tool round %s is answered", prompt_id(prompt), tool_round)


@receiver(llm_request_retried, dispatch_uid="llm_request_retried")
def handle_llm_request_retried(sender, provider_name: Optional[str], model: str, parameter: str, retry: str, **kwargs):
    """
    Log, at INFO, a request that a Provider's model rejected, and that the harness sent again.

    :param sender: The signal's sender.
    :param provider_name: The Provider's name.
    :param model: The model that rejected the request.
    :param parameter: What it rejected, e.g. ``temperature``.
    :param retry: How the request is sent again, e.g. ``default_temperature``.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider %s: model %s rejected %s, retrying: %s", provider_name, model, parameter, retry)


@receiver(llm_context_compacted, dispatch_uid="llm_context_compacted")
def handle_llm_context_compacted(
    sender,
    provider_name: Optional[str],
    model: str,
    prompt_id: Optional[int],
    trigger: str,
    tokens_before: int,
    tokens_after: int,
    summarized_messages: int,
    cleared_results: int,
    **kwargs,
):
    """
    Log, at INFO, a conversation that the harness compacted: its counts, never its text.

    :param sender: The signal's sender.
    :param provider_name: The Provider's name.
    :param model: The model of the request that was compacted.
    :param prompt_id: The chat session's Prompt id.
    :param trigger: Why, ``threshold`` or ``overflow``.
    :param tokens_before: The request's estimated tokens before.
    :param tokens_after: Its estimated tokens after.
    :param summarized_messages: How many messages the summary covers.
    :param cleared_results: How many tool results are cleared.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info(
        "Provider %s: compacted prompt %s for model %s (%s): about %s tokens to %s, %s messages summarized, "
        "%s tool results cleared",
        provider_name,
        prompt_id,
        model,
        trigger,
        tokens_before,
        tokens_after,
        summarized_messages,
        cleared_results,
    )


@receiver(llm_context_compaction_failed, dispatch_uid="llm_context_compaction_failed")
def handle_llm_context_compaction_failed(
    sender, provider_name: Optional[str], model: str, prompt_id: Optional[int], error: str, **kwargs
):
    """
    Log, at WARNING, a conversation that the harness failed to summarize, whose oldest turns are cut instead.

    :param sender: The signal's sender.
    :param provider_name: The Provider's name.
    :param model: The model that was to write the summary.
    :param prompt_id: The chat session's Prompt id.
    :param error: Why it failed.
    :param kwargs: Other signal arguments, not used.
    """
    logger.warning(
        "Provider %s: failed to summarize prompt %s with model %s, so its oldest turns are cut: %s",
        provider_name,
        prompt_id,
        model,
        error,
    )
