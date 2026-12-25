"""
Remove an app from Smarter: delete the resources that it made, once the person has downloaded it.

Each resource is deleted by its broker, as ``smarter delete`` does, so one that something else uses stays, and the person is
told what uses it. Smarter keeps a final backup of a Database and the files of a FileStore for 30 days. The project itself,
its conversation, and the Secrets that the person entered stay: the person deletes those with their own commands.
"""

from typing import Literal

from pydantic import Field

from smarter.apps.core.platform import services
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.signals import (
    app_removal_failed,
    app_removal_initiated,
    app_removal_succeeded,
)

from .resources import AppResource, app_resources, applied_files, stored_names
from .state import forget_pack, pack_of


class RemovalRefusedError(Exception):
    """The app can't be removed, because its current data hasn't been downloaded."""


class AppRemovedItem(AppBuilderModel):
    """What became of deleting one resource."""

    path: str
    kind: str
    name: str
    status: Literal["deleted", "kept"]
    message: str = Field(default="", description="Why it was kept, or empty.")


def check_download(project: AppProject, resources: list[AppResource]) -> None:
    """
    Refuse to remove an app whose data isn't in a file that the person downloaded.

    :param project: The project.
    :param resources: The app's resources.
    :raises RemovalRefusedError: If there is no such file, or a Database or FileStore was made since.
    """
    pack = pack_of(project.pk)
    if pack is None or not pack.is_downloaded:
        raise RemovalRefusedError()
    if not stored_names(resources) <= pack.stored_names:
        raise RemovalRefusedError()


def set_not_applied(file: AppFile) -> None:
    """
    Remember that a manifest's resource isn't on the platform any more.

    :param file: The manifest.
    """
    AppFile.objects.filter(pk=file.pk).update(applied_digest="", applied_at=None, apply_error="")


def delete_resources(project: AppProject, resources: list[AppResource]) -> list[AppRemovedItem]:
    """
    Delete resources, each before those that it uses.

    The kinds are deleted in the reverse of the order in which they are applied. That doesn't say which of two LLMClients
    asks the other, so what was refused is tried again for as long as something else could be deleted.

    :param project: The project.
    :param resources: The resources.
    :returns: What became of each.
    """
    user = project.user_profile.user
    waiting = sorted(resources, key=lambda item: SAMKinds.apply_rank(item.file.kind), reverse=True)
    results = {}
    has_progress = True
    while waiting and has_progress:
        has_progress = False
        refused = []
        for item in waiting:
            file = item.file
            reason = services.delete_with_broker(file.kind, item.resource, user)
            if reason:
                refused.append(item)
            else:
                set_not_applied(file)
                has_progress = True
            status: Literal["deleted", "kept"] = "kept" if reason else "deleted"
            results[file.pk] = AppRemovedItem(
                path=file.path, kind=file.kind, name=file.name, status=status, message=reason
            )
        waiting = refused
    return list(results.values())


def remove_app(project: AppProject) -> list[AppRemovedItem]:
    """
    Delete the resources that an app made.

    :param project: The project.
    :returns: What became of each. Empty if the app has none on the platform.
    :raises RemovalRefusedError: If the person hasn't downloaded the app's current data.
    """
    app_removal_initiated.send(sender=remove_app, project_id=project.pk)
    resources = app_resources(project)
    try:
        check_download(project, resources)
    except RemovalRefusedError:
        app_removal_failed.send(sender=remove_app, project_id=project.pk, count=len(resources))
        raise
    results = delete_resources(project, resources)
    remaining = {item.file.pk for item in app_resources(project)}
    for file in applied_files(project):
        # its resource was deleted earlier, by somebody else.
        if file.pk not in remaining:
            set_not_applied(file)
    kept = [result for result in results if result.status == "kept"]
    if not kept:
        # the next removal needs a new download. One that something else kept can be tried again.
        forget_pack(project.pk)
        app_removal_succeeded.send(sender=remove_app, project_id=project.pk, count=len(results))
    else:
        app_removal_failed.send(sender=remove_app, project_id=project.pk, count=len(kept))
    return results


__all__ = ["AppRemovedItem", "RemovalRefusedError", "remove_app"]
