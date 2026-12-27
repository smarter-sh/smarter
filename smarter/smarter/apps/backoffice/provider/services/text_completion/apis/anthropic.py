"""
The api of Anthropic's v1/messages: Smarter's requests translated into it, and its answers out of it (ADR-045).

Smarter's conversations are in OpenAI's Chat Completions format. :class:`AnthropicMessagesApi` translates a request
into a Messages request, sends it with the ``anthropic`` package, and translates the answer into a ``ChatCompletion``:

- the system and developer messages become the request's ``system``;
- an assistant message's tool calls become ``tool_use`` blocks, and each tool message a ``tool_result`` block of
  the user's turn that follows, so that consecutive messages of one role become one turn, as the api requires;
- a function tool becomes a tool with an ``input_schema``. The tool choice ``none`` stays ``none``, and every other
  becomes ``auto``: Anthropic's current models reject a forced tool choice;
- ``max_completion_tokens`` becomes ``max_tokens``, which the api requires;
- the reasoning effort becomes ``output_config.effort``: OpenAI's ``none`` and ``minimal`` are Anthropic's ``low``;
- JSON mode, a ``response_format`` of ``json_object``, has no counterpart, since Anthropic's structured outputs need
  a schema. The request's own instructions ask for JSON, as OpenAI's JSON mode requires them to, and the answer's
  text is unwrapped from the markdown code fence that a model may put around it, so that it parses as JSON.

The temperature isn't sent: Anthropic's api rejects it, on every model, since its version 2026-10-21. Thinking is
left to the model's default, adaptive thinking. Its thinking blocks aren't kept in Smarter's conversation format, so
the api drops the model's earlier thinking from each later request.
"""

import re
import time
from http import HTTPStatus
from typing import Optional, Union, cast

import anthropic
from anthropic._constants import ANTHROPIC_API_VERSION
from anthropic.types import (
    Base64ImageSourceParam,
    ImageBlockParam,
    Message,
    MessageParam,
    TextBlockParam,
    ToolChoiceParam,
    ToolParam,
    ToolResultBlockParam,
    ToolUseBlockParam,
    URLImageSourceParam,
)
from openai.types.chat import ChatCompletionMessage
from openai.types.chat.chat_completion import ChatCompletion, Choice
from openai.types.chat.chat_completion_message_function_tool_call import (
    ChatCompletionMessageFunctionToolCall,
    Function,
)
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCallUnion,
)
from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.provider.egress import Httpx2ProviderTransport
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text
from smarter.lib.typing import SmarterDictType

from .base import (
    ProviderApi,
    ProviderRejection,
)
from .context_overflow import (
    context_overflow_of,
)

DEFAULT_MAX_TOKENS = 4096
"""The ``max_tokens`` of a request that names no token limit: Anthropic's api requires one."""

EFFORTS = {
    "none": "low",
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
}
"""OpenAI's reasoning efforts, and Anthropic's effort of each."""

SYSTEM_ROLES = (OpenAIMessageKeys.SYSTEM_MESSAGE_KEY, OpenAIMessageKeys.DEVELOPER_MESSAGE_KEY)
"""The roles whose messages become the request's ``system``."""

FINISH_REASONS = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "pause_turn": "stop",
    "max_tokens": "length",
    "model_context_window_exceeded": "length",
    "tool_use": "tool_calls",
    "refusal": "content_filter",
}
"""Anthropic's stop reasons, and the Chat Completions finish reason of each."""


DATA_URL = re.compile(r"^data:(?P<media_type>image/[a-z]+);base64,(?P<data>.+)$", re.DOTALL)
"""An image in a data url, e.g. ``data:image/png;base64,iVBORw0KG...``: its media type, and its base64 data."""

JSON_OBJECT = "json_object"
"""The type of the ``response_format`` of OpenAI's JSON mode."""

CODE_FENCE = re.compile(r"^```[a-z]*\n(?P<text>.*)\n```$", re.DOTALL)
"""
A markdown code fence around a whole text, whose group ``text`` is the text inside the fence.

The first line is three backticks, which a language such as ``json`` may follow, and the last line is three backticks.
"""

REJECTED_PARAMETER = re.compile(r"^(?P<parameter>[a-z_]+)(\.[\w.]+)?: ")
"""
The parameter that an Anthropic error message names first, as its group ``parameter``.

E.g. ``temperature`` in ``temperature: Input should be less than or equal to 1``.
"""

_http_client: Optional[anthropic.DefaultHttpxClient] = None


def http_client() -> anthropic.DefaultHttpxClient:
    """
    Return the httpx client of every request to an Anthropic api, with the egress transport (ADR-038).

    It is the Anthropic SDK's default client, made once per process and shared, as
    :func:`~smarter.apps.backoffice.provider.egress.provider_http_client` is for the OpenAI SDK.

    :returns: The client.
    """
    global _http_client  # pylint: disable=global-statement
    if _http_client is None:
        _http_client = anthropic.DefaultHttpxClient(transport=Httpx2ProviderTransport(), trust_env=False)
    return _http_client


def sdk_base_url(base_url: Optional[str]) -> Optional[str]:
    """
    Return a Provider's base url as the Anthropic SDK takes it: without its ``/v1``, which the SDK adds itself.

    :param base_url: The Provider's base url, e.g. ``https://api.anthropic.com/v1/``.
    :returns: The url, e.g. ``https://api.anthropic.com``, or None for the SDK's default.
    """
    if not base_url:
        return None
    url = base_url.rstrip("/")
    url = url.removesuffix("/v1")
    return url


def image_block(url: str) -> ImageBlockParam:
    """
    Return the image block of an image's url: its data, for a data url, or else the url itself.

    :param url: The image's url, or its data url.
    :returns: The block.
    """
    match = DATA_URL.match(url)
    if match is None:
        url_source: URLImageSourceParam = {"type": "url", "url": url}
        return {"type": "image", "source": url_source}
    base64_source: Base64ImageSourceParam = {
        "type": "base64",
        "media_type": match.group("media_type"),  # type: ignore[typeddict-item]
        "data": match.group("data"),
    }
    return {"type": "image", "source": base64_source}


def content_blocks(content) -> list[Union[TextBlockParam, ImageBlockParam]]:
    """
    Return the blocks of a user's message: its text, and each of its images.

    :param content: The message's content: a text, or a list of text and image parts.
    :returns: The blocks, without empty text.
    """
    if content is None:
        return []
    parts: list[SmarterDictType] = []
    if isinstance(content, str):
        parts.append({"type": "text", "text": content})
    else:
        for part in content:
            # a part of a list is a dict, e.g. {"type": "text", "text": "..."}; anything else is not a part.
            if isinstance(part, dict):
                parts.append(part)
    blocks: list[Union[TextBlockParam, ImageBlockParam]] = []
    for part in parts:
        if part.get("type") == "image_url":
            image_url: SmarterDictType = part.get("image_url") or {}
            blocks.append(image_block(image_url.get("url", "")))
            continue
        text = part.get("text") or ""
        if text:
            blocks.append({"type": "text", "text": text})
    return blocks


def tool_use_block(tool_call: SmarterDictType) -> ToolUseBlockParam:
    """
    Return the ``tool_use`` block of an assistant message's tool call.

    :param tool_call: The tool call: its id, and its function's name and arguments, a JSON object as a string.
    :returns: The block, whose input is the arguments, or an empty object when they aren't one.
    """
    function = tool_call.get("function") or {}
    arguments = function.get("arguments") or "{}"
    try:
        tool_input = json.loads(arguments)
    except ValueError:
        tool_input = {}
    if not isinstance(tool_input, dict):
        tool_input = {}
    block: ToolUseBlockParam = {
        "type": "tool_use",
        "id": tool_call.get(OpenAIMessageKeys.TOOL_CALL_ID_KEY, ""),
        "name": function.get("name", ""),
        "input": tool_input,
    }
    return block


def assistant_blocks(message: SmarterDictType) -> list:
    """
    Return the blocks of an assistant message: its text, then a ``tool_use`` block for each of its tool calls.

    :param message: The message.
    :returns: The blocks.
    """
    blocks: list = []
    text = content_text(message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY))
    if text:
        blocks.append({"type": "text", "text": text})
    tool_calls = message.get(OpenAIMessageKeys.TOOL_CALLS_KEY) or []
    for tool_call in tool_calls:
        blocks.append(tool_use_block(tool_call))
    return blocks


def tool_result_block(message: SmarterDictType) -> ToolResultBlockParam:
    """
    Return the ``tool_result`` block of a tool message.

    :param message: The tool message: the id of the call it answers, and its result.
    :returns: The block.
    """
    result = content_text(message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY))
    block: ToolResultBlockParam = {
        "type": "tool_result",
        "tool_use_id": message.get(OpenAIMessageKeys.TOOL_CALL_ID, ""),
        "content": result,
    }
    return block


def append_turn(turns: list[MessageParam], role: str, blocks: list) -> None:
    """
    Add a message's blocks to the conversation: to the last turn, if it is the same role's, or else as a new turn.

    Anthropic's api takes turns that alternate between the user and the assistant, so the tool messages that answer
    one assistant message, and a user's message after them, are one user turn.

    :param turns: The conversation's turns, which this changes.
    :param role: The message's role: ``user`` or ``assistant``.
    :param blocks: The message's blocks. An empty list adds nothing.
    """
    if not blocks:
        return
    if turns and turns[-1]["role"] == role:
        last_blocks = turns[-1]["content"]
        last_blocks.extend(blocks)  # type: ignore[union-attr]
        return
    # cast() tells mypy that this dict is a MessageParam: role is "user" or "assistant", as the caller passes it.
    turn = cast(MessageParam, {"role": role, "content": list(blocks)})
    turns.append(turn)


def translated_messages(messages: list[SmarterDictType]) -> tuple[str, list[MessageParam]]:
    """
    Translate a Chat Completions conversation into Anthropic's: its system prompt, and its turns.

    :param messages: The conversation's messages.
    :returns: The system prompt, the system and developer messages joined, and the turns.
    """
    system_texts: list[str] = []
    turns: list[MessageParam] = []
    for message in messages:
        role = message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY)
        content = message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY)
        if role in SYSTEM_ROLES:
            system_texts.append(content_text(content))
        elif role == OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
            append_turn(turns, "assistant", assistant_blocks(message))
        elif role == OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            append_turn(turns, "user", [tool_result_block(message)])
        else:
            append_turn(turns, "user", content_blocks(content))
    system = "\n\n".join(text for text in system_texts if text)
    return system, turns


def translated_tool(tool: SmarterDictType) -> ToolParam:
    """
    Translate an OpenAI function tool into an Anthropic tool.

    :param tool: The tool: its function's name, description and JSON Schema of its parameters.
    :returns: The tool, whose input schema is the parameters, or an empty object's when it has none.
    """
    function = tool.get("function") or {}
    input_schema = function.get("parameters") or {"type": "object", "properties": {}}
    translated: ToolParam = {"name": function.get("name", ""), "input_schema": input_schema}
    description = function.get("description")
    if description:
        translated["description"] = description
    return translated


def translated_tool_choice(tool_choice) -> ToolChoiceParam:
    """
    Translate OpenAI's tool choice into Anthropic's: ``none`` stays ``none``, and every other choice is ``auto``.

    Anthropic's current models reject a forced tool choice, ``any`` or one tool, so ``required`` and one function
    become ``auto``, and the LLMClient's instructions say which tool to call.

    :param tool_choice: ``auto``, ``none``, ``required``, or one function, e.g.
        ``{"type": "function", "function": {"name": "get_weather"}}``.
    :returns: Anthropic's tool choice.
    """
    if tool_choice == "none":
        return {"type": "none"}
    return {"type": "auto"}


def messages_request(completions_kwargs: SmarterDictType) -> SmarterDictType:
    """
    Translate a Chat Completions request into a Messages request.

    :param completions_kwargs: The keyword arguments of ``openai.chat.completions.create()``.
    :returns: The keyword arguments of ``anthropic.Anthropic().messages.create()``, which are also its JSON body.
    """
    system, turns = translated_messages(completions_kwargs.get(_InternalKeys.MESSAGES_KEY) or [])
    max_tokens = completions_kwargs.get(_InternalKeys.MAX_COMPLETION_TOKENS_KEY) or DEFAULT_MAX_TOKENS
    request: SmarterDictType = {
        "model": completions_kwargs.get(_InternalKeys.MODEL_KEY),
        "max_tokens": max_tokens,
        "messages": turns,
    }
    if system:
        request["system"] = system
    effort = EFFORTS.get(completions_kwargs.get(_InternalKeys.REASONING_EFFORT_KEY) or "")
    if effort is not None:
        request["output_config"] = {"effort": effort}
    tools = completions_kwargs.get(_InternalKeys.TOOLS_KEY) or []
    if tools:
        request["tools"] = [translated_tool(tool) for tool in tools]
        request["tool_choice"] = translated_tool_choice(completions_kwargs.get(_InternalKeys.TOOL_CHOICE))
    return request


def asks_for_json(completions_kwargs: SmarterDictType) -> bool:
    """
    Return whether a request is in OpenAI's JSON mode: its ``response_format`` is ``{"type": "json_object"}``.

    :param completions_kwargs: The keyword arguments of ``openai.chat.completions.create()``.
    :returns: Whether the answer must be a JSON object.
    """
    response_format = completions_kwargs.get(_InternalKeys.RESPONSE_FORMAT_KEY)
    if not isinstance(response_format, dict):
        return False
    is_json_object = response_format.get("type") == JSON_OBJECT
    return is_json_object


def unfenced(text: str) -> str:
    """
    Return a text without the markdown code fence around it, if it has one.

    :param text: The text, e.g. a JSON object inside a fence that opens with three backticks and ``json``.
    :returns: The text inside the fence, or the whole text, stripped of surrounding whitespace.
    """
    stripped = text.strip()
    match = CODE_FENCE.match(stripped)
    if match is None:
        return stripped
    inside = match.group("text").strip()
    return inside


def tool_call_of(block) -> ChatCompletionMessageFunctionToolCall:
    """
    Translate a ``tool_use`` block of an answer into a Chat Completions tool call.

    :param block: The block.
    :returns: The tool call, whose arguments are the block's input as a JSON string.
    """
    arguments = json.dumps(block.input)
    function = Function(name=block.name, arguments=arguments)
    tool_call = ChatCompletionMessageFunctionToolCall(id=block.id, type="function", function=function)
    return tool_call


def chat_completion_of(message: Message) -> ChatCompletion:
    """
    Translate a Messages answer into a ``ChatCompletion``.

    :param message: The answer.
    :returns: The completion: one choice, whose content is the answer's text blocks, joined, and whose tool calls
        are its ``tool_use`` blocks. Its usage counts the cached input tokens as prompt tokens.
    """
    texts: list[str] = []
    # the message takes a list of every kind of tool call; this one holds function calls only.
    tool_calls: list[ChatCompletionMessageToolCallUnion] = []
    for block in message.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "tool_use":
            tool_calls.append(tool_call_of(block))
    content = "".join(texts) or None
    chat_message = ChatCompletionMessage(role="assistant", content=content, tool_calls=tool_calls or None)
    finish_reason = FINISH_REASONS.get(message.stop_reason or "", "stop")
    choice = Choice(index=0, finish_reason=finish_reason, message=chat_message)  # type: ignore[arg-type]
    usage = message.usage
    cache_writes = usage.cache_creation_input_tokens or 0
    cache_reads = usage.cache_read_input_tokens or 0
    prompt_tokens = usage.input_tokens + cache_writes + cache_reads
    completion_usage = CompletionUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=usage.output_tokens,
        total_tokens=prompt_tokens + usage.output_tokens,
    )
    completion = ChatCompletion(
        id=message.id,
        object="chat.completion",
        created=int(time.time()),
        model=message.model,
        choices=[choice],
        usage=completion_usage,
    )
    return completion


def error_message_of(error: anthropic.APIStatusError) -> str:
    """
    Return the message of an Anthropic error response: its body's ``error.message``, or the SDK's own message.

    :param error: The error response.
    :returns: The message.
    """
    body = error.body
    if isinstance(body, dict):
        details = body.get("error")
        if isinstance(details, dict) and details.get("message"):
            return str(details["message"])
    return error.message


def rejected_parameter_of(message: str) -> Optional[str]:
    """
    Return the request parameter that an Anthropic error message names first, if any.

    :param message: The message, e.g. ``temperature: Input should be less than or equal to 1``.
    :returns: The parameter, e.g. ``temperature``, or None.
    """
    match = REJECTED_PARAMETER.match(message)
    if match is None:
        return None
    return match.group("parameter")


class AnthropicMessagesApi(ProviderApi):
    """
    The api of Anthropic's v1/messages, for one Provider.

    :param base_url: The Provider's base url, e.g. ``https://api.anthropic.com``.
    :param api_key: The Provider's api key.
    :param timeout: How long one request may take, in seconds, or None for the SDK's default.
    :param max_retries: How many times a failed request is sent again, or None for the SDK's default.
    """

    def client(self) -> anthropic.Anthropic:
        """
        Return a client of the Provider's api, which sends its requests through the egress transport (ADR-038).

        :returns: The client, with this api's timeout and retries.
        """
        client = anthropic.Anthropic(
            api_key=self.api_key,
            base_url=sdk_base_url(self.base_url),
            http_client=http_client(),
            **self.client_options(),
        )
        return client

    @property
    def request_url(self) -> Optional[str]:
        """
        Return the url of the Provider's messages, e.g. ``https://api.anthropic.com/v1/messages``.

        :returns: The url, or None without a base url, when the SDK uses its own.
        """
        root_url = sdk_base_url(self.base_url)
        if root_url is None:
            return None
        return f"{root_url}/v1/messages"

    def complete(self, completions_kwargs: SmarterDictType) -> ChatCompletion:
        """
        Translate a request into a Messages request, send it, and translate the answer into a ``ChatCompletion``.

        :param completions_kwargs: The keyword arguments of ``openai.chat.completions.create()``.
        :returns: The answer. In JSON mode, its content is unwrapped from a code fence, see :func:`unfenced`.
        :raises anthropic.AnthropicError: If the Provider rejects or fails the request.
        """
        request = messages_request(completions_kwargs)
        message = self.client().messages.create(**request)
        completion = chat_completion_of(message)
        answer = completion.choices[0].message
        if asks_for_json(completions_kwargs) and answer.content:
            answer.content = unfenced(answer.content)
        return completion

    def auth_headers(self) -> dict[str, str]:
        """
        Return the headers of Anthropic's api: the api key's, and the version of the api that Smarter speaks.

        Both come from the SDK, so that they are the ones that :meth:`complete` sends: the SDK's client builds the
        api key's header (a bearer token, in SDK 2.x), and ``ANTHROPIC_API_VERSION`` is the api version that it speaks.

        :returns: The api key's header and ``anthropic-version``, or an empty dictionary when there is no api key.
        """
        headers: dict[str, str] = {}
        if not self.api_key:
            return headers
        client = self.client()
        # client.auth_headers is the header that the SDK authenticates with, built from the client's api_key.
        headers.update(client.auth_headers)
        headers["anthropic-version"] = ANTHROPIC_API_VERSION
        return headers

    def request_body(self, completions_kwargs: SmarterDictType) -> SmarterDictType:
        """
        Return the JSON body of the Messages request that :meth:`complete` sends.

        :param completions_kwargs: The request.
        :returns: The body.
        """
        body = messages_request(completions_kwargs)
        return body

    def rejection_of(self, error: BaseException) -> Optional[ProviderRejection]:
        """
        Describe an error of the ``anthropic`` package: the Provider's status and message, and what it rejected.

        :param error: The error.
        :returns: Its description, or None if it isn't the ``anthropic`` package's.
        """
        if isinstance(error, anthropic.APIStatusError):
            message = error_message_of(error)
            status_code = int(error.status_code)
            overflow = context_overflow_of(status_code, message)
            return ProviderRejection(
                status_code=status_code,
                message=message,
                parameter=rejected_parameter_of(message),
                exceeds_context_window=overflow is not None,
                context_window=overflow.context_window if overflow is not None else None,
            )
        if isinstance(error, anthropic.APITimeoutError):
            message = f"The LLM provider did not respond in time: {error}"
            return ProviderRejection(status_code=HTTPStatus.GATEWAY_TIMEOUT.value, message=message)
        if isinstance(error, anthropic.APIConnectionError):
            message = f"Could not connect to the LLM provider: {error}"
            return ProviderRejection(status_code=HTTPStatus.BAD_GATEWAY.value, message=message)
        if isinstance(error, anthropic.AnthropicError):
            return ProviderRejection(status_code=HTTPStatus.BAD_GATEWAY.value, message=str(error))
        return None


__all__ = ["AnthropicMessagesApi"]
