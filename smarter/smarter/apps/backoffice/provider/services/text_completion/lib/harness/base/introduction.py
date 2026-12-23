"""
The messages that start a new session: the system role, the welcome message and the example prompts.

When a person opens an LLMClient, the conversation already has messages in it before they type anything:

1. the LLMClient's system role, the instructions that the LLM follows, which starts with the date and time;
2. its welcome message, as an assistant message;
3. its example prompts, as one assistant message under :data:`EXAMPLE_PROMPTS_HEADING`.

Smarter Chat displays the last two as the LLMClient's introduction. :func:`introduction_messages` builds all three,
from the LLMClient's settings, for :meth:`~.message_thread.MessageThread.get_message_thread`. A prompt without an
LLMClient gets the date and time as its system role, and no introduction.
"""

from typing import TYPE_CHECKING, Optional

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
)
from smarter.common.helpers.llm import get_date_time_string
from smarter.lib.openai.messages import assistant_message, system_message

if TYPE_CHECKING:
    from smarter.apps.frontoffice.llmclient.models import LLMClient

EXAMPLE_PROMPTS_HEADING = "Some example prompts to get you started:"
"""The heading of the example prompts message, as Smarter Chat displays it (in English)."""


def example_prompts_message(prompts: Optional[list[str]]) -> str:
    """
    Return an LLMClient's example prompts as the assistant message that starts a session.

    It is the message that Smarter Chat displays after the welcome message.

    :param prompts: The LLMClient's example prompts.
    :type prompts: Optional[list[str]]
    :returns: The message, or an empty string if there are no example prompts.
    :rtype: str
    """
    if not prompts:
        return ""
    return EXAMPLE_PROMPTS_HEADING + "\n\n" + "".join(f"- {prompt}\n" for prompt in prompts)


def llmclient_welcome_message(llmclient: Optional["LLMClient"]) -> str:
    """
    Return an LLMClient's welcome message.

    :param llmclient: The LLMClient, or None.
    :type llmclient: Optional[LLMClient]
    :returns: The welcome message, or an empty string if it has none.
    :rtype: str
    """
    welcome_message = getattr(llmclient, "app_welcome_message", None) if llmclient else None
    if not isinstance(welcome_message, str):
        return ""
    return welcome_message


def llmclient_example_prompts(llmclient: Optional["LLMClient"]) -> list[str]:
    """
    Return an LLMClient's example prompts.

    :param llmclient: The LLMClient, or None.
    :type llmclient: Optional[LLMClient]
    :returns: The example prompts that are strings, or an empty list.
    :rtype: list[str]
    """
    example_prompts = getattr(llmclient, "app_example_prompts", None) if llmclient else None
    if not isinstance(example_prompts, list):
        return []
    return [prompt for prompt in example_prompts if isinstance(prompt, str)]


def introduction_messages(
    llmclient: Optional["LLMClient"], system_role: Optional[str] = None
) -> list[SmarterThreadMessage]:
    """
    Return the messages that start a new session's thread, before its first user message.

    They are the LLMClient's system role, which starts with the date and time (the date and time
    only, without an LLMClient or a system role), then its welcome message and its example prompts,
    as assistant messages, which is the introduction that Smarter Chat displays.

    :param llmclient: The LLMClient, or None.
    :type llmclient: Optional[LLMClient]
    :param system_role: The system role that answers the session, in place of the LLMClient's, e.g. that of the
        variant of its A/B test that answers it, or None for the LLMClient's.
    :type system_role: Optional[str]
    :returns: The messages.
    :rtype: list[SmarterThreadMessage]
    """
    default_system_role = get_date_time_string()
    if system_role:
        default_system_role = f"{default_system_role}{system_role}"
    elif llmclient and llmclient.default_system_role:
        # default_system_role_enhanced already starts with the date/time string.
        default_system_role = llmclient.default_system_role_enhanced
    thread: list[SmarterThreadMessage] = [system_message(default_system_role)]
    welcome_message = llmclient_welcome_message(llmclient)
    example_prompts = example_prompts_message(llmclient_example_prompts(llmclient))
    for introduction in (welcome_message, example_prompts):
        if introduction:
            thread.append(assistant_message(introduction))
    return thread


__all__ = [
    "EXAMPLE_PROMPTS_HEADING",
    "example_prompts_message",
    "introduction_messages",
    "llmclient_example_prompts",
    "llmclient_welcome_message",
]
