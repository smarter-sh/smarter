"""
Ownership: which resources on the platform belong to an app.

Exporting an app and removing an app both begin with the same question: which resources did this app create? A user may
have many resources that have nothing to do with the app, and Smarter must neither export nor delete those.

**How it works**

A resource belongs to an app if the app applied the resource's manifest. App Builder records this in
``AppFile.applied_digest``, and keeps the record even if the user later edits or deletes the manifest.

- :func:`applied_files` returns the manifests that the app has applied.
- :func:`app_resources` returns the resources of those manifests that still exist, and that the user still owns.
- :func:`stored_data` selects the Databases and FileStores from them, because these hold the app's data.
- :func:`stored_names` returns the names of the Databases and FileStores, such as ``Database clinic``. The ``removal``
  module compares them with the names in the archive that the user downloaded.
"""

from dataclasses import dataclass

from smarter.apps.backoffice.storage.models import Database, FileStore
from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.appbuilder.manifests import ManifestIdentity, own_resource
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject


@dataclass(frozen=True)
class AppResource:
    """
    A resource that an app created, together with the manifest that declares it.

    :func:`app_resources` creates one :class:`AppResource` for each resource that still exists. ``file`` is the
    manifest, which may have been edited or deleted since, and ``resource`` is the resource's row in the database.
    """

    file: AppFile
    resource: MetaDataWithOwnershipModel


def applied_files(project: AppProject) -> list[AppFile]:
    """
    Return the manifests that were applied, including those since deleted from the project, ordered by path.

    :param project: The project.
    :returns: The manifests.
    """
    files = AppFile.objects.filter(project=project).exclude(kind="").exclude(applied_digest="")
    return list(files.order_by("path"))


def app_resources(project: AppProject) -> list[AppResource]:
    """
    Return the resources that an app created and that still exist on the platform.

    :param project: The project.
    :returns: The resources, ordered by the paths of their manifests. Resources that belong to another user, or that
        this app never applied, are excluded.
    """
    resources = []
    for file in applied_files(project):
        resource = own_resource(project.user_profile, ManifestIdentity(kind=file.kind, name=file.name))
        if resource is not None:
            resources.append(AppResource(file=file, resource=resource))
    return resources


def stored_data(resources: list[AppResource]) -> tuple[list[Database], list[FileStore]]:
    """
    Return the resources that store an app's data.

    :param resources: The app's resources.
    :returns: The Databases, and the FileStores.
    """
    databases = []
    file_stores = []
    for item in resources:
        if isinstance(item.resource, Database):
            databases.append(item.resource)
        if isinstance(item.resource, FileStore):
            file_stores.append(item.resource)
    return databases, file_stores


def stored_names(resources: list[AppResource]) -> set[str]:
    """
    Return the qualified names of the resources that store an app's data.

    :param resources: The app's resources.
    :returns: The names, in the format of :func:`stored_name`.
    """
    databases, file_stores = stored_data(resources)
    names = {stored_name(database) for database in databases}
    names.update(stored_name(file_store) for file_store in file_stores)
    return names


def stored_name(stored: Database | FileStore) -> str:
    """
    Return a name, qualified by kind, that distinguishes a Database from a FileStore of the same name.

    :param stored: The Database or FileStore.
    :returns: The kind and name, e.g. ``Database clinic``.
    """
    kind = SAMKinds.DATABASE.value if isinstance(stored, Database) else SAMKinds.FILE_STORE.value
    return f"{kind} {stored.name}"


__all__ = ["AppResource", "app_resources", "applied_files", "stored_data", "stored_name", "stored_names"]
