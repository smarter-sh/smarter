"""
Conversations for the tests of the harness's compaction, built with the thread's own helpers.

A conversation is a list of turns: the person's message, and the LLM's answer, which may call a tool first, whose
result is in the thread. Each test sizes its turns, so that the planner's thresholds are crossed where it wants them.
"""

from typing import Optional

from openai.types.chat import ChatCompletionMessageFunctionToolCallParam
from openai.types.chat.chat_completion_message_function_tool_call_param import (
    Function,
)

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    note_message,
    tool_result_message,
)
from smarter.lib.openai.messages import (
    assistant_message,
    system_message,
    user_message,
)

SYSTEM_PROMPT = "You are the registrar of Stackademy. Answer questions about its courses."
"""The system prompt of every test conversation."""


def tool_call(call_id: str, name: str = "search_courses", arguments: str = '{"query": "python"}'):
    """
    Return a function tool call, as an assistant message holds it.

    :param call_id: The call's id.
    :param name: The function's name.
    :param arguments: The arguments, as JSON.
    :returns: The tool call.
    """
    call = ChatCompletionMessageFunctionToolCallParam(
        id=call_id, type="function", function=Function(name=name, arguments=arguments)
    )
    return call


def turn(
    number: int,
    question_length: int = 100,
    answer_length: int = 200,
    result_length: Optional[int] = None,
) -> list[SmarterThreadMessage]:
    """
    Return one turn of a conversation: the person's message, and the LLM's answer, after a tool call if asked.

    :param number: The turn's number, which its texts and its tool call's id hold.
    :param question_length: The characters of the person's message.
    :param answer_length: The characters of the LLM's answer.
    :param result_length: The characters of a tool's result, or None for a turn without a tool call.
    :returns: The turn's messages.
    """
    question = f"question {number} " + "q" * question_length
    messages: list[SmarterThreadMessage] = [user_message(question)]
    if result_length is not None:
        call_id = f"call_{number}"
        messages.append(assistant_message(None, tool_calls=[tool_call(call_id)]))
        result = f"result {number} " + "r" * result_length
        messages.append(tool_result_message(result, tool_call_id=call_id, name="search_courses"))
    answer = f"answer {number} " + "a" * answer_length
    messages.append(assistant_message(answer))
    return messages


def conversation(
    turns: int,
    question_length: int = 100,
    answer_length: int = 200,
    result_length: Optional[int] = None,
    with_notes: bool = False,
) -> list[SmarterThreadMessage]:
    """
    Return a conversation: a system prompt, then turns of the same size.

    :param turns: How many turns.
    :param question_length: The characters of each person's message.
    :param answer_length: The characters of each answer.
    :param result_length: The characters of each tool result, or None for turns without tools.
    :param with_notes: Whether each turn also has a note of Smarter's, which no request sends.
    :returns: The conversation's messages.
    """
    messages: list[SmarterThreadMessage] = [system_message(SYSTEM_PROMPT)]
    for number in range(1, turns + 1):
        messages.extend(turn(number, question_length, answer_length, result_length))
        if with_notes:
            messages.append(note_message(f"note {number}"))
    return messages


__all__ = ["SYSTEM_PROMPT", "conversation", "tool_call", "turn"]
