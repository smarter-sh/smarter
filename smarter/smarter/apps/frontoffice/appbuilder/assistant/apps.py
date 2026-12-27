"""
The user's other apps: how App Builder identifies the app that a user refers to.

A user with several apps often describes an app instead of naming it: "the one for the clinic", or "what I worked on last month". Each
conversation with App Builder is about one app, and App Builder's instructions describe only that app. To find the user's other apps,
App Builder calls its ``smarter_app_list_apps`` tool.

**How it works**

The ``smarter_app_list_apps`` tool returns the result of :func:`apps_of`, which is a list of the user's apps, at most
:data:`MAXIMUM_APPS`, with the most recently used app first. Each :class:`AppSummary` in the list contains:

- **the app's name and description**, which say what the app is for;
- **the beginning of the user's first message**, from :func:`opening_of`, if the app has no description. The first message usually
  says what the user wants to build;
- **two dates**: when the user created the app, and when the user last worked on the app;
- **the URL of the app's page**, from :func:`app_url`, which App Builder gives to the user as a link.

The LLM compares the user's words with the summaries, and chooses the apps that match. For example, if the user says "the one for the
clinic", the LLM would choose an app with the following summary, because the name and the description both mention a clinic:

.. code-block:: json

   {
     "name": "Clinic Front Desk",
     "description": "Answers a clinic's calls at night.",
     "opening": "",
     "created": "2026-11-02T15:04:00Z",
     "lastWorkedOn": "2026-11-20T09:30:00Z",
     "url": "/app-builder/rMTAwx/",
     "isThisOne": false
   }

``isThisOne`` is true for the app that the current conversation is about.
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
    """
    One of the user's apps, with the information from which the LLM recognizes the app that the user describes.

    :func:`apps_of` creates one :class:`AppSummary` for each app. ``opening`` contains the beginning of the user's first message if
    the app has no description, and is otherwise empty.
    """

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
