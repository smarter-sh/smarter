"""
Build the openai package's chat types from plain text, and read their text back.

Smarter never writes the OpenAI protocol's JSON by hand: a message, a content part or a chat
completion is built with the openai package's own types (the ``...Param`` TypedDicts for what is
sent, the Pydantic models for what comes back), so that a change to the protocol, or a deprecated
field, shows up in the type checkers rather than as code that quietly stops working. These
helpers build the common ones from text. See ADR-031.
"""

from collections.abc import Iterable, Mapping
from typing import Union, cast

from openai.types.chat import (
    ChatCompletion,
    ChatCompletionAssistantMessageParam,
    ChatCompletionContentPartParam,
    ChatCompletionContentPartTextParam,
    ChatCompletionMessage,
    ChatCompletionSystemMessageParam,
    ChatCompletionToolMessageParam,
    ChatCompletionUserMessageParam,
)
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_assistant_message_param import (
    ContentArrayOfContentPart,
)
from pydantic import JsonValue, TypeAdapter

MessageContent = Union[
    str,
    Iterable[ChatCompletionContentPartParam],
    Iterable[ChatCompletionContentPartTextParam],
    Iterable[ContentArrayOfContentPart],
    None,
]
"""A message's content, as the openai types of every role allow it: text, a list of parts, or nothing."""


def text_part(text: str) -> ChatCompletionContentPartTextParam:
    """
    Return a text part of a message's content.

    :param text: The text.
    :returns: The part.
    """
    part = ChatCompletionContentPartTextParam(type="text", text=text)
    return part


def system_message(text: str) -> ChatCompletionSystemMessageParam:
    """
    Return a system message.

    :param text: The system prompt.
    :returns: The message.
    """
    message = ChatCompletionSystemMessageParam(role="system", content=text)
    return message


def assistant_message(text: str) -> ChatCompletionAssistantMessageParam:
    """
    Return an assistant message whose content is a text.

    :param text: The assistant's text.
    :returns: The message.
    """
    message = ChatCompletionAssistantMessageParam(role="assistant", content=text)
    return message


def assistant_message_of(message: ChatCompletionMessage) -> ChatCompletionAssistantMessageParam:
    """
    Return the assistant message of a chat completion's reply, as it is sent back to the model with the conversation.

    The openai package types a reply (:class:`~openai.types.chat.ChatCompletionMessage`, a model) and the
    message that repeats it in a later request (:class:`~openai.types.chat.ChatCompletionAssistantMessageParam`,
    a TypedDict) separately, without a conversion, and the reply's JSON is the message's shape.

    :param message: The reply.
    :returns: The assistant message.
    """
    fields = message.model_dump(mode="json")
    assistant = cast(ChatCompletionAssistantMessageParam, fields)
    return assistant


def user_message(text: str) -> ChatCompletionUserMessageParam:
    """
    Return a user message whose content is a text.

    :param text: The user's text.
    :returns: The message.
    """
    message = ChatCompletionUserMessageParam(role="user", content=text)
    return message


def user_message_of_parts(texts: list[str]) -> ChatCompletionUserMessageParam:
    """
    Return a user message with one text part per text.

    :param texts: The texts.
    :returns: The message.
    """
    parts = [text_part(text) for text in texts]
    message = ChatCompletionUserMessageParam(role="user", content=parts)
    return message


def tool_message(content: str, tool_call_id: str = "") -> ChatCompletionToolMessageParam:
    """
    Return a tool message: a tool's result, as the LLM reads it.

    :param content: The tool's result.
    :param tool_call_id: The id of the tool call that it answers, if there is one.
    :returns: The message.
    """
    message = ChatCompletionToolMessageParam(role="tool", tool_call_id=tool_call_id, content=content)
    return message


MESSAGES_JSON = TypeAdapter(list[JsonValue])
"""Validates a list of messages as JSON, for :func:`messages_json`."""


def messages_json(messages: Iterable[Mapping[str, object]]) -> list[JsonValue]:
    """
    Return messages as plain JSON, for a record that stores them as JSON, such as the journal.

    The openai types are TypedDicts, which are already JSON at runtime; this checks it, and gives
    them the type that a JSON record's fields have.

    :param messages: The messages, as the builders here return them.
    :returns: The same messages, as JSON.
    :raises pydantic.ValidationError: When a message holds something that isn't JSON.
    """
    values = list(messages)
    json_values = MESSAGES_JSON.validate_python(values)
    return json_values


def reply(texts: list[str], completion_id: str = "", model: str = "") -> ChatCompletion:
    """
    Return a chat completion with one choice per text, each the assistant's reply, that no model returned.

    :param texts: The replies.
    :param completion_id: The completion's id.
    :param model: The model that it is attributed to, if any.
    :returns: The chat completion.
    """
    choices = []
    for index, text in enumerate(texts):
        message = ChatCompletionMessage(role="assistant", content=text)
        choice = Choice(index=index, finish_reason="stop", message=message)
        choices.append(choice)
    completion = ChatCompletion(
        id=completion_id,
        object="chat.completion",
        created=0,
        model=model,
        choices=choices,
    )
    return completion


def content_texts(content: MessageContent) -> list[str]:
    """
    Return the texts of a message's content.

    :param content: The content: a text, or a list of parts, of which the text parts are read.
    :returns: The text, or the text of each text part, in order. Empty for no content.
    """
    if content is None:
        return []
    if isinstance(content, str):
        return [content]
    texts = []
    for part in content:
        if part["type"] == "text":
            texts.append(part["text"])
    return texts


def content_text(content: MessageContent) -> str:
    """
    Return the text of a message's content, its text parts joined.

    :param content: The content.
    :returns: The text.
    """
    texts = content_texts(content)
    text = "".join(texts)
    return text


def reply_texts(completion: ChatCompletion) -> list[str]:
    """
    Return the text of each choice of a chat completion.

    :param completion: The chat completion.
    :returns: Each choice's message content, or an empty string for a choice without one.
    """
    texts = []
    for choice in completion.choices:
        content = choice.message.content or ""
        texts.append(content)
    return texts


__all__ = [
    "MessageContent",
    "assistant_message",
    "assistant_message_of",
    "content_text",
    "content_texts",
    "reply",
    "reply_texts",
    "system_message",
    "text_part",
    "tool_message",
    "user_message",
    "user_message_of_parts",
]
