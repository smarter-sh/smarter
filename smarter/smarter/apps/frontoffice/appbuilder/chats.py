"""
Open the conversation of an App Builder project, for the web console's API and the public API (ADR-057, decision 3).

The conversation is a chat session of App Builder's own LLMClient. Its prompts go through the chat API.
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
    """The state of a project's conversation."""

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
