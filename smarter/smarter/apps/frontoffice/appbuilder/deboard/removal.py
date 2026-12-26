"""
Remove an app from Smarter by deleting the resources that it created, after the user has downloaded its data.

Each resource is deleted by its broker, as with ``smarter delete``. A resource that is still in use is therefore kept,
and the reason is reported to the user. Smarter retains a final backup of each Database, and the files of each
FileStore, for 30 days. The project itself, its conversation, and the Secrets that the user entered are not deleted: the
user deletes those separately.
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
    """Raised when an app cannot be removed because its current data has not been downloaded."""


class AppRemovedItem(AppBuilderModel):
    """The outcome of deleting a resource."""

    path: str
    kind: str
    name: str
    status: Literal["deleted", "kept"]
    message: str = Field(default="", description="Why it was kept, or empty.")


def check_download(project: AppProject, resources: list[AppResource]) -> None:
    """
    Verify that the user has downloaded an archive that accounts for all of the app's data.

    :param project: The project.
    :param resources: The app's resources.
    :raises RemovalRefusedError: If the user has not downloaded an archive, or if a Database or FileStore was created
        after the archive was built.
    """
    pack = pack_of(project.pk)
    if pack is None or not pack.is_downloaded:
        raise RemovalRefusedError()
    if not stored_names(resources) <= pack.stored_names:
        raise RemovalRefusedError()


def set_not_applied(file: AppFile) -> None:
    """
    Record that a manifest's resource no longer exists on the platform.

    :param file: The manifest.
    """
    AppFile.objects.filter(pk=file.pk).update(applied_digest="", applied_at=None, apply_error="")


def delete_resources(project: AppProject, resources: list[AppResource]) -> list[AppRemovedItem]:
    """
    Delete resources, dependents before their dependencies.

    Resources are deleted in the reverse of the order in which their kinds are applied. That order does not resolve
    dependencies between resources of the same kind, e.g. LLMClients that call each other as agents, so resources that
    could not be deleted are retried for as long as each pass deletes at least one other resource.

    :param project: The project.
    :param resources: The resources.
    :returns: The outcome for each resource.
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
    Delete the resources that an app created.

    :param project: The project.
    :returns: The outcome for each resource, which is empty if the app has no resources on the platform.
    :raises RemovalRefusedError: If the user has not downloaded the app's current data.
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
        # also reset manifests whose resource had already been deleted by other means.
        if file.pk not in remaining:
            set_not_applied(file)
    kept = [result for result in results if result.status == "kept"]
    if not kept:
        # require a new download before the next removal. If any resource was kept, preserve the state, so that the user
        # can retry.
        forget_pack(project.pk)
        app_removal_succeeded.send(sender=remove_app, project_id=project.pk, count=len(results))
    else:
        app_removal_failed.send(sender=remove_app, project_id=project.pk, count=len(kept))
    return results


__all__ = ["AppRemovedItem", "RemovalRefusedError", "remove_app"]
