"""
Client for the MariaDB server that hosts app databases (ADR-054).

Each app has a dedicated database with two logins. ``<name>_owner`` belongs to the Database's owner, and has full
control of that one database. ``<name>_app`` is used by the app, and can only read and modify rows.

Smarter creates, closes, measures and deletes these databases by calling the stored procedures defined in
``data/app-databases.sql``, which reject any name that is not that of an app database. It calls them with an account
whose only privilege is to execute them, so that a defect in Smarter cannot affect the platform's own database, or any
other database on the same server. ``manage.py initialize_app_storage`` calls :func:`install`, which installs the
procedures and creates the account. The account's password is stored in a SAM Secret that belongs to the Smarter admin.

The server is Smarter's own MariaDB server by default, or the one that ``SMARTER_APP_STORAGE_DATABASE_HOST`` specifies.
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
"""The timeout, in seconds, for connecting to the server."""

STATEMENT_TIMEOUT = 120
"""The default timeout, in seconds, for each network read or write while executing a statement."""

SCRIPT_TIMEOUT = 600
"""The timeout, in seconds, for each network read or write while running an SQL script.

In effect, it limits the time that each statement of the script may take to return its result.
"""

PASSWORD_BYTES = 24
"""The number of random bytes in a generated password, which are encoded as 32 characters."""


def new_password() -> str:
    """
    Generate a cryptographically secure random password.

    :returns: The password, which consists of letters, digits, hyphens and underscores.
    """
    return secrets.token_urlsafe(PASSWORD_BYTES)


@dataclass(frozen=True)
class AppDatabaseLogins:
    """
    The credentials of an app database's two logins.

    The passwords are excluded from ``repr()``, which prevents them from being logged inadvertently.
    """

    owner_username: str
    owner_password: str = field(repr=False)
    app_username: str
    app_password: str = field(repr=False)


def server_host() -> str:
    """
    Return the hostname of the server that hosts app databases.

    :returns: The configured hostname, or that of Smarter's own database server by default.
    """
    return smarter_settings.app_storage_database_host or smarter_settings.subsystem_sql_host


def server_port() -> int:
    """
    Return the TCP port of the server that hosts app databases.

    :returns: The configured port, or that of Smarter's own database server by default.
    """
    return smarter_settings.app_storage_database_port or smarter_settings.subsystem_sql_port


@contextmanager
def connect(
    username: str, password: str, database: str = "", timeout: int = STATEMENT_TIMEOUT, client_flag: int = 0
) -> Iterator[Connection]:
    """
    Open a connection to the server for the duration of a ``with`` block.

    :param username: The database login.
    :param password: The login's password.
    :param database: The default database of the connection, or an empty string for none.
    :param timeout: The timeout, in seconds, for each network read or write.
    :param client_flag: Additional MySQL client capability flags, e.g. ``CLIENT.MULTI_STATEMENTS``.
    :yields: The connection, which is in autocommit mode.
    :raises AppStorageError: If the connection fails, or the server returns an error within the block.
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
    Return the message of a database error, without its error number.

    :param error: The error, whose arguments are normally its number and its message.
    :returns: The message, or the name of the exception's class if it has no arguments.
    """
    return str(error.args[-1]) if error.args else type(error).__name__


def procedure_statements() -> list[str]:
    """
    Return the SQL statements that create the stored procedures.

    :returns: The statements of ``data/app-databases.sql``, which are delimited by ``$$``.
    """
    text = PROCEDURES_PATH.read_text(encoding="utf-8")
    statements = [part.strip() for part in text.split("\n$$")]
    return [statement for statement in statements if statement]


def install(admin_username: str, admin_password: str) -> None:
    """
    Install the stored procedures, and the account that Smarter uses to call them.

    The function is idempotent. Each run replaces the procedures, resets the account's privileges and assigns it a new
    password. Existing app databases are not affected.

    :param admin_username: The login of the server's administrator.
    :param admin_password: The administrator's password.
    :raises AppStorageError: If the connection fails, or the server rejects a statement.
    """
    password = new_password()
    # escape the password, because it is interpolated into the ALTER USER statement below.
    quoted = escape_string(password)
    account = f"'{STORAGE_ACCOUNT}'@'%'"
    with connect(admin_username, admin_password) as connection, connection.cursor() as cursor:
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{PROCEDURES_DATABASE}` CHARACTER SET utf8mb4")
        cursor.execute(f"USE `{PROCEDURES_DATABASE}`")
        for statement in procedure_statements():
            cursor.execute(statement)
        cursor.execute(f"CREATE USER IF NOT EXISTS {account}")
        # revoke any privileges that were granted by an earlier version.
        cursor.execute(f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM {account}")
        for procedure in GRANTED_PROCEDURES:
            cursor.execute(f"GRANT EXECUTE ON PROCEDURE `{PROCEDURES_DATABASE}`.`{procedure}` TO {account}")
        cursor.execute(f"ALTER USER {account} IDENTIFIED BY '{quoted}'")
    save_storage_password(password)
    logger.info("installed %s stored procedures for app databases", len(GRANTED_PROCEDURES))


def save_storage_password(password: str) -> None:
    """
    Store the password of Smarter's account on the server in a SAM Secret that belongs to the Smarter admin.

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
    :raises AppStorageError: If the server has not been initialized.
    """
    owner = smarter_cached_objects.smarter_admin_user_profile
    # only the owner of a Secret can read it, so no other user can reference this one in a connection.
    secret = Secret.objects.filter(user_profile=owner, name=STORAGE_ACCOUNT).first()
    password = secret.get_secret(update_last_accessed=False) if secret is not None else None
    if not password:
        raise AppStorageError("app databases aren't set up: run manage.py initialize_app_storage")
    return password


def call(procedure: str, arguments: Sequence[str] = ()) -> Sequence[Sequence[object]]:
    """
    Call one of the stored procedures.

    :param procedure: The name of the procedure, which must be one of
        :data:`~smarter.apps.backoffice.storage.const.GRANTED_PROCEDURES`.
    :param arguments: The procedure's arguments, which are passed as query parameters.
    :returns: The rows of the procedure's result set, if any.
    :raises AppStorageError: If the server is unreachable or has not been initialized, or the call fails, e.g. because
        an argument is not the name of an app database.
    """
    password = storage_password()
    with connect(STORAGE_ACCOUNT, password, PROCEDURES_DATABASE) as connection, connection.cursor() as cursor:
        placeholders = ", ".join(["%s"] * len(arguments))
        cursor.execute(f"CALL `{procedure}`({placeholders})", tuple(arguments))
        rows = cursor.fetchall()
    return rows


def create_database(name: str) -> AppDatabaseLogins:
    """
    Create an app database and its two logins, with newly generated passwords.

    If the database already exists, its data is preserved, and its logins are assigned new passwords and their default
    privileges.

    :param name: The name of the database, e.g. ``app_123456789012_42_clinic_7``.
    :returns: The credentials of the two logins. The owner's password may be shown to the Database's owner, but never to
        an LLM.
    :raises AppStorageError: If the operation fails on the server.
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
    Close an app database that has reached its size limit to new data.

    Both logins lose the privileges to insert and update rows, and the owner's login also loses those to create and
    alter tables. They can still read existing data, and delete it to free space.

    :param name: The name of the database.
    :raises AppStorageError: If the operation fails on the server.
    """
    call("close_app_database", [name])
    logger.info("closed app database %s to new data", name)


def open_database(name: str) -> None:
    """
    Reopen an app database to new data, by restoring the privileges that :func:`close_database` revoked.

    :param name: The name of the database.
    :raises AppStorageError: If the operation fails on the server.
    """
    call("open_app_database", [name])
    logger.info("opened app database %s to new data", name)


def drop_database(name: str) -> None:
    """
    Permanently delete an app database, including its data and logins.

    :param name: The name of the database. A database that does not exist is ignored.
    :raises AppStorageError: If the operation fails on the server.
    """
    call("drop_app_database", [name])
    logger.info("deleted app database %s", name)


def database_sizes() -> dict[str, int]:
    """
    Return the size of every app database on the server.

    :returns: The total size of each database's tables and indexes, in bytes, keyed by database name. The sizes are
        based on the server's table statistics, and are therefore approximate.
    :raises AppStorageError: If the operation fails on the server.
    """
    sizes = {}
    for name, size in call("app_database_sizes"):
        sizes[str(name)] = int(str(size))
    return sizes


def table_names(username: str, password: str, database: str) -> list[str]:
    """
    Return the names of the tables and views in a database.

    :param username: The database login.
    :param password: The login's password.
    :param database: The name of the database.
    :returns: The names.
    :raises AppStorageError: If the connection or the query fails.
    """
    with connect(username, password, database) as connection, connection.cursor() as cursor:
        cursor.execute("SHOW TABLES")
        rows = cursor.fetchall()
    return [str(row[0]) for row in rows]


def run_script(username: str, password: str, database: str, sql: str) -> None:
    """
    Execute the statements of an SQL script in order, stopping at the first that fails.

    The script is sent to the server in a single request, and the server separates its statements. A script can
    therefore contain compound statements, such as trigger definitions, whose bodies include semicolons.

    The script does not run in a transaction: the connection is in autocommit mode, and MariaDB implicitly commits every
    change to a table's structure, so the effects of the statements that precede the failure are not rolled back.

    :param username: The database login, whose privileges determine what the script can do.
    :param password: The login's password.
    :param database: The name of the database.
    :param sql: The script.
    :raises AppStorageError: If the connection or a statement fails. The message includes the server's error message.
    """
    with (
        connect(username, password, database, SCRIPT_TIMEOUT, CLIENT.MULTI_STATEMENTS) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(sql)
        # each statement returns its own result, and an error is raised only when the result is read.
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
