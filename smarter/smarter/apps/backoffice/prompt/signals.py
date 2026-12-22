# pylint: disable=W0613,C0115
"""Signals for prompt app."""

from django.dispatch import Signal

# chat completion (aka text completion) signals
chat_request = Signal()
chat_response = Signal()
chat_tool_called = Signal()
chat_plugin_called = Signal()
chat_response_failure = Signal()

llm_provider_initialized = Signal()
llm_tool_presented = Signal()
llm_tool_requested = Signal()
llm_tool_responded = Signal()
llm_tool_confirmation_requested = Signal()
llm_tool_confirmation_answered = Signal()

# prompt signals
prompt_started = Signal()
prompt_finished = Signal()
prompt_session_invoked = Signal()
prompt_config_invoked = Signal()
