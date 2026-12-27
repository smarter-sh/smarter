# pylint: disable=duplicate-code
# pylint: disable=E1101
"""
The harness's helpers for a prompt's request and response, and for the conversation that it sends the LLM.

The harness (:mod:`smarter.apps.backoffice.harness`) uses them at each end of a
prompt:

- :func:`get_request_body` decodes a prompt's request body, which may be JSON, a dictionary or base64, and checks it
  with :mod:`.validators`; :func:`parse_request` returns its messages and the text of its latest user message;
- :func:`get_content_for_role` returns the latest message of a role, e.g. the system prompt;
- :func:`pair_tool_messages` pairs each tool call with its tool reply, as the LLM providers require, and
  :func:`cap_message_history` drops the oldest turns of a conversation that is longer than the harness sends
  (:func:`message_characters` measures a message);
- :func:`prompt_id` returns the id that a log shows for a prompt;
- :func:`http_response_factory` and :func:`exception_response_factory` build the prompt's response, or its error
  response, in the shape that the prompt api returns.

Its logger writes only while the ``PROMPT_LOGGING`` waffle switch is on.
"""

import base64
import sys  # libraries for error management
import traceback  # libraries for error management
from collections.abc import Sequence
from typing import Optional, Union, cast

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
    tool_call_id_of,
    tool_calls_of,
    with_tool_calls,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import (  # library for interacting with JSON data https://www.json.org/json-en.html
    json,
    logging,
)
from smarter.lib.django import waffle
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text
from smarter.lib.typing import SmarterDictType

from .validators import (
    validate_endpoint,
    validate_max_completion_tokens,
    validate_messages,
    validate_object_types,
    validate_request_body,
    validate_temperature,
)


def should_log(level):
    """
    Return whether this module logs: while the ``PROMPT_LOGGING`` waffle switch is on.

    :param level: The level of the log entry, unused.
    :returns: True if the switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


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


def http_response_factory(status: int, body, debug_mode: bool = False) -> Union[list, SmarterDictType]:
    """
    Return a prompt's response, or its error, in the shape that the prompt api returns.

    The shape is that of an AWS Lambda function behind API Gateway, from which Smarter grew. The body is a JSON string
    inside it:

    .. code-block:: python

        http_response_factory(status=200, body={"answer": 42})
        # {
        #     "isBase64Encoded": False,
        #     "statusCode": 200,
        #     "headers": {"Content-Type": "application/json"},
        #     "body": '{"answer": 42}',
        # }

    A body that can't be serialized to JSON becomes its string form. The body of any status but 200 is logged as an
    error.

    :param status: The HTTP status.
    :param body: The response, or for an error, a description that the client may read.
    :param debug_mode: Whether to log the response.
    :returns: The response.
    :raises SmarterValueError: If the status isn't between 100 and 599.
    """
    if status < 100 or status > 599:
        raise SmarterValueError(f"Invalid HTTP response code received: {status}")

    retval = {
        "isBase64Encoded": False,
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
    }

    if status != 200:
        logger.error("Error: %s", body)

    if debug_mode:
        retval["body"] = body
        # log our output to the CloudWatch log for this Lambda
        logger.info(json.dumps({"retval": retval}))

    try:
        # see https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html
        retval["body"] = json.dumps(body)
    except (TypeError, ValueError) as exc:
        logger.error("Failed to serialize response body: %s", exc)
        retval["body"] = str(body)
    return retval


def exception_response_factory(
    exception, request_meta_data: Optional[SmarterDictType] = None
) -> Union[list, SmarterDictType]:
    """
    Return the description of an exception that is being handled, with its stack trace.

    Call it inside an ``except`` block, since the stack trace is that of the exception being handled.

    :param exception: The exception, whose text becomes the ``error``.
    :param request_meta_data: The settings of the request that failed, to include in the description.
    :returns: A dictionary with the keys ``request_meta_data``, ``error`` and ``description``, which is the stack trace.
    """

    exc_info = sys.exc_info()
    retval = {
        "request_meta_data": request_meta_data,
        "error": str(exception),
        "description": "".join(traceback.format_exception(*exc_info)),
    }

    return retval


def _decode_request_body(data) -> SmarterDictType:
    """
    Return a request's body as a dictionary, decoding it from JSON if it is text.

    Base64 is decoded only for an object that has an ``isBase64Encoded`` attribute. A dictionary with a key of that name
    has no such attribute, so it is taken to be the body itself.

    :param data: The body: a dictionary, or JSON as a string or bytes.
    :returns: The body.
    :raises SmarterValueError: If the body isn't valid JSON, or is of a type that JSON can't be read from.
    """
    if hasattr(data, "isBase64Encoded") and bool(data["isBase64Encoded"]):
        # pylint: disable=line-too-long
        #  https://stackoverflow.com/questions/9942594/unicodeencodeerror-ascii-codec-cant-encode-character-u-xa0-in-position-20
        #  https://stackoverflow.com/questions/53340627/typeerror-expected-bytes-like-object-not-str
        request_body = str(data["body"]).encode("ascii")
        request_body = base64.b64decode(request_body)
    else:
        request_body = data

    if not isinstance(request_body, dict):
        try:
            request_body = json.loads(request_body)
        except json.JSONDecodeError as exc:
            raise SmarterValueError(f"Invalid JSON request body: {exc}") from exc
        except TypeError as exc:
            raise SmarterValueError(f"Invalid request body type: {exc}") from exc
    return request_body


def _validate_optional_fields(request_body: SmarterDictType) -> None:
    """
    Check the body's temperature, max_completion_tokens, end_point and object_type, if it has them as attributes.

    A dictionary has keys rather than attributes, so for the dictionary that :func:`_decode_request_body` returns,
    nothing is checked. The harness reads these settings from the LLMClient, not from the request.

    :param request_body: The request's body.
    :raises SmarterValueError: If one of the fields is invalid.
    :raises TypeError: If one of the fields has the wrong type.
    """
    if hasattr(request_body, "temperature"):
        temperature = request_body["temperature"]
        validate_temperature(temperature=temperature)

    if hasattr(request_body, "max_completion_tokens"):
        max_completion_tokens = request_body["max_completion_tokens"]
        validate_max_completion_tokens(max_completion_tokens=max_completion_tokens)

    if hasattr(request_body, "end_point"):
        end_point = request_body["end_point"]
        validate_endpoint(end_point=end_point)

    if hasattr(request_body, "object_type"):
        object_type = request_body["object_type"]
        validate_object_types(object_type=object_type)


def get_request_body(data) -> SmarterDictType:
    """
    Return a prompt's request body as a dictionary, once it is decoded and its messages are checked.

    An assistant message that only calls tools may omit its ``content``. It is given one of None, so that code that
    reads the messages can rely on the key.

    .. code-block:: python

        get_request_body('{"messages": [{"role": "user", "content": "Hello, World!"}]}')
        # {"messages": [{"role": "user", "content": "Hello, World!"}]}

    :param data: The body: a dictionary, or JSON as a string or bytes.
    :returns: The body.
    :raises SmarterValueError: If the body isn't valid JSON, or one of its messages is invalid.
    :raises TypeError: If the JSON isn't an object.
    """
    request_body = _decode_request_body(data)

    validate_request_body(request_body=request_body)

    _validate_optional_fields(request_body)

    validate_messages(request_body=request_body)
    # an assistant message that only calls tools may omit its content. The rest of the
    # pipeline reads every message's content, so it is null, as OpenAI returns it.
    for message in request_body["messages"]:
        message.setdefault("content", None)
    return request_body


def parse_request(request_body: SmarterDictType) -> tuple[list[SmarterThreadMessage], str]:
    """
    Return a request body's messages, and the text of its latest user message.

    :param request_body: The request body, which :func:`get_request_body` validated.
    :returns: The messages, and the input text: the body's ``input_text``, or else the latest user message's content.
    :raises SmarterValueError: If the body has no messages, or a message is not a dict with a role and a content.
    """
    raw_messages = request_body.get("messages")
    input_text: Optional[str] = request_body.get("input_text")

    if not raw_messages and not input_text:
        raise SmarterValueError("A value for either messages or input_text is required")
    if raw_messages is not None and not isinstance(raw_messages, list):
        try:
            raw_messages = json.loads(raw_messages)
        except json.JSONDecodeError as exc:
            raise SmarterValueError(f"Invalid JSON messages: {exc}") from exc

    if not isinstance(raw_messages, list):
        raise SmarterValueError("Messages must be a list")
    for message in raw_messages:
        if not isinstance(message, dict):
            raise SmarterValueError("Each message must be a dictionary")
        if "role" not in message or "content" not in message:
            raise SmarterValueError("Each message must contain 'role' and 'content' keys")
    # validated above: each message has a role and a content, as a thread's messages do.
    messages = cast(list[SmarterThreadMessage], raw_messages)

    if not input_text:
        # we need to extract the most recent prompt for the user role
        input_text = get_content_for_role(messages, OpenAIMessageKeys.USER_MESSAGE_KEY)

    return messages, input_text or ""


def get_content_for_role(messages: Sequence[SmarterThreadMessage], role: str) -> Optional[str]:
    """
    Return the text of the most recent message of a role.

    :param messages: The messages.
    :param role: The role to look for, e.g. ``user``.
    :returns: The text of the last message with that role (None if that message has no content), or an empty string if
        no message has that role.
    """
    for message in reversed(messages):
        if role_of(message) == role:
            content = content_of(message)
            if content is None:
                return None
            return content_text(content)
    return ""


def pair_tool_messages(messages: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Return the messages with every tool call paired with its tool reply, as OpenAI requires.

    The OpenAI chat completions API refuses, with a 400, a ``tool`` message that does not answer a
    ``tool_calls`` entry of the assistant message immediately before it, and an assistant ``tool_calls``
    entry that no ``tool`` message answers. A message thread can break this rule when it comes from a
    client, such as the chat window, that keeps the tool replies but not the assistant's ``tool_calls``,
    which happens when the prompt history has not been persisted yet. So:

    - a ``tool`` message is kept only if it answers a tool call of the preceding assistant message.
    - a tool call that no ``tool`` message answers is removed from its assistant message.

    The messages themselves are not modified: an assistant message that changes is copied.

    :param messages: The message thread.
    :returns: The message thread, in which every tool call is paired with its reply.
    """
    retval: list[SmarterThreadMessage] = []
    i = 0
    while i < len(messages):
        message = messages[i]
        if role_of(message) == OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            # an orphan: it does not follow an assistant message with tool calls.
            logger.warning("removed a tool message without a tool call: %s", tool_call_id_of(message))
            i += 1
            continue
        tool_calls = tool_calls_of(message)
        if not tool_calls:
            retval.append(message)
            i += 1
            continue

        # the tool messages that immediately follow the assistant message
        j = i + 1
        replies: list[SmarterThreadMessage] = []
        while j < len(messages) and role_of(messages[j]) == OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            replies.append(messages[j])
            j += 1
        call_ids = [call["id"] for call in tool_calls]
        answering = []
        for reply in replies:
            if tool_call_id_of(reply) in call_ids:
                answering.append(reply)
        answered = {tool_call_id_of(reply) for reply in answering}
        paired_calls = [call for call in tool_calls if call["id"] in answered]
        if len(paired_calls) != len(tool_calls):
            logger.warning("removed %s tool calls without a tool message", len(tool_calls) - len(paired_calls))
            message = with_tool_calls(message, paired_calls)
        retval.append(message)
        retval.extend(answering)
        i = j
    return retval


def message_characters(message: SmarterThreadMessage) -> int:
    """
    Return the size of a message, in characters: its content and its tool calls.

    :param message: A message of a thread.
    :returns: The number of characters.
    """
    content = content_of(message)
    if isinstance(content, str):
        size = len(content)
    elif content:
        size = len(json.dumps(list(content)))
    else:
        size = 0
    tool_calls = tool_calls_of(message)
    if tool_calls:
        size += len(json.dumps(tool_calls))
    return size


def cap_message_history(messages: list[SmarterThreadMessage], max_characters: int) -> list[SmarterThreadMessage]:
    """
    Return the messages without the oldest turns of the conversation, so that they fit in ``max_characters``.

    A turn is a ``user`` message and every message that follows it until the next ``user`` message,
    e.g. the assistant's tool calls, their ``tool`` replies and its answer. Whole turns are left out, so
    every tool call stays paired with its reply. The ``system`` messages and the latest turn are always
    kept, even if they alone are longer than ``max_characters``.

    The messages themselves are not modified, and the list is a new one if any turn is left out.

    :param messages: The message thread, oldest first.
    :param max_characters: The most characters of content and tool calls to keep. See :func:`message_characters`.
    :returns: The message thread, without its oldest turns if it was too long.
    """
    total = sum(message_characters(message) for message in messages)
    if total <= max_characters:
        return messages
    turn_starts = [i for i, message in enumerate(messages) if role_of(message) == OpenAIMessageKeys.USER_MESSAGE_KEY]
    if len(turn_starts) < 2:
        return messages

    # leave out the messages before each later turn's start, oldest first, until the rest fit.
    cut = 0
    dropped = 0
    for start in turn_starts[1:]:
        dropped += sum(
            message_characters(message)
            for message in messages[cut:start]
            if role_of(message) != OpenAIMessageKeys.SYSTEM_MESSAGE_KEY
        )
        cut = start
        if total - dropped <= max_characters:
            break
    retval = [
        message
        for i, message in enumerate(messages)
        if i >= cut or role_of(message) == OpenAIMessageKeys.SYSTEM_MESSAGE_KEY
    ]
    logger.info(
        "left out %s of %s messages, %s of %s characters, to fit in %s characters",
        len(messages) - len(retval),
        len(messages),
        dropped,
        total,
        max_characters,
    )
    return retval
