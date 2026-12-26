"""
Add messages to a session's thread while a prompt runs, and save them.

A prompt adds two kinds of messages to the thread:

- **The conversation's own**: the LLM's answers, its tool calls and the tools' results.
  :meth:`MessageNotes.append_message` adds each one, marks it as new to this prompt, gives the LLM's messages an id
  (which a person's like or dislike names), and saves it at once.
- **Smarter's notes and errors** (the ``smarter`` and ``smarter_error`` roles): which plugin was selected, which tool
  was called, what went wrong. Smarter Chat displays them, and they are never sent to an LLM
  (:func:`~.messages.provider_messages` leaves them out). :meth:`MessageNotes.append_note` and
  :meth:`MessageNotes.append_error` add them.
"""

from typing import Optional

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCallUnion,
)
from smarter_types.messages import SmarterNoteSource

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    identified,
    marked,
    note_message,
)
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys

from .state import (
    ProviderState,
)


class MessageNotes(ProviderState):
    """Appends the LLM's messages to the thread, and Smarter's own notes and errors, which only people see."""

    def append_message(self, message: SmarterThreadMessage) -> None:
        """
        Append a message to the thread, marked as added by the current prompt, and save it.

        The LLM's messages get an id, which a person's like or dislike of one names. The message is saved at once,
        with any earlier message that a step changed: see :meth:`save_thread_changes`.

        :param message: The message: an OpenAI message, e.g. a tool's result, or a note or error of Smarter's own.
        :type message: SmarterThreadMessage
        :returns: None
        :rtype: None
        """
        if isinstance(self.messages, list):
            new_message = identified(message)
            self.messages.append(marked(new_message, True))
            self.save_thread_changes(self.messages)

    def append_note(self, content: str, source: Optional[SmarterNoteSource] = None) -> None:
        """
        Append a note about what Smarter did, which Smarter Chat displays, and which is never sent to an LLM.

        :param content: The note.
        :type content: str
        :param source: What wrote it, e.g. ``interview``, which Smarter Chat displays in a style of its own. None for
            the platform's own notes.
        :type source: Optional[SmarterNoteSource]
        :returns: None
        :rtype: None
        """
        self.append_message(note_message(content, source=source))

    def append_error(self, content: str) -> None:
        """
        Append an error, which Smarter Chat displays, and which is never sent to an LLM.

        :param content: The error.
        :type content: str
        :returns: None
        :rtype: None
        """
        self.append_message(note_message(content, role=OpenAIMessageKeys.SMARTER_ERROR_KEY))

    def append_message_plugin_selected(self, plugin: str) -> None:
        """
        Append a message indicating that a plugin was selected.

        :param plugin: The name of the selected plugin.
        :type plugin: str
        :returns: None
        :rtype: None
        """
        content = f"Smarter selected this plugin: {plugin}"
        self.append_note(content)

    def append_message_tool_called(
        self, tool_call: ChatCompletionMessageToolCallUnion, tool_name: Optional[str] = None
    ) -> None:
        """
        Append a message indicating that a tool was called.

        :param tool_call: The tool call object containing function name and arguments.
        :type tool_call: ChatCompletionMessageToolCallUnion
        :param tool_name: The tool's name as users know it, e.g. a plugin's name rather than its symbolic
            function name, ``smarter_plugin_0000000016``. Defaults to the function name. The tool call's
            json, below the message, keeps the function name that the LLM called.
        :type tool_name: Optional[str]
        :returns: None
        :rtype: None
        """
        tool_call_to_json = tool_call.model_dump()
        name = tool_name or tool_call.function.name  # type: ignore
        content = f"{self.provider_name} called this tool: {name}({tool_call.function.arguments})"  # type: ignore
        content = content + f"\n\nTool call:\n--------------------\n{json.dumps(tool_call_to_json, indent=4)}"
        self.append_note(content)

    def append_error_response(self, error_message: str) -> None:
        """
        Append a message indicating that an error occurred.

        :param error_message: The error message to append.
        :type error_message: str
        :returns: None
        :rtype: None
        """
        content = f"LLM responded with the following error: {error_message}"
        self.append_error(content)


__all__ = ["MessageNotes"]
