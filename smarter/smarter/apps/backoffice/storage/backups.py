"""
Back up app databases to the platform's private object storage bucket (ADR-054).

Backups are created with ``mariadb-dump``, as SQL that any MariaDB or MySQL server can load. The output is compressed as
it is written to a temporary directory, and the resulting file is then uploaded.

``mariadb-dump`` connects with the database owner's login, whose privileges are limited to that one database. The
credentials are passed through a pipe, so that the password is never written to disk.
"""

import gzip
import os
import subprocess  # nosec B404
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from django.utils import timezone

from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib import logging

from . import server
from .const import BACKUP_PREFIX
from .exceptions import AppStorageError

logger = logging.getSmarterLogger(__name__)

DUMP_TIMEOUT = 3600
"""The maximum time, in seconds, to wait for ``mariadb-dump`` to exit after it closes its output.

It does not limit the duration of the dump itself.
"""

LAST_LINE = b"-- Dump completed"
"""The prefix of the last line of a complete dump.

A dump that does not end with it was truncated.
"""

MAX_ERROR = 500
"""The maximum number of bytes of ``mariadb-dump``'s error output to include in an exception."""


def option_file_text(username: str, password: str) -> str:
    """
    Return the contents of a MariaDB option file that provides ``mariadb-dump`` with its connection parameters.

    An option file is used because a password passed on the command line would be visible in the host's process list.

    :param username: The database login.
    :param password: The login's password.
    :returns: The contents of the option file.
    """
    # inside double quotes, an option file treats a backslash as an escape character.
    escaped = password.replace("\\", "\\\\").replace('"', '\\"')
    lines = [
        "[client]",
        f"host={server.server_host()}",
        f"port={server.server_port()}",
        f"user={username}",
        f'password="{escaped}"',
        # a server on a private network may have a self-signed certificate, or none.
        "disable-ssl-verify-server-cert",
    ]
    return "\n".join(lines) + "\n"


@contextmanager
def option_pipe(text: str) -> Generator[int, None, None]:
    """
    Provide the contents of an option file through a pipe, which keeps them in memory only.

    :param text: The contents of the option file. They must fit in the pipe's buffer, which is typically 64 KB, because
        they are written before the reader starts.
    :yields: The file descriptor of the pipe's read end, which is closed when the context exits.
    """
    read_end, write_end = os.pipe()
    try:
        try:
            os.write(write_end, text.encode("utf-8"))
        finally:
            # the reader reaches end-of-file only after the write end is closed.
            os.close(write_end)
        yield read_end
    finally:
        os.close(read_end)


def write_dump(database_name: str, option_text: str, path: Path) -> None:
    """
    Write a gzip-compressed dump of a database to a file.

    :param database_name: The name of the database on the server.
    :param option_text: The contents of the option file that holds the login credentials.
    :param path: The path of the file to write.
    :raises AppStorageError: If ``mariadb-dump`` fails, or its output is truncated.
    """
    last_line = b""
    with (
        tempfile.TemporaryFile() as errors,
        gzip.open(path, "wb") as output,
        option_pipe(option_text) as options,
    ):
        command = [
            "mariadb-dump",
            # --defaults-file must be the first option, and prevents any other option file from being read.
            # /dev/fd/<number> is the path of the pipe's file descriptor.
            f"--defaults-file=/dev/fd/{options}",
            # dump a consistent snapshot without locking tables, so that the app can keep using the database.
            "--single-transaction",
            "--quick",
            "--skip-lock-tables",
            "--no-tablespaces",
            "--triggers",
            database_name,
        ]
        # injection is not possible: the command is a list, so no shell interprets it, and database_name was generated
        # by databases.database_name_of(). pass_fds makes the subprocess inherit the pipe.
        with subprocess.Popen(  # nosec B603
            command, stdout=subprocess.PIPE, stderr=errors, pass_fds=(options,)
        ) as process:
            assert process.stdout is not None  # nosec B101
            for line in process.stdout:
                output.write(line)
                if line.strip():
                    last_line = line
            return_code = process.wait(timeout=DUMP_TIMEOUT)
        errors.seek(0)
        error = errors.read(MAX_ERROR).decode("utf-8", "replace").strip()
    if return_code != 0:
        raise AppStorageError(f"the backup failed: {error}")
    if not last_line.startswith(LAST_LINE):
        raise AppStorageError("the backup was cut short")


def dump(database_name: str, username: str, password: str, path: Path) -> bool:
    """
    Write a gzip-compressed dump of a database to a file, unless the database is empty.

    :param database_name: The name of the database on the server.
    :param username: The owner's database login.
    :param password: The login's password.
    :param path: The path of the file to write.
    :returns: True if the dump was written, or False if the database has no tables or views.
    :raises AppStorageError: If the server cannot be reached, or the dump fails.
    """
    if not server.table_names(username, password, database_name):
        return False
    write_dump(database_name, option_file_text(username, password), path)
    return True


def back_up(database_name: str, username: str, password: str, prefix: str = BACKUP_PREFIX) -> str:
    """
    Back up a database to the private bucket.

    :param database_name: The name of the database on the server.
    :param username: The owner's database login.
    :param password: The login's password.
    :param prefix: The key prefix, in the bucket, under which to store the backup.
    :returns: The object key of the backup, or an empty string if the database has no tables or views.
    :raises AppStorageError: If the dump fails.
    :raises StorageServiceError: If the upload fails.
    """
    written_at = timezone.now().strftime("%Y%m%dT%H%M%S")
    key = f"{prefix}/{database_name}/{written_at}.sql.gz"
    with tempfile.TemporaryDirectory(prefix="app-database-") as folder_name:
        path = Path(folder_name) / "dump.sql.gz"
        if not dump(database_name, username, password, path):
            return ""
        infrastructure.storage.put_file(key, path, "application/gzip")
    logger.info("backed up app database %s", database_name)
    return key


__all__ = ["back_up", "dump"]
