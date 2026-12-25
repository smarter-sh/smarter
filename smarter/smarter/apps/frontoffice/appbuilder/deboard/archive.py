"""
The one file that takes an app out of Smarter: its repository, its Databases' SQL and its FileStores' files.

.. code-block:: text

    clinic-front-desk/
      README.md                      what is here, what differs from the platform, and how to load it elsewhere
      repository/                    every file of the app's repository
      databases/clinic.sql.gz        a whole SQL dump of each Database
      files/clinic_documents/...     every file of each FileStore

A Secret is listed by its name. Its value stays in Smarter, encrypted.
"""

import datetime
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path

from django.utils import timezone

from smarter.apps.backoffice.storage import server
from smarter.apps.backoffice.storage.backups import dump
from smarter.apps.backoffice.storage.databases import owner_password_of
from smarter.apps.backoffice.storage.files import files_in
from smarter.apps.backoffice.storage.models import Database, FileStore
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject, AppSecret
from smarter.apps.frontoffice.appbuilder.repositories import slug_of
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .differences import AppDifference, differences_of
from .resources import app_resources, stored_data, stored_name
from .state import LINK_SECONDS, DeboardPack, PackStep

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])

STORAGE_PREFIX = "data-exports/app-builder"
"""The folder of the private bucket.

Private storage deletes what is under ``data-exports/`` after a day.
"""

DIFFERENCE_TEXTS = {
    "new": "was never applied",
    "modified": "changed since it was applied",
    "deleted": "was deleted from the repository, and its resource is still on the platform",
    "missing": "was applied, and its resource isn't on the platform any more, or has another name",
    "changed": "was changed on the platform since it was applied",
    "unknown": "could not be compared, because its resource can't be read",
}
"""What the README says about each state of a difference."""


def difference_lines(differences: list[AppDifference]) -> list[str]:
    """
    Return the README's list of what the repository and the platform disagree on.

    :param differences: The differences.
    :returns: The lines, as markdown.
    """
    if not differences:
        return ["The repository and the platform agreed when this file was made."]
    lines = ["The repository and the platform disagreed on these when this file was made:", ""]
    for difference in differences:
        line = f"- `{difference.path}` ({difference.kind} {difference.name}) {DIFFERENCE_TEXTS[difference.state]}"
        if difference.fields:
            names = ", ".join(f"`{field}`" for field in difference.fields)
            line = f"{line}: {names}"
        lines.append(f"{line}.")
    return lines


def secret_lines(project: AppProject) -> list[str]:
    """
    Return the README's list of the Secrets that the app needs, by name.

    :param project: The project.
    :returns: The lines, as markdown.
    """
    secrets = AppSecret.objects.filter(project=project).order_by("name")
    if not secrets:
        return ["The app needs none."]
    lines = ["Their values are not in this file. Enter each one again wherever the app runs next:", ""]
    for secret in secrets:
        line = f"- `{secret.name}`"
        if secret.description:
            line = f"{line}: {secret.description}"
        lines.append(line)
    return lines


def data_lines(pack: DeboardPack) -> list[str]:
    """
    Return the README's part about the data.

    :param pack: The file, whose Databases and FileStores are known.
    :returns: The lines, as markdown.
    """
    lines = []
    if pack.databases:
        lines += [
            "Each file in `databases/` is a complete SQL dump, compressed with gzip. It has every table and row, and any",
            "MariaDB server can load it into an empty database:",
            "",
            "```console",
            "gunzip -c databases/NAME.sql.gz | mariadb --host HOST --user USER --password DATABASE",
            "```",
            "",
        ]
    if pack.file_stores:
        lines += ["Each folder in `files/` has every file of one FileStore, by its own path.", ""]
    if pack.left_out:
        lines += ["These hold no data: " + ", ".join(pack.left_out) + ".", ""]
    if not lines:
        return ["Smarter keeps no data for this app."]
    return lines[:-1]


def readme_text(project: AppProject, pack: DeboardPack, made_at: datetime.datetime) -> str:
    """
    Return the README that explains the file.

    :param project: The project.
    :param pack: The file.
    :param made_at: When the copy of the data was begun.
    :returns: The text, as markdown.
    """
    made = made_at.strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        f"# {project.name or 'My app'}",
        "",
        f"This is the whole app as Smarter had it on {made}. What was saved after that isn't in it.",
        "",
        "## The app",
        "",
        "`repository/` has every file of the app's repository, as App Builder had it. The files in `repository/src` are the",
        "app itself: manifests, which any Smarter platform applies with `smarter apply`. If the app has a repository on",
        "GitHub, that one has its history too, so keep working there.",
        "",
        "## Its data",
        "",
        *data_lines(pack),
        "",
        "## Its Secrets",
        "",
        *secret_lines(project),
        "",
        "## Differences",
        "",
        *difference_lines(pack.differences),
    ]
    return "\n".join(lines) + "\n"


def add_repository(archive: zipfile.ZipFile, root: str, project: AppProject) -> None:
    """
    Add the files of the app's repository.

    :param archive: The zip file.
    :param root: The folder that everything is in.
    :param project: The project.
    """
    for file in AppFile.objects.filter(project=project, is_deleted=False).order_by("path"):
        archive.writestr(f"{root}/repository/{file.path}", file.content)


def add_databases(
    archive: zipfile.ZipFile, root: str, folder: Path, databases: list[Database], pack: DeboardPack
) -> None:
    """
    Add an SQL dump of each Database.

    :param archive: The zip file.
    :param root: The folder that everything is in.
    :param folder: Where the dumps are written on the way.
    :param databases: The Databases.
    :param pack: The file, which lists each one.
    :raises AppStorageError: If a dump can't be made.
    """
    if not databases:
        # the platform's operator may not have set app databases up.
        return
    existing = server.database_sizes()
    for database in databases:
        path = folder / f"{database.name}.sql.gz"
        # the server knows best whether there is data: a Database whose last apply failed may still have its own.
        has_data = database.database_name in existing and dump(
            str(database.database_name), database.owner_username, owner_password_of(database), path
        )
        if not has_data:
            pack.left_out.append(stored_name(database))
            continue
        # the dump is compressed already.
        archive.write(path, f"{root}/databases/{path.name}", compress_type=zipfile.ZIP_STORED)
        path.unlink()
        pack.databases.append(stored_name(database))


def add_files(archive: zipfile.ZipFile, root: str, file_stores: list[FileStore], pack: DeboardPack) -> None:
    """
    Add every file of each FileStore.

    :param archive: The zip file.
    :param root: The folder that everything is in.
    :param file_stores: The FileStores.
    :param pack: The file, which lists each one.
    :raises StorageServiceError: If a file can't be read.
    """
    for file_store in file_stores:
        # one that is being applied again is pending for a moment, and has its files all the same.
        stored_files = files_in(file_store.folder) if file_store.folder else []
        if not stored_files:
            pack.left_out.append(stored_name(file_store))
            continue
        for stored in stored_files:
            content = infrastructure.storage.get_object(f"{file_store.folder}/{stored.key}")
            archive.writestr(f"{root}/files/{file_store.name}/{stored.key}", content)
        pack.file_stores.append(stored_name(file_store))


def build_pack(project: AppProject, pack: DeboardPack, report: Callable[[PackStep], None]) -> None:
    """
    Make the file, save it in private storage, and sign its link.

    :param project: The project.
    :param pack: The file, which this fills in.
    :param report: Called with each step as it begins.
    :raises AppStorageError: If a Database can't be dumped.
    :raises StorageServiceError: If private storage fails.
    """
    made_at = timezone.now()
    pack.made_at = made_at
    report("comparing")
    pack.differences = differences_of(project)
    databases, file_stores = stored_data(app_resources(project))
    root = slug_of(project.name)
    pack.file_name = f"{root}-{made_at:%Y-%m-%d}.zip"
    with tempfile.TemporaryDirectory(prefix="app-deboard-") as folder_name:
        folder = Path(folder_name)
        path = folder / "app.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            add_repository(archive, root, project)
            report("databases")
            add_databases(archive, root, folder, databases, pack)
            report("files")
            add_files(archive, root, file_stores, pack)
            archive.writestr(f"{root}/README.md", readme_text(project, pack, made_at))
        report("saving")
        pack.size_bytes = path.stat().st_size
        # the pack's id is random, so that the key can't be guessed.
        key = f"{STORAGE_PREFIX}/{project.pk}/{pack.pack_id}/{pack.file_name}"
        infrastructure.storage.put_file(key, path, "application/zip")
    pack.url = infrastructure.storage.presigned_url(key, expires_in=LINK_SECONDS, filename=pack.file_name)
    pack.link_expires_at = timezone.now() + datetime.timedelta(seconds=LINK_SECONDS)
    logger.info("project %s: its download has %s bytes", project.pk, pack.size_bytes)


__all__ = ["STORAGE_PREFIX", "build_pack", "readme_text"]
