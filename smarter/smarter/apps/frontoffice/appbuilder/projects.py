"""
The life of a project: how a user's app is created, found, opened and deleted.

A project is one app that a user builds with App Builder. It has a row in the
:class:`~smarter.apps.frontoffice.appbuilder.models.AppProject` table, its files and records, and one conversation with
App Builder. The web console, the Smarter CLI and the public API all manage projects through ``projects.py``, so the
same rules apply everywhere:

- **A project is private to its owner.** Every function that looks up projects requires the user, and returns only the
  projects that the user owns. For everyone else, superusers included, the project does not exist.
- **A project has one conversation**, which is exempt from the purge of old prompt history.
- **Deleting is complete.** When a user deletes a conversation, Smarter also deletes every copy of its messages.

**What it provides**

- **Finding projects**: :func:`projects_of` returns all of a user's projects, and :func:`project_of` returns one of
  them. :func:`worked_on_at` returns the time at which the user last worked on a project.
- **Creating and renaming**: :func:`create_project` and :func:`rename_project`.
- **The conversation**: :func:`open_session` returns the project's chat session, and creates the session the first time.
  The session belongs to App Builder's LLMClient, which :func:`app_builder_llmclient` returns.
- **Deleting**: :func:`forget_session` deletes only the conversation, and keeps the app. :func:`delete_project` deletes
  both.

**How it works**

For example, a user builds an app for a clinic:

1. The user creates a new app. :func:`create_project` saves the project, and sends the ``app_created`` signal. In
   response, a Celery worker generates the project's files from a template.
2. The page of the project opens, and :func:`open_session` creates the chat session.
3. App Builder learns what the app does, and names the project "Clinic Front Desk".
4. A month later, the user wants to start the conversation afresh. :func:`forget_session` deletes the chat session,
   together with the notes that App Builder derived from it. The app's files, requirements and decisions remain, and
   :func:`open_session` creates a new session when the user next opens the project.
5. The user deletes the project. :func:`delete_project` deletes the files, the records and the conversation, and cancels
   any unfinished run of App Builder's team.

:func:`delete_project` keeps the resources that the app created on the platform, such as its LLMClient.
:mod:`~smarter.apps.frontoffice.appbuilder.deboard.removal` deletes those resources.
"""

import datetime
from typing import Optional

from django.db import transaction
from django.db.models import OuterRef, QuerySet, Subquery
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone
from django.utils.translation import gettext

from smarter.apps.backoffice.llmtool.models import PluginSelectorHistory
from smarter.apps.backoffice.prompt.models import Prompt, PromptMessage
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientRequests
from smarter.apps.frontoffice.llmclient.prompting import new_session

from .const import (
    APP_BUILDER_LLMCLIENT_NAME,
    APP_BUILDER_USER_AGENT,
    DEFAULT_PROJECT_NAME,
    GIT_REMINDER_DAYS,
)
from .models import AppProject, AppRecord
from .signals import (
    app_created,
    app_deleted,
    app_renamed,
    app_session_forgotten,
    app_session_started,
)
from .team import end_runs


def app_builder_llmclient() -> Optional[LLMClient]:
    """
    Return App Builder's LLMClient.

    :returns: The Smarter admin's LLMClient named
        :data:`~smarter.apps.frontoffice.appbuilder.const.APP_BUILDER_LLMCLIENT_NAME`, or None if ``manage.py
        initialize_app_builder`` has not been run on this platform.
    """
    owner = smarter_cached_objects.smarter_admin_user_profile
    llmclient = LLMClient.objects.filter(user_profile=owner, name=APP_BUILDER_LLMCLIENT_NAME).first()
    return llmclient


def projects_of(user: User) -> QuerySet[AppProject]:
    """
    Return a user's projects, most recently active first.

    :param user: The user.
    :returns: The user's projects, across all of their accounts. Each is annotated with ``last_message_at``, the time of
        the last message in its conversation, which :func:`worked_on_at` uses.
    """
    messages = PromptMessage.objects.filter(prompt_id=OuterRef("prompt_id")).order_by("-sequence")
    projects = AppProject.objects.filter(user_profile__user=user)
    projects = projects.annotate(last_message_at=Subquery(messages.values("created_at")[:1]))
    # Coalesce falls back to the project's own timestamp if there is no message, and Greatest selects the later of the
    # two.
    worked_on = Greatest(Coalesce("last_message_at", "updated_at"), "updated_at")
    return projects.order_by(worked_on.desc(), "-pk")


def worked_on_at(project: AppProject) -> datetime.datetime:
    """
    Return the time of the last activity in a project: its last message or its last modification, whichever is later.

    :param project: The project. Only :func:`projects_of` and :func:`project_of` annotate it with the time of the last
        message. For a project obtained in any other way, this is the time of its last modification.
    :returns: The time.
    """
    last_message_at: Optional[datetime.datetime] = getattr(project, "last_message_at", None)
    # updated_at is null only for a project that has never been saved.
    changed_at = project.updated_at or timezone.now()
    if last_message_at is None:
        return changed_at
    return max(last_message_at, changed_at)


def explains_git(project: AppProject) -> bool:
    """
    Return whether App Builder should introduce git and GitHub, which the user may never have used.

    :param project: The project.
    :returns: True, unless the user has created another project within the last
        :data:`~smarter.apps.frontoffice.appbuilder.const.GIT_REMINDER_DAYS` days.
    """
    recently = timezone.now() - datetime.timedelta(days=GIT_REMINDER_DAYS)
    others = AppProject.objects.filter(user_profile__user_id=project.user_profile.user_id, created_at__gte=recently)
    made_another = others.exclude(pk=project.pk).exists()
    return not made_another


def project_of(user: User, hashed_id: str) -> Optional[AppProject]:
    """
    Return one of a user's projects.

    :param user: The user.
    :param hashed_id: The project's hashed id.
    :returns: The project, or None if it does not exist or belongs to another user.
    """
    project_id = AppProject.id_from_hashed_id(hashed_id)
    if project_id is None:
        return None
    project = projects_of(user).select_related("prompt").filter(pk=project_id).first()
    return project


def create_project(user_profile: UserProfile, name: str = "") -> AppProject:
    """
    Create a project, without a conversation, which :func:`open_session` starts later.

    This sends the ``app_created`` signal, in response to which a worker generates the project's repository.

    :param user_profile: The project's owner, in the account that is charged for the conversation.
    :param name: The app's name, or empty to use a default.
    :returns: The project.
    """
    project_name = name.strip()
    if not project_name:
        project_name = gettext(DEFAULT_PROJECT_NAME)
    project = AppProject.objects.create(user_profile=user_profile, name=project_name)
    app_created.send(sender=create_project, project_id=project.pk)
    return project


def rename_project(project: AppProject, name: str) -> None:
    """
    Rename a project.

    This sends the ``app_renamed`` signal, in response to which a worker regenerates the project's repository, because
    its files include the name. A repository that already has manifests is not regenerated.

    :param project: The project.
    :param name: The app's new name.
    """
    project.name = name
    project.save()
    app_renamed.send(sender=rename_project, project_id=project.pk)


def open_session(project: AppProject, llmclient: LLMClient, url: str) -> Prompt:
    """
    Return a project's chat session, creating it if necessary.

    The project's row is locked while the session is created, because the user may open a new project in two browser
    tabs simultaneously.

    :param project: The project.
    :param llmclient: App Builder's LLMClient.
    :param url: The URL of the LLMClient's chat API, which is recorded on the session.
    :returns: The session, which is exempt from the purge of old prompt history.
    """
    if project.prompt is not None:
        return project.prompt
    is_new = False
    with transaction.atomic():
        locked = AppProject.objects.select_for_update().get(pk=project.pk)
        if locked.prompt is None:
            session = new_session(llmclient, url, APP_BUILDER_USER_AGENT, is_permanent=True)
            locked.prompt = session
            locked.save()
            is_new = True
        project.prompt = locked.prompt
    if is_new:
        app_session_started.send(sender=open_session, project_id=project.pk, prompt_id=locked.prompt.pk)
    return locked.prompt


def delete_session(session: Prompt) -> None:
    """
    Permanently delete a conversation, including every copy of its messages in the platform's history.

    Deleting the session cascades to its messages and tool calls. The request history of LLMClients and the history of
    plugin selectors also contain messages, but reference the session only by its key, so they are deleted explicitly.
    Any unfinished run of the team is cancelled, and the runs are deleted together with their members' conversations.

    :param session: The conversation's chat session.
    """
    sessions = [session, *end_runs(session)]
    session_keys = [each.session_key for each in sessions]
    with transaction.atomic():
        LLMClientRequests.objects.filter(session_key__in=session_keys).delete()
        PluginSelectorHistory.objects.filter(session_key__in=session_keys).delete()
        for each in sessions:
            each.delete()


def forget_session(project: AppProject) -> None:
    """
    Permanently delete a project's conversation, but keep its files, requirements and decisions.

    App Builder's notes are derived from the conversation, so they are deleted as well. :func:`open_session` starts a
    new conversation when the project is next opened.

    :param project: The project.
    """
    session = project.prompt
    if session is None:
        return
    session_id = session.pk
    with transaction.atomic():
        AppRecord.objects.filter(project=project, kind=AppRecord.Kind.NOTE).delete()
        delete_session(session)
    project.prompt = None
    # save the project to update its updated_at, because the deleted messages no longer indicate when it was last
    # active.
    project.save()
    app_session_forgotten.send(sender=forget_session, project_id=project.pk, prompt_id=session_id)


def delete_project(project: AppProject) -> None:
    """
    Delete a project, including its files, its records and its entire conversation.

    :param project: The project.
    """
    project_id = project.pk
    session = project.prompt
    with transaction.atomic():
        project.delete()
        if session is not None:
            delete_session(session)
    app_deleted.send(sender=delete_project, project_id=project_id)


__all__ = [
    "app_builder_llmclient",
    "create_project",
    "delete_project",
    "delete_session",
    "forget_session",
    "open_session",
    "project_of",
    "projects_of",
    "rename_project",
    "worked_on_at",
]
