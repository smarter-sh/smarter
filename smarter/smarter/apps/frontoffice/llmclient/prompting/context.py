"""
The context of a prompt: what the LLM's tools can find out about it while it runs.

A tool receives only the arguments that the LLM chooses. Whatever else it needs, such as who is chatting and in which
session, it reads from context variables, which :func:`prompt_context` sets.
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Optional

from smarter.apps.backoffice.llmtool.agents.chain import agent_chain_context
from smarter.apps.backoffice.llmtool.chat_session import chat_session_context
from smarter.apps.backoffice.llmtool.end_user import EndUser, end_user_context
from smarter.apps.backoffice.mcpserver.services.acting_user import acting_user
from smarter.apps.backoffice.prompt.content_choices import content_choices_context
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.turns import answering
from smarter.apps.backoffice.visitor.memories import (
    load_visitor_memories,
    visitor_memories_context,
)
from smarter.apps.backoffice.visitor.personalization import (
    load_visitor_profile,
    visitor_profile_context,
)
from smarter.apps.core.journal.context import journal_resource


@contextmanager
def prompt_context(
    session: Prompt,
    acting: Optional[object] = None,
    end_user: Optional[EndUser] = None,
    shows_content_choices: bool = False,
    source: str = "",
) -> Generator[None]:
    """
    Set the context of a prompt for the duration of the ``with`` block, in which the prompt must run.

    The chat API's view, the platform's own prompts, and the worker that completes a prompt that waited for approval all
    use it, so that tools have the same information in each case:

    - the user who sent the prompt, whom MCP servers are told of
      (:func:`~smarter.apps.backoffice.mcpserver.services.acting_user.acting_user`);
    - the signed-in user of the application that embeds the chat
      (:func:`~smarter.apps.backoffice.llmtool.end_user.end_user_context`);
    - the session, e.g. to record the files that a tool displayed in it
      (:func:`~smarter.apps.backoffice.llmtool.chat_session.chat_session_context`);
    - the visitor's profile and the facts that the LLMClient remembers about them, if it stores any
      (:mod:`smarter.apps.backoffice.visitor.personalization`, :mod:`smarter.apps.backoffice.visitor.memories`);
    - whether the client can display questions with options to choose from
      (:func:`~smarter.apps.backoffice.prompt.content_choices.context.content_choices_context`);
    - the chain of LLMClients that led to the prompt, if another LLMClient called this one as an agent
      (:func:`~smarter.apps.backoffice.llmtool.agents.chain.agent_chain_context`).

    It also marks the session as answering (:func:`~smarter.apps.backoffice.prompt.turns.answering`), and names the
    LLMClient in the prompt's charges and journal entry (:func:`~smarter.apps.core.journal.context.journal_resource`).

    .. code-block:: python

        with prompt_context(session, acting=request.user, end_user=end_user):
            response = handler(llmclient.user_profile, session, data, plugins=plugins)

    :param session: The chat session.
    :param acting: The user who sent the prompt, or None if it was sent on nobody's behalf.
    :param end_user: The signed-in user of the application that embeds the chat, or None for an anonymous session.
    :param shows_content_choices: Whether the client can display the LLM's questions with options.
    :param source: The part of the platform that sent the prompt, e.g. ``team``, or an empty string for a prompt from a
        person. See :mod:`smarter.apps.backoffice.prompt.turns`.
    :yields: None.
    """
    llmclient = session.llmclient
    locator = llmclient.record_locator if llmclient is not None else ""
    visitor_profile = load_visitor_profile(session)
    visitor_memories = load_visitor_memories(session)
    with (
        answering(session.pk, source),
        journal_resource(locator),
        acting_user(acting),
        end_user_context(end_user),
        chat_session_context(session.pk),
        visitor_profile_context(visitor_profile),
        visitor_memories_context(visitor_memories),
        content_choices_context(shows_content_choices),
        agent_chain_context(llmclient.pk if llmclient is not None else None),
    ):
        yield


__all__ = ["prompt_context"]
