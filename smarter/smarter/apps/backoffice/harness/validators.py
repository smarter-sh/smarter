"""
The checks of a prompt's request body before the harness reads it: its messages, temperature and token limit.

:mod:`smarter.apps.backoffice.harness.utils` calls them while it decodes a request
(:func:`~smarter.apps.backoffice.harness.utils.get_request_body`). Each raises
:class:`~smarter.common.exceptions.SmarterValueError` with a message for the client, e.g. a temperature outside 0 to
1, or a message without content that isn't an assistant's tool calls. :func:`validate_completion_request` and
:func:`validate_embedding_request` check a whole legacy request, of the OpenAI Lambda functions that Smarter grew
out of.
"""

from typing import Any, cast

from smarter.apps.backoffice.provider.services.text_completion.const import (
    OpenAIEndPoint,
    OpenAIObjectTypes,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    role_of,
    tool_calls_of,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys

####################################################################################################
# Legacy openai validators
####################################################################################################


def validate_temperature(temperature: Any) -> None:
    """Ensure that temperature is a float between 0 and 1."""
    try:
        float_temperature = float(temperature)
        if float_temperature < 0 or float_temperature > 1:
            raise SmarterValueError("temperature should be between 0 and 1")
    except SmarterValueError as exc:
        raise SmarterValueError("Temperature must be a float") from exc


def validate_max_completion_tokens(max_completion_tokens: Any) -> None:
    """Ensure that max_completion_tokens is an int between 1 and 2048."""
    if not isinstance(max_completion_tokens, int):
        raise TypeError("max_completion_tokens should be an int")

    if max_completion_tokens < 1 or max_completion_tokens > 2048:
        raise SmarterValueError("max_completion_tokens should be between 1 and 2048")


def validate_endpoint(end_point: Any) -> None:
    """Ensure that end_point is a valid endpoint based on the OpenAIEndPoint enum."""
    if not isinstance(end_point, str):
        raise TypeError(f"Invalid end_point '{end_point}'. end_point should be a string.")

    if end_point not in OpenAIEndPoint.all_endpoints:
        raise SmarterValueError(f"Invalid end_point {end_point}. Should be one of {OpenAIEndPoint.all_endpoints}")


def validate_object_types(object_type: Any) -> None:
    """Ensure that object_type is a valid object type based on the OpenAIObjectTypes enum."""
    if not isinstance(object_type, str):
        raise TypeError(f"Invalid object_type '{object_type}'. object_type should be a string.")

    if object_type not in OpenAIObjectTypes.all_object_types:
        raise SmarterValueError(
            f"Invalid object_type {object_type}. Should be one of {OpenAIObjectTypes.all_object_types}"
        )


def validate_request_body(request_body) -> None:
    """See openai.chat.completion.request.json."""
    if not isinstance(request_body, dict):
        raise TypeError("request body should be a dict")


def validate_messages(request_body):
    """See openai.chat.completion.request.json."""
    if "messages" not in request_body:
        raise SmarterValueError("dict key 'messages' was not found in request body object")
    messages = request_body["messages"]
    if not isinstance(messages, list):
        raise SmarterValueError("dict key 'messages' should be a JSON list")
    for message in messages:
        if not isinstance(message, dict):
            raise SmarterValueError(f"invalid object type {type(message)} {message} found in messages list {messages}")
        if "role" not in message:
            raise SmarterValueError(f"dict key 'role' not found in message {json.dumps(message)}")
        if message[OpenAIMessageKeys.MESSAGE_ROLE_KEY] not in OpenAIMessageKeys.client_roles:
            raise SmarterValueError(
                f"invalid role {message['role']} found in message {json.dumps(message)}. "
                f"Should be one of {sorted(OpenAIMessageKeys.client_roles)}"
            )
        if "content" not in message and not is_tool_call_message(message):
            raise SmarterValueError(f"dict key 'content' not found in message {json.dumps(message)}")


def is_tool_call_message(message: dict) -> bool:
    """
    Whether the message is an assistant message that calls tools.

    As in the OpenAI chat completion api, such a message may omit its ``content``, or set it to
    null. Every other message must have a ``content``.

    :param message: A message of the request body's ``messages``.
    :returns: True if the message is an assistant message with ``tool_calls``.
    """
    # the request's JSON, read as the thread message that it is about to become.
    thread_message = cast(SmarterThreadMessage, message)
    if role_of(thread_message) != OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
        return False
    tool_calls = tool_calls_of(thread_message)
    return bool(tool_calls)


def validate_completion_request(request_body, version: str = "v1") -> None:
    """
    Validate a chat completion request body.

    See openai.chat.completion.request.json.

    :param request_body: The decoded request body.
    :param version: The api version. For ``v1``, the body must also contain ``model``,
        ``temperature`` and ``max_completion_tokens``.
    :raises TypeError: If the request body is not a dict.
    :raises SmarterValueError: If ``messages`` is missing or invalid, or a key that ``version``
        requires is missing.
    """

    validate_request_body(request_body=request_body)
    validate_messages(request_body=request_body)

    if version == "v1":
        if "model" not in request_body:
            raise SmarterValueError("dict key 'model' not found in request body object")
        if "temperature" not in request_body:
            raise SmarterValueError("dict key 'temperature' not found in request body object")
        if "max_completion_tokens" not in request_body:
            raise SmarterValueError("dict key 'max_completion_tokens' not found in request body object")


def validate_embedding_request(request_body) -> None:
    """See openai.embedding.request.json."""
    validate_request_body(request_body=request_body)
    if "input_text" not in request_body:
        raise SmarterValueError("dict key 'input_text' not found in request body object")
