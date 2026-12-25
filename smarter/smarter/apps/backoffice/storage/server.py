"""
The database server that holds the databases of its users' apps (ADR-054).

Each app has a database of its own there, with two logins: ``<name>_owner``, the person's, which may do anything in
that one database, and ``<name>_app``, the app's, which may only read and change rows.

Smarter creates, closes, measures and deletes these databases with the stored procedures of ``data/app-databases.sql``,
which accept only the names of app databases. It calls them as an account that may call them and do nothing else, so
that a fault in Smarter can't reach the platform's own database, nor another one on the same server.
``manage.py initialize_app_storage`` installs the procedures and creates the account (:func:`install`), whose password
it keeps in a SAM Secret of the Smarter admin's.

The server is Smarter's own MariaDB, or the one that ``SMARTER_APP_STORAGE_DATABASE_HOST`` names.
"""

import secrets
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

import pymysql
from pymysql.connections import Connection
from pymysql.constants import CLIENT
from pymysql.converters import escape_string

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.secret.models import Secret
from smarter.common.conf import smarter_settings
from smarter.lib import logging

from .const import (
    GRANTED_PROCEDURES,
    PROCEDURES_DATABASE,
    PROCEDURES_PATH,
    STORAGE_ACCOUNT,
)
from .exceptions import AppStorageError

logger = logging.getSmarterLogger(__name__)

CONNECT_TIMEOUT = 10
"""How long to wait for the server, in seconds."""

STATEMENT_TIMEOUT = 120
"""How long to wait for a statement's result, in seconds."""

SCRIPT_TIMEOUT = 600
"""How long to wait for one statement of an SQL script, in seconds."""

PASSWORD_BYTES = 24
"""The random bytes of a generated password, which make 32 characters."""


def new_password() -> str:
    """
    Return a random password, of letters, digits, hyphens and underscores.

    :returns: The password.
    """
    return secrets.token_urlsafe(PASSWORD_BYTES)


@dataclass(frozen=True)
class AppDatabaseLogins:
    """An app database's two logins.

    Its passwords are left out of its ``repr()``, and so of the log.
    """

    owner_username: str
    owner_password: str = field(repr=False)
    app_username: str
    app_password: str = field(repr=False)


def server_host() -> str:
    """
    Return the host name of the server that holds the apps' databases.

    :returns: The host name.
    """
    return smarter_settings.app_storage_database_host or smarter_settings.subsystem_sql_host


def server_port() -> int:
    """
    Return the TCP port of the server that holds the apps' databases.

    :returns: The port.
    """
    return smarter_settings.app_storage_database_port or smarter_settings.subsystem_sql_port


@contextmanager
def connect(
    username: str, password: str, database: str = "", timeout: int = STATEMENT_TIMEOUT, client_flag: int = 0
) -> Iterator[Connection]:
    """
    Connect to the server, and disconnect afterwards.

    :param username: The login.
    :param password: Its password.
    :param database: The database to use, or empty for none.
    :param timeout: How long to wait for a statement's result, in seconds.
    :param client_flag: More of the client's capabilities, e.g. ``CLIENT.MULTI_STATEMENTS``.
    :returns: The connection, whose every statement is saved at once.
    :raises AppStorageError: If the server can't be reached, or refuses the login or a statement.
    """
    try:
        connection = pymysql.connect(
            host=server_host(),
            port=server_port(),
            user=username,
            password=password,
            database=database or None,
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=CONNECT_TIMEOUT,
            read_timeout=timeout,
            write_timeout=timeout,
            client_flag=CLIENT.MULTI_RESULTS | client_flag,
        )
    except pymysql.MySQLError as e:
        raise AppStorageError(f"could not connect to the app database server: {error_text(e)}") from e
    try:
        yield connection
    except pymysql.MySQLError as e:
        raise AppStorageError(f"the app database server refused: {error_text(e)}") from e
    finally:
        connection.close()


def error_text(error: pymysql.MySQLError) -> str:
    """
    Return what a database error says, without its number.

    :param error: The error, whose arguments are its number and its text.
    :returns: The text.
    """
    return str(error.args[-1]) if error.args else type(error).__name__


def procedure_statements() -> list[str]:
    """
    Return the statements that create the stored procedures.

    :returns: The statements of ``data/app-databases.sql``, which ``$$`` separates.
    """
    text = PROCEDURES_PATH.read_text(encoding="utf-8")
    statements = [part.strip() for part in text.split("\n$$")]
    return [statement for statement in statements if statement]


def install(admin_username: str, admin_password: str) -> None:
    """
    Install the stored procedures, and the account that Smarter calls them as, with a new password.

    It is safe to run again: the procedures are replaced, and the apps' databases are left alone.

    :param admin_username: The server's administrator.
    :param admin_password: Their password.
    :raises AppStorageError: If the server refuses.
    """
    password = new_password()
    # the account's password is a value of its own, but the statement that sets it takes it only as text.
    quoted = escape_string(password)
    account = f"'{STORAGE_ACCOUNT}'@'%'"
    with connect(admin_username, admin_password) as connection, connection.cursor() as cursor:
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{PROCEDURES_DATABASE}` CHARACTER SET utf8mb4")
        cursor.execute(f"USE `{PROCEDURES_DATABASE}`")
        for statement in procedure_statements():
            cursor.execute(statement)
        cursor.execute(f"CREATE USER IF NOT EXISTS {account}")
        # whatever an earlier version granted.
        cursor.execute(f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM {account}")
        for procedure in GRANTED_PROCEDURES:
            cursor.execute(f"GRANT EXECUTE ON PROCEDURE `{PROCEDURES_DATABASE}`.`{procedure}` TO {account}")
        cursor.execute(f"ALTER USER {account} IDENTIFIED BY '{quoted}'")
    save_storage_password(password)
    logger.info("installed %s stored procedures for app databases", len(GRANTED_PROCEDURES))


def save_storage_password(password: str) -> None:
    """
    Save the password of Smarter's account on the server in a SAM Secret of the Smarter admin's.

    :param password: The password.
    """
    owner = smarter_cached_objects.smarter_admin_user_profile
    secret = Secret.objects.filter(user_profile=owner, name=STORAGE_ACCOUNT).first()
    if secret is None:
        description = "The password with which Smarter manages the databases of its users' apps."
        secret = Secret(user_profile=owner, name=STORAGE_ACCOUNT, description=description)
    secret.encrypted_value = Secret.encrypt(password)
    secret.expires_at = None
    secret.save()


def storage_password() -> str:
    """
    Return the password of Smarter's account on the server.

    :returns: The password.
    :raises AppStorageError: If the server isn't set up.
    """
    owner = smarter_cached_objects.smarter_admin_user_profile
    # a Secret is readable by its owner only, so no other account can name this one in a connection of its own.
    secret = Secret.objects.filter(user_profile=owner, name=STORAGE_ACCOUNT).first()
    password = secret.get_secret(update_last_accessed=False) if secret is not None else None
    if not password:
        raise AppStorageError("app databases aren't set up: run manage.py initialize_app_storage")
    return password


def call(procedure: str, arguments: Sequence[str] = ()) -> Sequence[Sequence[object]]:
    """
    Call one of the stored procedures.

    :param procedure: Its name, one of :data:`~.const.GRANTED_PROCEDURES`.
    :param arguments: Its arguments, which are sent as values.
    :returns: The rows that it returns, if any.
    :raises AppStorageError: If the server refuses, e.g. a name that isn't an app database's.
    """
    password = storage_password()
    with connect(STORAGE_ACCOUNT, password, PROCEDURES_DATABASE) as connection, connection.cursor() as cursor:
        placeholders = ", ".join(["%s"] * len(arguments))
        cursor.execute(f"CALL `{procedure}`({placeholders})", tuple(arguments))
        rows = cursor.fetchall()
    return rows


def create_database(name: str) -> AppDatabaseLogins:
    """
    Create an app's database and its logins, with new passwords.

    For a database that exists already, it only gives the logins new passwords.

    :param name: The database's name, e.g. ``app_123456789012_42_clinic_7``.
    :returns: The logins. Smarter shows the person the owner's password, and never the LLM.
    :raises AppStorageError: If the server refuses.
    """
    logins = AppDatabaseLogins(
        owner_username=f"{name}_owner",
        owner_password=new_password(),
        app_username=f"{name}_app",
        app_password=new_password(),
    )
    call("create_app_database", [name, logins.owner_password, logins.app_password])
    logger.info("created app database %s", name)
    return logins


def close_database(name: str) -> None:
    """
    Stop an app's database from taking more data, because it is full: its data can still be read and deleted.

    :param name: The database's name.
    :raises AppStorageError: If the server refuses.
    """
    call("close_app_database", [name])
    logger.info("closed app database %s to new data", name)


def open_database(name: str) -> None:
    """
    Let an app's database take data again.

    :param name: The database's name.
    :raises AppStorageError: If the server refuses.
    """
    call("open_app_database", [name])
    logger.info("opened app database %s to new data", name)


def drop_database(name: str) -> None:
    """
    Delete an app's database for good, with its data and its logins.

    :param name: The database's name. One that doesn't exist is not an error.
    :raises AppStorageError: If the server refuses.
    """
    call("drop_app_database", [name])
    logger.info("deleted app database %s", name)


def database_sizes() -> dict[str, int]:
    """
    Return the size of every app's database.

    :returns: The bytes of its tables and indexes, as the server last estimated them, by the database's name.
    :raises AppStorageError: If the server refuses.
    """
    sizes = {}
    for name, size in call("app_database_sizes"):
        sizes[str(name)] = int(str(size))
    return sizes


def table_names(username: str, password: str, database: str) -> list[str]:
    """
    Return the names of a database's tables and views.

    :param username: The login.
    :param password: Its password.
    :param database: The database.
    :returns: The names.
    :raises AppStorageError: If the server refuses.
    """
    with connect(username, password, database) as connection, connection.cursor() as cursor:
        cursor.execute("SHOW TABLES")
        rows = cursor.fetchall()
    return [str(row[0]) for row in rows]


def run_script(username: str, password: str, database: str, sql: str) -> None:
    """
    Run the statements of an SQL script, in order, until one fails.

    The server separates the statements, so a script may define a trigger, whose body has semicolons in it. MariaDB
    saves each change to a table's structure at once, so what ran before a statement that fails stays done.

    :param username: The login, whose rights are all that the script has.
    :param password: Its password.
    :param database: The database.
    :param sql: The script.
    :raises AppStorageError: If a statement fails, with what the server said.
    """
    with (
        connect(username, password, database, SCRIPT_TIMEOUT, CLIENT.MULTI_STATEMENTS) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(sql)
        # each statement has a result of its own, and an error is raised when its result is read.
        while cursor.nextset():
            pass


__all__ = [
    "AppDatabaseLogins",
    "close_database",
    "connect",
    "create_database",
    "database_sizes",
    "drop_database",
    "install",
    "open_database",
    "run_script",
    "server_host",
    "server_port",
    "table_names",
]
