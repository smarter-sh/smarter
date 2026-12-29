"""Functions that extract the LLM's answer from the result of a prompt."""

from typing import Optional

from smarter.apps.backoffice.prompt.contract.models import PromptChatApiPromptResult
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import SmarterDictType


def assistant_text(result: PromptChatApiPromptResult) -> Optional[str]:
    """
    Return the LLM's answer: the content of the last assistant message that contains text.

    :param result: The result of a prompt.
    :returns: The answer, or None if the LLM gave none.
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

    A model that is asked to answer only with JSON may still add prose or a code block around it, so the text from the
    first ``{`` to the last ``}`` is parsed.

    :param text: The answer, or None.
    :returns: The object, or None if the text contains no valid JSON object.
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
