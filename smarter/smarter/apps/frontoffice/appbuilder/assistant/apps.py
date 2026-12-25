"""
The person's other apps, as App Builder's LLM reads them.

A person builds several apps, and rarely asks for one by its exact name: they say what it does, or when they last worked on
it. The LLM reads what each app is, and offers the ones that fit as links, from which the person picks.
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
"""The most apps that the LLM reads, those that the person worked on last."""

OPENING_LENGTH = 200
"""The most characters of a person's first message that the LLM reads."""


class AppSummary(BaseModel):
    """One of the person's apps."""

    name: str
    description: str = Field(description="What it does, or empty.")
    opening: str = Field(description="How the person's first message begins, for an app without a description.")
    created: datetime.datetime
    lastWorkedOn: datetime.datetime
    url: str = Field(description="The app's page in the web console.")
    isThisOne: bool = Field(description="Whether it is the app of this conversation.")


def opening_of(prompt: Optional[Prompt]) -> str:
    """
    Return how the person began a conversation.

    :param prompt: Its chat session, or None for an app without one.
    :returns: At most :data:`OPENING_LENGTH` characters of their first message, or empty.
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

    :param project: The app.
    :returns: The path, e.g. ``/app-builder/rMTAwx/``.
    """
    name = f"{AppBuilderReverseNames.namespace}:{AppBuilderReverseNames.project}"
    # App Builder's chat api may be served by another URLconf, which has none of the console's names.
    return reverse(name, urlconf=settings.ROOT_URLCONF, kwargs={"hashed_id": project.hashed_id})


def apps_of(user: User, current_project_id: int) -> list[JsonValue]:
    """
    Return a person's apps, the one that they worked on last first.

    :param user: The person.
    :param current_project_id: The id of the app whose conversation asks.
    :returns: An :class:`AppSummary` of each, as JSON.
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
