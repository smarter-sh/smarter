"""
Opening a conversation: what a client needs in order to continue the conversation of a project.

Each project has one conversation between the user and App Builder. The conversation is a chat session of App Builder's
own LLMClient, so prompts go through the chat API of the LLMClient, like the prompts of every other LLMClient. A client,
such as the web console or an extension of VS Code, first needs to know which LLMClient and which chat session belong to
the project (ADR-057, decision 3).

**How it works**

:func:`open_chat` finds App Builder's LLMClient, creates the project's chat session if the project has none, and returns
a :class:`ProjectChat`. The web console's API and the public API both call :func:`open_chat` when a client opens a
project. The client then sends the user's prompts to :attr:`ProjectChat.api_path`, with :attr:`ProjectChat.session_key`.

App Builder also writes in the conversation without a prompt from the user, for example to report that its team has
finished. The client compares :attr:`ProjectChat.history_key` with the previous value, and reads the conversation again
if the value has changed.
"""

from dataclasses import dataclass
from typing import Optional

from django.http import HttpRequest
from django.urls import reverse

from smarter.apps.backoffice.orchestrator.notes import run_notes
from smarter.apps.backoffice.prompt.turns import (
    is_answering_platform,
    platform_turns,
)
from smarter.apps.frontoffice.llmclient.api.v1.urls import LLMClientApiV1ReverseViews
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import AppProject
from .projects import app_builder_llmclient, open_session

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


@dataclass(frozen=True)
class ProjectChat:
    """
    The state of a project's conversation at the time when a client opens the project.

    :func:`open_chat` creates a :class:`ProjectChat` for each request. ``api_path`` and ``session_key`` identify the
    conversation. ``history_key`` and ``is_reporting`` tell the client whether App Builder has written, or is writing,
    without a prompt from the user.
    """

    llmclient: LLMClient
    """App Builder's LLMClient."""
    api_path: str
    """The path of the LLMClient's chat API."""
    session_key: str
    """The key of the project's own chat session."""
    history_key: int
    """A number that changes when App Builder, or its team, adds to the conversation without a prompt from the user."""
    is_reporting: bool
    """Whether App Builder is currently writing in the conversation without a prompt from the user."""


def open_chat(project: AppProject, request: HttpRequest) -> Optional[ProjectChat]:
    """
    Return a project's conversation, starting its chat session if it has none.

    :param project: The project.
    :param request: The request, from which the absolute URL that is recorded on a new session is built.
    :returns: The conversation, or None if ``manage.py initialize_app_builder`` has not been run on this platform.
    """
    llmclient = app_builder_llmclient()
    if llmclient is None:
        logger.error("App Builder has no LLMClient. Run manage.py initialize_app_builder.")
        return None
    name = f"{LLMClientApiV1ReverseViews.namespace}:{LLMClientApiV1ReverseViews.llmclient_view_by_hashed_id}"
    api_path = reverse(name, kwargs={"hashed_id": llmclient.hashed_id})
    session = open_session(project, llmclient, request.build_absolute_uri(api_path))
    return ProjectChat(
        llmclient=llmclient,
        api_path=api_path,
        session_key=session.session_key,
        history_key=platform_turns(session.pk) + len(run_notes(session.pk)),
        is_reporting=is_answering_platform(session.pk),
    )


__all__ = ["ProjectChat", "open_chat"]
