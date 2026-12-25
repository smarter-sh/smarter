"""What the LLM's tools learn about a prompt, for the length of the prompt: who sent it, in which session, for whom."""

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
    Run a prompt of a session, for the length of the block, with what its LLM's tools learn about it.

    The chat api's view, the platform's own prompts and the worker that finishes a prompt that waited for an approver
    all run their prompts inside it, so that each prompt's tools see the same things:

    - who sent it, whom the MCP servers learn of (:func:`~smarter.apps.backoffice.mcpserver.services.acting_user.acting_user`);
    - the chat's signed-in end user, if any (:func:`~smarter.apps.backoffice.llmtool.end_user.end_user_context`);
    - the session, e.g. to record the files that a tool showed in it (:func:`~smarter.apps.backoffice.llmtool.chat_session.chat_session_context`);
    - the visitor's profile and the facts that the LLMClient remembers about them, if it keeps them
      (:mod:`smarter.apps.backoffice.visitor.personalization`, :mod:`smarter.apps.backoffice.visitor.memories`);
    - whether the session's client can display the LLM's questions with options
      (:func:`~smarter.apps.backoffice.prompt.content_choices.context.content_choices_context`).
    - the LLMClients that the prompt passed through, if another LLMClient's prompt asked this one a question
      (:func:`~smarter.apps.backoffice.llmtool.agents.chain.agent_chain_context`).

    Its charges and journal entry name the session's LLMClient (:func:`~smarter.apps.core.journal.context.journal_resource`).

    .. code-block:: python

        with prompt_context(session, acting=request.user, end_user=end_user):
            response = handler(llmclient.user_profile, session, data, plugins=plugins)

    :param session: The session.
    :param acting: The user who sent the prompt, or None for nobody in particular.
    :param end_user: The chat's signed-in end user, or None for an anonymous session.
    :param shows_content_choices: Whether the session's client can display the LLM's questions.
    :param source: What of the platform sent the prompt, e.g. ``team``, or empty for a person's. See
        :mod:`smarter.apps.backoffice.prompt.turns`.
    :yields: Nothing.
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
