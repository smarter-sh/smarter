"""
List the user's other App Builder apps for the LLM.

Users often have several apps, and tend to refer to one by its purpose, or by when they last worked on it, rather than
by its exact name. This module provides the LLM with a summary of each app, so that it can identify the likely matches
and offer them to the user as links.
"""

import datetime
from typing import Optional

from django.conf import settings
from pydantic import BaseModel, Field, JsonValue

from smarter.apps.backoffice.prompt.models import Prompt, PromptMessage
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
)
from smarter.apps.core.account.models import User
from smarter.apps.frontoffice.appbuilder.models import AppProject
from smarter.apps.frontoffice.appbuilder.projects import projects_of, worked_on_at
from smarter.apps.frontoffice.appbuilder.urls import AppBuilderReverseNames
from smarter.lib.django.shortcuts import reverse
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text

MAXIMUM_APPS = 200
"""The maximum number of apps to list.

The most recently used apps take precedence.
"""

OPENING_LENGTH = 200
"""The maximum number of characters to include from the user's first message."""


class AppSummary(BaseModel):
    """A summary of one of the user's apps."""

    name: str
    description: str = Field(description="What it does, or empty.")
    opening: str = Field(description="How the person's first message begins, for an app without a description.")
    created: datetime.datetime
    lastWorkedOn: datetime.datetime
    url: str = Field(description="The app's page in the web console.")
    isThisOne: bool = Field(description="Whether it is the app of this conversation.")


def opening_of(prompt: Optional[Prompt]) -> str:
    """
    Return the beginning of the user's first message in a conversation.

    :param prompt: The conversation's chat session, or None if the app does not have one.
    :returns: At most :data:`OPENING_LENGTH` characters, or an empty string if there are no messages.
    """
    if prompt is None:
        return ""
    messages = PromptMessage.objects.filter(prompt=prompt, role=OpenAIMessageKeys.USER_MESSAGE_KEY)
    first = messages.order_by("sequence").first()
    if first is None:
        return ""
    text = content_text(content_of(first.message))
    return text[:OPENING_LENGTH]


def app_url(project: AppProject) -> str:
    """
    Return the path of an app's page in the web console.

    :param project: The app's project.
    :returns: The path, e.g. ``/app-builder/rMTAwx/``.
    """
    name = f"{AppBuilderReverseNames.namespace}:{AppBuilderReverseNames.project}"
    # a request to App Builder's chat API may use a different URLconf, which does not include the console's URL names.
    return reverse(name, urlconf=settings.ROOT_URLCONF, kwargs={"hashed_id": project.hashed_id})


def apps_of(user: User, current_project_id: int) -> list[JsonValue]:
    """
    Return a summary of each of a user's apps, starting with the most recently used.

    :param user: The user.
    :param current_project_id: The id of the project whose conversation requested the list.
    :returns: The JSON representation of an :class:`AppSummary` for each app, at most :data:`MAXIMUM_APPS`.
    """
    apps: list[JsonValue] = []
    for project in projects_of(user).select_related("prompt")[:MAXIMUM_APPS]:
        opening = "" if project.description else opening_of(project.prompt)
        summary = AppSummary(
            name=project.name,
            description=project.description,
            opening=opening,
            created=project.created_at,
            lastWorkedOn=worked_on_at(project),
            url=app_url(project),
            isThisOne=project.pk == current_project_id,
        )
        apps.append(summary.model_dump(mode="json"))
    return apps


__all__ = ["MAXIMUM_APPS", "OPENING_LENGTH", "AppSummary", "app_url", "apps_of", "opening_of"]
