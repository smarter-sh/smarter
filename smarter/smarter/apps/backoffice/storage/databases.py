"""
Provision and delete app databases, together with their Secrets and SqlConnections (ADR-054).

When a Database manifest is applied, a Celery worker calls :func:`provision`, which creates the database and its two
logins. The password of each login is stored in a SAM Secret that belongs to the Database's owner. The app's login is
also stored in a SqlConnection, which SqlPlugins reference in order to query the database.

:func:`remove` deletes a database, after taking a final backup. The operations on the database server itself are
implemented in :mod:`smarter.apps.backoffice.storage.server`.
"""

import re
from typing import Optional

from django.db import transaction
from django.utils import timezone

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.models import Secret
from smarter.lib import logging

from . import server
from .backups import back_up
from .const import APP_DATABASE_PREFIX, DELETED_PREFIX
from .exceptions import AppStorageError, AppStorageRefusedError
from .models import Database

logger = logging.getSmarterLogger(__name__)

MAX_NAME_LENGTH = 50
"""The maximum number of characters that may follow ``app_`` in the name of a database.

The stored procedures enforce the same limit.
"""


def database_name_of(database: Database) -> str:
    """
    Return the name that a Database is given on the database server, e.g. ``app_123456789012_42_clinic_7``.

    The name consists of the owner's account number without its hyphens, the owner's user id, the normalized name of the
    Database, truncated if necessary, and its primary key, which makes the name unique. An operator can therefore
    identify the owner of each database from the server's list of databases. The username is omitted, because it is
    often an email address.

    :param database: The Database, which must already be saved.
    :returns: The name of the database on the server.
    """
    user_profile = database.user_profile
    account_number = user_profile.account.account_number or ""
    account_digits = re.sub(r"[^0-9]", "", account_number)
    owner = f"{account_digits}_{user_profile.user.pk}".strip("_")
    database_id = str(database.pk)
    # reserve two characters for the underscores that separate the three parts.
    room = MAX_NAME_LENGTH - len(owner) - len(database_id) - 2
    words = re.sub(r"[^a-z0-9]+", "_", database.name.lower())
    words = words.strip("_")[:room].strip("_")
    parts = [owner, words, database_id]
    # words is empty if the Database's name has no ASCII letters or digits.
    name = "_".join(part for part in parts if part)
    return f"{APP_DATABASE_PREFIX}{name}"


def is_complete(database: Database) -> bool:
    """
    Return whether a Database is fully provisioned.

    :param database: The Database.
    :returns: True if the Database is ready, and still has its SqlConnection and the Secret with its owner's password.
    """
    return database.is_ready and database.connection_id is not None and database.owner_password_id is not None


def refuse_taken_names(database: Database) -> None:
    """
    Verify that the names of the Secrets and the SqlConnection to be created are not already in use.

    :param database: The Database.
    :raises AppStorageRefusedError: If the owner already has a resource of the same kind with one of these names. The
        message identifies the resource.
    """
    owner = database.user_profile
    names: list[tuple[type[Secret] | type[SqlConnection], str, str]] = []
    if database.owner_password_id is None:
        names.append((Secret, SAMKinds.SECRET.value, f"{database.name}_owner_password"))
    if database.connection_id is None:
        names.append((Secret, SAMKinds.SECRET.value, f"{database.name}_app_password"))
        names.append((SqlConnection, SAMKinds.SQL_CONNECTION.value, database.name))
    for model, kind, name in names:
        if model.objects.filter(user_profile=owner, name=name).exists():
            raise AppStorageRefusedError(
                f"You already have a {kind} named {name}, which this Database needs. Rename or delete it, then apply "
                "the Database again."
            )


def save_password(database: Database, secret: Optional[Secret], name: str, description: str, password: str) -> Secret:
    """
    Store the password of a database login in a Secret that belongs to the Database's owner.

    :param database: The Database.
    :param secret: The Secret to update, or None to create one.
    :param name: The name of the Secret, if one is created.
    :param description: The description of the Secret, if one is created.
    :param password: The password to store.
    :returns: The saved Secret.
    """
    if secret is None:
        secret = Secret(user_profile=database.user_profile, name=name, description=description)
    secret.encrypted_value = Secret.encrypt(password)
    secret.expires_at = None
    secret.save()
    return secret


def save_connection(database: Database, logins: server.AppDatabaseLogins, password: Secret) -> SqlConnection:
    """
    Create or update the SqlConnection that holds the app's login.

    :param database: The Database, whose ``database_name`` must be set.
    :param logins: The logins of the database.
    :param password: The Secret that holds the password of the app's login.
    :returns: The saved SqlConnection.
    """
    connection = database.connection
    if connection is None:
        description = f"The app's login to the database {database.name}: it reads and changes rows, and nothing else."
        connection = SqlConnection(
            user_profile=database.user_profile,
            name=database.name,
            description=description,
            kind=SAMKinds.SQL_CONNECTION.value,
        )
    connection.hostname = server.server_host()
    connection.port = server.server_port()
    connection.database = str(database.database_name)
    connection.username = logins.app_username
    connection.password = password
    connection.save()
    return connection


def provision(database_id: int) -> Optional[Database]:
    """
    Create the database of a Database, with its logins, Secrets and SqlConnection.

    A Database that is already complete is returned unchanged. The function is idempotent, so it can be retried after a
    partial failure. In that case, the logins are assigned new passwords.

    :param database_id: The primary key of the Database.
    :returns: The Database, or None if it no longer exists.
    :raises AppStorageRefusedError: If the name of a required Secret or SqlConnection is already in use.
    :raises AppStorageError: If the operation fails on the database server.
    """
    with transaction.atomic():
        # lock the row, so that concurrent workers cannot assign different passwords to the same logins.
        database = Database.objects.select_for_update().filter(pk=database_id).first()
        if database is None:
            return None
        if is_complete(database):
            return database
        refuse_taken_names(database)
        name = database.database_name or database_name_of(database)
        logins = server.create_database(name)
        database.database_name = name
        database.owner_password = save_password(
            database,
            database.owner_password,
            f"{database.name}_owner_password",
            f"Your password to the database {database.name}, as {logins.owner_username}.",
            logins.owner_password,
        )
        app_password = save_password(
            database,
            database.connection.password if database.connection else None,
            f"{database.name}_app_password",
            f"The app's password to the database {database.name}, as {logins.app_username}.",
            logins.app_password,
        )
        database.connection = save_connection(database, logins, app_password)
        database.status = Database.StatusChoices.READY
        database.status_reason = ""
        database.last_used_at = timezone.now()
        database.data_deleted_at = None
        database.final_backup = ""
        database.save()
    logger.info("Database %s is ready", database_id)
    return database


def record_failure(database_id: int, error: AppStorageError) -> None:
    """
    Set the status of a Database to failed, and record the reason, which is shown to its owner.

    :param database_id: The primary key of the Database. Nothing is recorded if it no longer exists.
    :param error: The error that prevented the database from being created.
    """
    database = Database.objects.filter(pk=database_id).first()
    if database is None:
        return
    database.status = Database.StatusChoices.FAILED
    database.status_reason = error.message
    database.save()


def owner_password_of(database: Database) -> str:
    """
    Return the password of the owner's database login.

    :param database: The Database.
    :returns: The password. It may be disclosed only to the owner, and used only for operations that Smarter performs on
        the owner's behalf.
    :raises AppStorageRefusedError: If the Secret that held the password no longer exists, or is empty.
    """
    secret = database.owner_password
    password = secret.get_secret(update_last_accessed=False) if secret is not None else None
    if not password:
        raise AppStorageRefusedError(
            "The Secret with the database's password is gone. Apply the Database's manifest again to make a new one."
        )
    return password


def remove(database_name: str) -> str:
    """
    Permanently delete a database from the server, after taking a final backup.

    If the backup fails, the database is not deleted. The backup runs with a newly generated owner's password, because
    the Secret that held the previous one may already have been deleted.

    :param database_name: The name of the database on the server. A database that does not exist is ignored.
    :returns: The object key of the final backup, or an empty string if the database was empty or did not exist.
    :raises AppStorageError: If the operation fails on the database server, or the dump fails.
    :raises StorageServiceError: If the backup cannot be uploaded.
    """
    if database_name not in server.database_sizes():
        return ""
    logins = server.create_database(database_name)
    key = back_up(database_name, logins.owner_username, logins.owner_password, DELETED_PREFIX)
    server.drop_database(database_name)
    return key


__all__ = [
    "database_name_of",
    "is_complete",
    "owner_password_of",
    "provision",
    "record_failure",
    "remove",
]
