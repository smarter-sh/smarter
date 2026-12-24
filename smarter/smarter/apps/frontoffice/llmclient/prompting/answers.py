"""Read the LLM's answer in a prompt's result, and the JSON object in it."""

from typing import Optional

from smarter.apps.backoffice.prompt.contract.models import PromptChatApiPromptResult
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import SmarterDictType


def assistant_text(result: PromptChatApiPromptResult) -> Optional[str]:
    """
    Return the LLM's answer: the text of the last assistant message that has any.

    :param result: A prompt's result.
    :returns: The answer, or ``None`` if the LLM gave none.
    :rtype: Optional[str]
    """
    answer = None
    for message in result.messages:
        if message.role != OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
            continue
        if not isinstance(message.content, str):
            continue
        if not message.content.strip():
            continue
        answer = message.content
    return answer


def extract_json_object(text: Optional[str]) -> Optional[SmarterDictType]:
    """
    Return the JSON object in an LLM's answer, e.g. ``{"harness": "stackademy_hr_assistant"}``.

    The answer should be only the object, but a model may wrap it in prose or a code block, so the
    text from its first ``{`` to its last ``}`` is parsed.

    :param text: The answer.
    :returns: The object, or None if there is none.
    :rtype: Optional[SmarterDictType]
    """
    if not text:
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start : end + 1])
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    return value


__all__ = ["assistant_text", "extract_json_object"]
