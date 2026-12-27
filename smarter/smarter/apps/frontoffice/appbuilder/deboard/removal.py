"""
Removal: how Smarter deletes an app's resources, without losing the user's data.

A user who no longer needs an app on Smarter can remove it. Smarter deletes every resource that the app created, such as
its LLMClients, Guardrails and Databases. Deleting a Database deletes its data, so Smarter first checks that the user
has downloaded the app.

**How it works**

:func:`remove_app` removes an app, in three steps:

1. :func:`check_download` checks that the user has downloaded an archive, and that the archive accounts for every
   Database and FileStore of the app. If it does not, :func:`remove_app` raises a :class:`RemovalRefusedError`, and
   deletes nothing.
2. :func:`delete_resources` deletes the resources, in the reverse of the order in which they were applied: an LLMClient
   before the Guardrail that it uses. Each kind's broker deletes the resource, exactly as ``smarter delete`` does.
3. :func:`remove_app` records that the manifests of the deleted resources are no longer applied.

If another resource still uses one of the app's resources, the broker refuses to delete it. For example, a second
LLMClient of the user's may use the clinic's Guardrail. Smarter then keeps the Guardrail, deletes the others, and
reports the reason to the user, who can try again later.

**What remains**

- The project, with its files and its conversation, and the Secrets that the user entered. The user deletes these
  separately.
- A final backup of each Database, and the files of each FileStore, for 30 days.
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
    """
    Raised when the user has not downloaded the app's current data, so that removing the app could destroy it.

    This is the case if the user never downloaded an archive, if the archive has expired, or if the app has a Database
    or FileStore that was created after the archive was built. Smarter has deleted nothing when it raises the error.
    """


class AppRemovedItem(AppBuilderModel):
    """
    The outcome of deleting one of an app's resources: whether Smarter deleted it or kept it, and why.

    When a user removes an app from Smarter, ``delete_resources()`` creates one ``AppRemovedItem`` for each resource
    that the app created on the platform, such as an LLMClient, a Guardrail or a Database. The web console receives them
    as the ``results`` of an ``AppRemovalResult``, in the response to the request that removed the app.

    A resource can be kept even though the request succeeded, because its broker refuses to delete a resource that
    another resource still uses. For example, a second LLMClient may still use the clinic's Guardrail.

    **Fields**

    - ``path``: the path, within the app's project, of the manifest that describes the resource.
    - ``kind`` and ``name``: the resource's SAM kind and name, which together identify it to the user.
    - ``status``: ``deleted``, or ``kept`` if the broker refused. A kept resource still exists and still works, and the
      user can try to remove the app again.
    - ``message``: the broker's reason for refusing. It is empty when ``status`` is ``deleted``.
    """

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
