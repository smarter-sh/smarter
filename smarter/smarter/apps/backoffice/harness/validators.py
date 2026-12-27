"""
The checks of the body of a prompt's request, before the harness reads it.

A check returns nothing for a valid value. For an invalid one, it raises
:class:`~smarter.common.exceptions.SmarterValueError`, or ``TypeError`` for a value of the wrong type, with a message
that tells the client what to correct.

- :func:`validate_request_body` and :func:`validate_messages` check every prompt's body.
  :func:`~smarter.apps.backoffice.harness.utils.get_request_body` calls them.
- :func:`validate_completion_request` and :func:`validate_embedding_request` check a whole request of the OpenAI Lambda
  functions that Smarter grew out of. Only their tests call them.
"""

from typing import cast

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    role_of,
    tool_calls_of,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys


def validate_request_body(request_body) -> None:
    """
    Check that a request's body is a dictionary.

    :param request_body: The decoded body.
    :raises TypeError: If it isn't a dictionary.
    """
    if not isinstance(request_body, dict):
        raise TypeError("request body should be a dict")


def validate_messages(request_body):
    """
    Check the messages of a request's body.

    Each message must be a dictionary with a ``role`` that a client may send and a ``content``. An assistant message
    that calls tools may omit its ``content``. For example, this body is valid:

    .. code-block:: python

        validate_messages({"messages": [{"role": "user", "content": "Hello, World!"}]})

    :param request_body: The request's body.
    :raises SmarterValueError: If ``messages`` is missing or isn't a list, or if one of the messages is invalid.
    """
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
    Return whether a message is an assistant message that calls tools.

    As in the OpenAI chat completion api, such a message may omit its ``content``, or set it to null. Every other
    message must have a ``content``.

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
    Check the body of a chat completion request.

    See openai.chat.completion.request.json.

    :param request_body: The decoded request body.
    :param version: The api version. For ``v1``, the body must also contain ``model``, ``temperature`` and
        ``max_completion_tokens``.
    :raises TypeError: If the request body is not a dict.
    :raises SmarterValueError: If ``messages`` is missing or invalid, or a key that ``version`` requires is missing.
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
    """
    Check the body of an embedding request, which must have the text to embed as its ``input_text``.

    :param request_body: The decoded body.
    :raises TypeError: If the body isn't a dictionary.
    :raises SmarterValueError: If ``input_text`` is missing.
    """
    validate_request_body(request_body=request_body)
    if "input_text" not in request_body:
        raise SmarterValueError("dict key 'input_text' not found in request body object")
