"""
Create an app's database, with its Secrets and its SqlConnection, and delete it (ADR-054).

A worker creates the database when its manifest is applied. The two logins' passwords go in SAM Secrets of the person's,
and the app's login in a SqlConnection, which SqlPlugins name.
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
"""The most characters that may follow ``app_`` in a database's name, which the stored procedures check too."""


def database_name_of(database: Database) -> str:
    """
    Return the name on the server of a Database's database, e.g. ``app_123456789012_42_clinic_7``.

    Whoever reads the server's list of databases sees whose each one is: its account's number, without the hyphens, and
    its owner's user id. The user's name is left out, because it is often an email address. The Database's own name
    follows, cut short if it is long, then its id, which makes the whole name unique.

    :param database: The Database, which is saved.
    :returns: The name.
    """
    user_profile = database.user_profile
    account_number = user_profile.account.account_number or ""
    account_digits = re.sub(r"[^0-9]", "", account_number)
    owner = f"{account_digits}_{user_profile.user.pk}".strip("_")
    database_id = str(database.pk)
    # the two underscores separate the name from the owner before it and the id after it.
    room = MAX_NAME_LENGTH - len(owner) - len(database_id) - 2
    words = re.sub(r"[^a-z0-9]+", "_", database.name.lower())
    words = words.strip("_")[:room].strip("_")
    parts = [owner, words, database_id]
    # a name without a single letter or digit leaves no words.
    name = "_".join(part for part in parts if part)
    return f"{APP_DATABASE_PREFIX}{name}"


def is_complete(database: Database) -> bool:
    """
    Whether a Database is ready, and still has the Secret and the SqlConnection that were made for it.

    :param database: The Database.
    :returns: True if there is nothing to create.
    """
    return database.is_ready and database.connection_id is not None and database.owner_password_id is not None


def refuse_taken_names(database: Database) -> None:
    """
    Refuse to create a database whose Secrets or SqlConnection have names that the person uses for something else.

    :param database: The Database.
    :raises AppStorageRefusedError: If a name is taken, naming it.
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
    Save one of the logins' passwords in a Secret of the person's.

    :param database: The Database.
    :param secret: The Secret to update, or None for a new one.
    :param name: The new Secret's name.
    :param description: What the new Secret is for.
    :param password: The password.
    :returns: The Secret.
    """
    if secret is None:
        secret = Secret(user_profile=database.user_profile, name=name, description=description)
    secret.encrypted_value = Secret.encrypt(password)
    secret.expires_at = None
    secret.save()
    return secret


def save_connection(database: Database, logins: server.AppDatabaseLogins, password: Secret) -> SqlConnection:
    """
    Save the SqlConnection with the app's login.

    :param database: The Database, which has its name on the server.
    :param logins: The database's logins.
    :param password: The Secret with the app's password.
    :returns: The SqlConnection.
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
    Create a Database's database, its logins, their Secrets and the SqlConnection, unless it has them already.

    It is safe to run again, e.g. after it failed halfway: it then gives the logins new passwords.

    :param database_id: The Database's id.
    :returns: The Database, or None if it was deleted since.
    :raises AppStorageRefusedError: If a name that it needs is taken.
    :raises AppStorageError: If the database server refuses.
    """
    with transaction.atomic():
        # locked, so that two workers never give the same logins different passwords.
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
    Record why a Database couldn't be created, for its owner.

    :param database_id: The Database's id.
    :param error: What went wrong.
    """
    database = Database.objects.filter(pk=database_id).first()
    if database is None:
        return
    database.status = Database.StatusChoices.FAILED
    database.status_reason = error.message
    database.save()


def owner_password_of(database: Database) -> str:
    """
    Return the password of the person's login.

    :param database: The Database.
    :returns: The password, which is only for its owner, and for the commands that Smarter runs as them.
    :raises AppStorageRefusedError: If its Secret is gone.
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
    Delete a database from the server for good, after a final backup.

    The database isn't deleted when the backup fails. It gets a new owner's password for the backup, because the Secret
    with the old one may be deleted already.

    :param database_name: The database's name on the server. One that doesn't exist is not an error.
    :returns: The key of the final backup, or empty if the database held nothing.
    :raises AppStorageError: If the server refuses, or the backup fails.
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
