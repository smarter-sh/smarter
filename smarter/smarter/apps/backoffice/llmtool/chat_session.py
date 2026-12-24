"""
The chat session whose prompt the LLM's tools are answering.

A tool that records what it did in a chat, e.g. a FileLibraryPlugin, which records each file that it showed, needs
to know the session, but a tool call is never handed it. The prompt api holds the session's id for the length of the
prompt, as it holds the signed-in user (:mod:`smarter.apps.backoffice.llmtool.end_user`), and the tool reads it:

1. The prompt api sets it with :func:`chat_session_context`.
2. A tool reads it with :func:`current_chat_session_id`.

Outside a prompt, e.g. in the workbench's test of a single tool, there is no session, and the tool records nothing.
"""

import contextlib
from collections.abc import Generator
from contextvars import ContextVar
from typing import Optional

_chat_session_id: ContextVar[Optional[int]] = ContextVar("smarter_llmtool_chat_session_id", default=None)
"""The id of the chat session (a :class:`~smarter.apps.backoffice.prompt.models.Prompt`) that this thread's prompt belongs to."""


@contextlib.contextmanager
def chat_session_context(chat_session_id: Optional[int]) -> Generator[None]:
    """
    Make a chat session the one whose prompt the block answers.

    **Example usage**::

        with chat_session_context(prompt.id):
            response = handler(user_profile, prompt, data)

    :param chat_session_id: The id of the session's :class:`~smarter.apps.backoffice.prompt.models.Prompt`, or None.
    :yields: Nothing.
    """
    token = _chat_session_id.set(chat_session_id)
    try:
        yield
    finally:
        _chat_session_id.reset(token)


def current_chat_session_id() -> Optional[int]:
    """
    Return the id of the chat session whose prompt is being answered.

    :returns: The id of its :class:`~smarter.apps.backoffice.prompt.models.Prompt`, or None outside a
        :func:`chat_session_context` block.
    """
    return _chat_session_id.get()


__all__ = ["chat_session_context", "current_chat_session_id"]
