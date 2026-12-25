"""
A person's projects: finding, creating, opening and deleting them.

Every function that finds a project takes the person whose it is, so that nobody reaches another's.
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
    Return App Builder's LLMClient, or None on a platform where ``manage.py initialize_app_builder`` hasn't run.

    :returns: The Smarter admin's LLMClient named :data:`~smarter.apps.frontoffice.appbuilder.const.APP_BUILDER_LLMCLIENT_NAME`.
    """
    owner = smarter_cached_objects.smarter_admin_user_profile
    llmclient = LLMClient.objects.filter(user_profile=owner, name=APP_BUILDER_LLMCLIENT_NAME).first()
    return llmclient


def projects_of(user: User) -> QuerySet[AppProject]:
    """
    Return a person's projects, the one they worked on last first.

    :param user: The person.
    :returns: Their projects, in each account of theirs. Each has the time of its conversation's last message in
        ``last_message_at``, which :func:`worked_on_at` reads.
    """
    messages = PromptMessage.objects.filter(prompt_id=OuterRef("prompt_id")).order_by("-sequence")
    projects = AppProject.objects.filter(user_profile__user=user)
    projects = projects.annotate(last_message_at=Subquery(messages.values("created_at")[:1]))
    # Coalesce is the project's own time where there is no message, and Greatest the later of the two times.
    worked_on = Greatest(Coalesce("last_message_at", "updated_at"), "updated_at")
    return projects.order_by(worked_on.desc(), "-pk")


def worked_on_at(project: AppProject) -> datetime.datetime:
    """
    Return when a person last worked on a project: their conversation's last message, or the project's last change.

    :param project: The project, as :func:`projects_of` or :func:`project_of` found it. For one that was just created or
        read otherwise, it is the project's last change.
    :returns: The time.
    """
    last_message_at: Optional[datetime.datetime] = getattr(project, "last_message_at", None)
    # every saved project has the time of its last change: only one that was never saved doesn't.
    changed_at = project.updated_at or timezone.now()
    if last_message_at is None:
        return changed_at
    return max(last_message_at, changed_at)


def explains_git(project: AppProject) -> bool:
    """
    Return whether App Builder explains git and GitHub to a project's person, who may never have used them.

    :param project: The project.
    :returns: False if the person made another app in the last :data:`GIT_REMINDER_DAYS` days, or else True.
    """
    recently = timezone.now() - datetime.timedelta(days=GIT_REMINDER_DAYS)
    others = AppProject.objects.filter(user_profile__user_id=project.user_profile.user_id, created_at__gte=recently)
    made_another = others.exclude(pk=project.pk).exists()
    return not made_another


def project_of(user: User, hashed_id: str) -> Optional[AppProject]:
    """
    Return one of a person's projects, or None if they have no such project.

    :param user: The person.
    :param hashed_id: The project's hashed id.
    :returns: The project, or None, also for a project that is somebody else's.
    """
    project_id = AppProject.id_from_hashed_id(hashed_id)
    if project_id is None:
        return None
    project = projects_of(user).select_related("prompt").filter(pk=project_id).first()
    return project


def create_project(user_profile: UserProfile, name: str = "") -> AppProject:
    """
    Create a project for a person, without a conversation yet: :func:`open_session` starts it.

    A worker generates its repository meanwhile.

    :param user_profile: The person, in the account that pays for the conversation.
    :param name: The app's name, or empty until it has one.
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

    A worker generates its repository again, whose files mention the name.

    :param project: The project.
    :param name: The app's new name.
    """
    project.name = name
    project.save()
    app_renamed.send(sender=rename_project, project_id=project.pk)


def open_session(project: AppProject, llmclient: LLMClient, url: str) -> Prompt:
    """
    Return a project's chat session, and start one if the project has none.

    Two browser tabs may open a new project at once, so the project's row is locked while its session is started.

    :param project: The project.
    :param llmclient: App Builder's LLMClient.
    :param url: The url of the LLMClient's chat api, which the session is saved with.
    :returns: The session, which the prompt history's purge leaves alone.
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
    Delete a conversation for good, with every copy of its messages that the platform's history has.

    The messages, the tool calls and the rest of the session are deleted with its row. The history of the LLMClient's
    requests and that of the plugin selectors hold messages too, and know the session by its key only. The team's runs
    end, and are deleted with their members' own conversations.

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
    Delete a project's conversation for good, and keep the app: its files, its requirements and its decisions.

    App Builder's own notes are what it remembers of the conversation, so they are deleted with it.

    The next time that the project is opened, :func:`open_session` starts a new conversation.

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
    # its messages are gone, so the project's own time says that the person worked on it now.
    project.save()
    app_session_forgotten.send(sender=forget_session, project_id=project.pk, prompt_id=session_id)


def delete_project(project: AppProject) -> None:
    """
    Delete a project, with its files, its records and its whole conversation.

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
