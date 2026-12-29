"""
The message thread of a new session, and the person's message in a request.

A session's thread is the conversation that the LLM reads. For a session that has no saved history yet,
:meth:`MessageThread.get_message_thread` builds it from the LLMClient's settings (its system role and introduction:
see :mod:`.introduction`) and the latest user message of the request, and nothing else. The server is the authority on
the system prompt and on the history: a client may send a system message, or earlier turns, but those would replace
the LLMClient's instructions, or put words in the LLM's mouth that no guardrail checked. So they are dropped, and
logged as a warning, without their content. A session that has a saved history uses it instead.

:meth:`MessageThread.get_input_text_prompt` reads the person's message from the request, for the input guardrails and
the prompt's records.
"""

from typing import Optional

from smarter.apps.backoffice.harness.utils import (
    get_request_body,
    parse_request,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    marked,
    role_of,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import SmarterDictType

from .attachments import AttachmentsMixin
from .introduction import (
    introduction_messages,
    llmclient_example_prompts,
    llmclient_welcome_message,
)
from .prompt_run import (
    should_log,
)

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class MessageThread(AttachmentsMixin):
    """
    Builds the message thread of a new session, and reads the user's message from a request.

    :meth:`get_message_thread` returns the messages with which a session starts, and :meth:`get_input_text_prompt` the
    text of the user's message.
    """

    def messages_set_is_new(
        self, messages: list[SmarterThreadMessage], is_new: bool = False
    ) -> list[SmarterThreadMessage]:
        """
        Return a copy of a thread, whose messages are all marked as new, or all as not new.

        The mark, ``smarter_is_new``, says which messages the current prompt added. Smarter returns only those to the
        chat, which already has the others.

        :param messages: The messages, which are not modified.
        :param is_new: Whether to mark them as new.
        :returns: The marked messages.
        """
        retval = []
        for message in messages:
            retval.append(marked(message, is_new))
        return retval

    def get_message_thread(self, data: SmarterDictType) -> list[SmarterThreadMessage]:
        """
        Initialize the message thread of a session that has no stored history.

        The server is the authority on the system prompt and on the conversation's history, so
        the thread is built from the LLMClient's configuration, plus the client's latest user
        message, and nothing else:

        - the LLMClient's system role, which starts with the date and time. When the prompt has
          no LLMClient, or the LLMClient has no system role, the date and time only.
        - the LLMClient's welcome message and example prompts, as assistant messages, which is
          the introduction that Smarter Chat displays at the start of a session.
        - the client's latest user message, with the files that the request names, which the input guardrails scan.

        Everything else that the client sent is dropped: a ``system`` message, which would replace
        the LLMClient's system role, and earlier ``user``, ``assistant`` or ``tool`` turns, which
        no guardrail scans. Smarter Chat, the cli and the SDKs send a copy of the system role and
        of the introduction, which is expected. Anything else is logged as a warning, without its
        content. A session that has a stored history uses that history instead, so a client's
        messages never reach the LLM, other than the latest user message.

        :raises SmarterValueError: If the request body is invalid, or has no user message.

        :param data: The incoming data containing the message thread.
        :returns: The initialized message thread.
        """
        llmclient = self.prompt.llmclient if self.prompt else None
        request_body = get_request_body(data=data)
        client_message_thread, input_text = parse_request(request_body)
        if not isinstance(client_message_thread, list):
            raise SmarterValueError(
                f"{self.formatted_class_name}: Invalid request body. Expected a list of messages, got: {type(client_message_thread)}"
            )
        if not input_text or not isinstance(input_text, str):
            raise SmarterValueError(f"{self.formatted_class_name}: Invalid request body. A user message is required.")

        welcome_message = llmclient_welcome_message(llmclient)
        example_prompts = llmclient_example_prompts(llmclient)
        # the system role of the variant of the LLMClient's A/B test that answers the session, if it has one.
        settings = getattr(self, "session_settings", None)
        system_role = settings.system_role if settings is not None else None
        thread = introduction_messages(llmclient, system_role)
        thread.append(self.person_message(input_text))
        self.log_dropped_client_messages(
            client_message_thread=client_message_thread,
            system_role=getattr(llmclient, "default_system_role", None) if llmclient else None,
            welcome_message=welcome_message,
            example_prompts=example_prompts,
        )
        retval = self.messages_set_is_new(thread, is_new=False)
        return retval

    def log_dropped_client_messages(
        self,
        client_message_thread: list[SmarterThreadMessage],
        system_role: Optional[str],
        welcome_message: str,
        example_prompts: list[str],
    ) -> None:
        """
        Log the messages of a new session's request that :meth:`get_message_thread` dropped.

        Every message except the latest user message is dropped. A copy of the LLMClient's system
        role, welcome message or example prompts, which Smarter Chat, the cli and the SDKs send at
        the start of a session, is expected, and logged at debug level. Any other message, such as
        a system message that would replace the system role, or an earlier turn of the
        conversation, is logged as a warning. Only the number of messages, and their roles, are
        logged, never their content.

        :param client_message_thread: The messages that the client sent.
        :param system_role: The LLMClient's system role, without the date and time.
        :param welcome_message: The LLMClient's welcome message.
        :param example_prompts: The LLMClient's example prompts.
        """
        latest_user_index = -1
        for index, message in enumerate(client_message_thread):
            if role_of(message) == OpenAIMessageKeys.USER_MESSAGE_KEY:
                latest_user_index = index
        expected_system_roles = {
            role.strip() for role in (system_role, smarter_settings.llm_default_system_role) if role
        }

        def is_expected(message: SmarterThreadMessage) -> bool:
            """
            Return whether a dropped message is one that clients routinely send at the start of a session.

            :param message: The message.
            :returns: True if its text is empty, or a copy of the system role, the welcome message or the example
                prompts. False if its content isn't text.
            """
            content = content_of(message)
            if not isinstance(content, str):
                return False
            text = content.strip()
            if not text:
                return True
            role = role_of(message)
            if role == OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
                # Smarter Chat and the SDKs send the system role as is, the cli maybe with the date and time.
                return any(text.endswith(role) for role in expected_system_roles)
            if role == OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
                # the example prompts' heading is translated by Smarter Chat, so look for the prompts.
                return bool(welcome_message and welcome_message.strip() in text) or bool(
                    example_prompts and all(prompt in text for prompt in example_prompts)
                )
            return False

        dropped = [message for index, message in enumerate(client_message_thread) if index != latest_user_index]
        unexpected = [message for message in dropped if not is_expected(message)]
        if unexpected:
            roles = sorted({str(role_of(message)) for message in unexpected})
            logger.warning(
                "dropped %d of the client's messages that a new session does not accept, "
                "with the roles %s, for prompt %s. The LLMClient's system role, and the client's latest user message, "
                "are used instead.",
                len(unexpected),
                roles,
                self.prompt.id if self.prompt else None,
            )
        if len(dropped) > len(unexpected):
            logger.debug(
                "dropped %d of the client's messages that copy the LLMClient's introduction.",
                len(dropped) - len(unexpected),
            )

    def get_input_text_prompt(self, data: SmarterDictType) -> str:
        """
        Return the text of the person's message in a request.

        :param data: The body of the request.
        :returns: The body's ``input_text``, or else the content of its latest user message.
        :raises SmarterValueError: If the body is invalid, or the message has no text.
        """
        request_body = get_request_body(data=data)
        _, input_text = parse_request(request_body)
        if not input_text:
            raise SmarterValueError(f"{self.formatted_class_name}: input_text is required")
        if not isinstance(input_text, str):
            raise SmarterValueError(f"{self.formatted_class_name}: input_text must be a string")
        return input_text


__all__ = ["MessageThread"]
