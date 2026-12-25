"""
Back up an app's database to the platform's private object storage (ADR-054).

``mariadb-dump`` writes the database as SQL, which any MariaDB or MySQL server can load, and the file is compressed on
the way to a temporary folder. It runs as the person's own login, which reaches this one database, and reads that
login from a pipe, so the password is never written to the disk.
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
"""How long a dump may take, in seconds."""

LAST_LINE = b"-- Dump completed"
"""How the last line of a whole dump begins.

A dump without it was cut short.
"""

MAX_ERROR = 500
"""The most characters of mariadb-dump's error that are kept."""


def option_file_text(username: str, password: str) -> str:
    """
    Return the option file that gives mariadb-dump its login.

    A password on the command line would show in the list of the machine's processes.

    :param username: The login.
    :param password: Its password.
    :returns: The file's text.
    """
    # inside double quotes, an option file treats a backslash as an escape character.
    escaped = password.replace("\\", "\\\\").replace('"', '\\"')
    lines = [
        "[client]",
        f"host={server.server_host()}",
        f"port={server.server_port()}",
        f"user={username}",
        f'password="{escaped}"',
        # the server of a private network has a certificate of its own making, or none.
        "disable-ssl-verify-server-cert",
    ]
    return "\n".join(lines) + "\n"


@contextmanager
def option_pipe(text: str) -> Generator[int, None, None]:
    """
    Offer an option file's text in a pipe, which holds it in memory until the command reads it.

    :param text: The option file's text, which is far shorter than the 64 KB that a pipe holds.
    :returns: The file descriptor to read it from, which is closed afterwards.
    """
    read_end, write_end = os.pipe()
    try:
        try:
            os.write(write_end, text.encode("utf-8"))
        finally:
            # the reader finds the end of the text only once the end that writes is closed.
            os.close(write_end)
        yield read_end
    finally:
        os.close(read_end)


def write_dump(database_name: str, option_text: str, path: Path) -> None:
    """
    Write a compressed dump of a database to a file.

    :param database_name: The database.
    :param option_text: The text of the option file with the login.
    :param path: The file to write.
    :raises AppStorageError: If mariadb-dump fails, or its output was cut short.
    """
    last_line = b""
    with (
        tempfile.TemporaryFile() as errors,
        gzip.open(path, "wb") as output,
        option_pipe(option_text) as options,
    ):
        command = [
            "mariadb-dump",
            # the option file must come first, and is the only one read. /dev/fd/<number> is the pipe's name as a file.
            f"--defaults-file=/dev/fd/{options}",
            # one consistent moment, without locking the app out while the dump runs.
            "--single-transaction",
            "--quick",
            "--skip-lock-tables",
            "--no-tablespaces",
            "--triggers",
            database_name,
        ]
        # the command is a list, so no shell reads it, and the name was made by databases.database_name_of().
        # pass_fds lets the command use the pipe.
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
    Write a compressed dump of a database to a file, unless it holds nothing.

    :param database_name: The database's name on the server.
    :param username: The person's login.
    :param password: Its password.
    :param path: The file to write.
    :returns: False if the database has no tables, so that there is nothing to keep.
    :raises AppStorageError: If the dump can't be made.
    """
    if not server.table_names(username, password, database_name):
        return False
    write_dump(database_name, option_file_text(username, password), path)
    return True


def back_up(database_name: str, username: str, password: str, prefix: str = BACKUP_PREFIX) -> str:
    """
    Back up a database to the private bucket.

    :param database_name: The database's name on the server.
    :param username: The person's login.
    :param password: Its password.
    :param prefix: The folder of the bucket.
    :returns: The backup's key, or empty if the database has no tables, so that there is nothing to keep.
    :raises AppStorageError: If the backup can't be made.
    :raises StorageServiceError: If it can't be saved.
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
