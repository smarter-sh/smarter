"""
Reading a chat session's thread to find what a vote was about.

A vote names one answer by its message id. To count it, the profile needs the answer's text, which
:func:`latest_threads` reads from each session's latest history, and the tool calls that produced it, which
:func:`answering_message_ids` finds: walking back from the answer to the person's message before it, it collects the
LLM's messages that called tools. Those are the tool calls of this answer, and not of an earlier one in the same
session.
"""

from smarter_types.messages import SmarterThreadMessage

from smarter.apps.backoffice.prompt.models import PromptHistory
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    message_id_of,
    role_of,
    tool_calls_of,
)
from smarter.lib.openai.enum import OpenAIMessageKeys


def answering_message_ids(messages: list[SmarterThreadMessage], message_id: str) -> list[str]:
    """
    Return the ids of the LLM's messages that called tools to write an answer, since the person's message before it.

    :param messages: The chat session's thread.
    :param message_id: The answer's id.
    :returns: The ids, in order, or none if the answer isn't in the thread.
    """
    position = None
    for index, message in enumerate(messages):
        if message_id_of(message) == message_id:
            position = index
            break
    if position is None:
        return []
    ids: list[str] = []
    for message in reversed(messages[:position]):
        if role_of(message) == OpenAIMessageKeys.USER_MESSAGE_KEY:
            break
        if role_of(message) == OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY and tool_calls_of(message):
            ids.append(message_id_of(message))
    ids.reverse()
    return ids


def latest_threads(prompt_ids: set[int]) -> dict[int, list[SmarterThreadMessage]]:
    """
    Return the thread of each chat session: the messages of its latest history.

    :param prompt_ids: The sessions' ids.
    :returns: Each session's id, and its thread, which is empty for a session without history.
    """
    threads: dict[int, list[SmarterThreadMessage]] = {}
    for prompt_id in prompt_ids:
        history = PromptHistory.objects.filter(prompt_id=prompt_id).order_by("-created_at").first()
        messages = history.messages if history is not None and history.messages else []
        threads[prompt_id] = messages
    return threads


__all__ = [
    "answering_message_ids",
    "latest_threads",
]
