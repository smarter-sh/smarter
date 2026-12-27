"""
The channel: how App Builder and the Smarter CLI exchange operations and results.

App Builder sometimes needs the user's computer to do something, such as write a file or run ``git status``. The CLI on
that computer can send requests to Smarter, but cannot receive any. ``channel.py`` connects the two with queues in
Redis: App Builder adds an operation to a queue, and the CLI retrieves the operation with its next request.

**How it works**

For example, App Builder runs ``git status`` in the folder of the clinic's app:

1. The CLI requests its next operation. :func:`next_operation` waits up to :data:`POLL_SECONDS` seconds for one, a
   technique called long polling. If none arrives, the CLI sends the request again.
2. App Builder's tool calls :func:`run_operation`, which adds the operation to the queue, and waits for the result.
3. :func:`next_operation` returns the operation to the CLI, and the CLI runs ``git status``.
4. The CLI sends the output in another request, and :func:`save_result` stores it.
5. :func:`run_operation` returns the output to App Builder's tool.

**How Smarter knows that a folder is connected**

:func:`save_connection` stores a :class:`FolderConnection` in Redis, where it expires after :data:`CONNECTION_SECONDS`
seconds. The CLI's requests extend the expiry, so the connection of a CLI that has stopped expires by itself.

**When an operation has no result**

If the CLI never retrieved the operation, :func:`run_operation` removes the operation from the queue, and reports that
nothing was done. If the CLI retrieved the operation but returned no result, the outcome is unknown.
:func:`run_operation` then tells the LLM to check the folder before it tries again.

Every key in Redis expires. The conversation keeps the permanent record of each operation and its output.
"""

import time
import uuid
from typing import Optional

from django_redis import get_redis_connection
from pydantic import Field, ValidationError
from redis import Redis

from smarter.apps.frontoffice.appbuilder.assistant.permissions import PermissionRules
from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .contract import GitState, Operation, OperationResult

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

KEY_PREFIX = "smarter:appbuilder"
"""The prefix of all of App Builder's Redis keys."""

CONNECTION_SECONDS = 75
"""The time, in seconds, after the CLI's last request at which a connection expires.

The CLI sends a request at least every 25 seconds.
"""

POLL_SECONDS = 24
"""The timeout, in seconds, of a long poll for the next operation.

It is below 30 seconds, a common request timeout of proxies.
"""

WAIT_SECONDS = 4
"""The timeout, in seconds, of each blocking Redis command.

It is below the cache's socket timeout of 5 seconds. :func:`wait_for` repeats the command for longer waits.
"""

RESULT_SECONDS = 300
"""The lifetime, in seconds, of a queued operation and of a stored result."""

ANSWER_SECONDS = 15
"""The time, in seconds, that a prompt waits for a result in addition to the operation's own timeout.

It allows for the transmission of the operation and its result.
"""


class FolderNotConnectedError(Exception):
    """
    Raised by :func:`run_operation` when the project has no connected folder.

    Either the user never ran ``smarter app connect``, or the CLI has stopped and its connection has expired.
    """


class FolderConnection(AppBuilderModel):
    """
    The connection between a project and a folder on the user's computer, as last reported by the CLI.

    The CLI's first request creates a :class:`FolderConnection`, with a new ``connection_id``. A later connection of the
    same project replaces it. With each synchronization, the CLI reports the folder's permission rules and the state of
    its git repository, and :func:`~smarter.apps.frontoffice.appbuilder.folder.sync.sync_folder` updates ``rules``,
    ``git``, ``conflicts`` and ``is_synced``.
    """

    connection_id: str
    folder_id: str
    folder_name: str
    computer: str = ""
    client_version: str = ""
    is_synced: bool = Field(default=False, description="Whether the cli has compared the folder with the project.")
    rules: PermissionRules = Field(default_factory=PermissionRules)
    git: GitState = Field(default_factory=GitState)
    conflicts: list[str] = Field(default_factory=list)


def redis() -> Redis:
    """
    Return the Redis client of Django's default cache.

    :returns: The client.
    """
    connection: Redis = get_redis_connection("default")
    return connection


def connection_key(project_id: int) -> str:
    """
    Return the Redis key of a project's connection.

    :param project_id: The project's id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}:folder:{project_id}"


def queue_key(connection_id: str) -> str:
    """
    Return the Redis key of a connection's queue of pending operations.

    :param connection_id: The connection's id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}:operations:{connection_id}"


def result_key(operation_id: str) -> str:
    """
    Return the Redis key of an operation's result.

    :param operation_id: The operation's id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}:result:{operation_id}"


def new_id() -> str:
    """
    Return a random, unguessable id.

    :returns: A version 4 UUID, as 32 hexadecimal characters.
    """
    return uuid.uuid4().hex


def save_connection(project_id: int, connection: FolderConnection) -> None:
    """
    Save a project's connection, and reset its expiry to :data:`CONNECTION_SECONDS`.

    :param project_id: The project's id.
    :param connection: The connection.
    """
    redis().set(connection_key(project_id), connection.model_dump_json(), ex=CONNECTION_SECONDS)


def connection_of(project_id: int) -> Optional[FolderConnection]:
    """
    Return a project's connection.

    :param project_id: The project's id.
    :returns: The connection, or None if no CLI is connected or the saved connection cannot be parsed.
    """
    saved = redis().get(connection_key(project_id))
    if saved is None:
        return None
    try:
        return FolderConnection.model_validate_json(saved)  # type: ignore[arg-type]
    except ValidationError:
        # the connection was saved by a different release of the platform. The CLI must reconnect.
        logger.warning("project %s: its connection can't be read", project_id)
        return None


def keep_connection(project_id: int) -> None:
    """
    Reset the expiry of a project's connection to :data:`CONNECTION_SECONDS`, in response to a request from its CLI.

    :param project_id: The project's id.
    """
    redis().expire(connection_key(project_id), CONNECTION_SECONDS)


def end_connection(project_id: int, connection_id: str) -> None:
    """
    Delete a project's connection and its queue of pending operations.

    :param project_id: The project's id.
    :param connection_id: The connection's id.
    """
    redis().delete(connection_key(project_id), queue_key(connection_id))


def wait_for(key: str, seconds: float) -> Optional[bytes]:
    """
    Remove and return the first message of a Redis list, waiting for one if the list is empty.

    :param key: The key of the list.
    :param seconds: The maximum time to wait, in seconds.
    :returns: The message, or None if the wait timed out.
    """
    deadline = time.monotonic() + seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        # Redis interprets a timeout of 0 as no timeout.
        wait = max(1, min(WAIT_SECONDS, round(remaining)))
        # BLPOP returns the list's key and the message, or None if it timed out.
        popped = redis().blpop([key], timeout=wait)
        if popped:
            message: bytes = popped[1]  # type: ignore[index,assignment]
            return message


def next_operation(project_id: int, connection_id: str, seconds: float = POLL_SECONDS) -> Optional[Operation]:
    """
    Wait for a connection's next operation, and keep the connection alive.

    :param project_id: The project's id.
    :param connection_id: The connection's id.
    :param seconds: The maximum time to wait, in seconds.
    :returns: The operation, or None if the wait timed out.
    """
    keep_connection(project_id)
    message = wait_for(queue_key(connection_id), seconds)
    keep_connection(project_id)
    if message is None:
        return None
    return Operation.model_validate_json(message)


def save_result(operation_id: str, result: OperationResult) -> None:
    """
    Store an operation's result, which unblocks the prompt that is waiting for it.

    :param operation_id: The operation's id.
    :param result: The result.
    """
    key = result_key(operation_id)
    pipeline = redis().pipeline()
    pipeline.rpush(key, result.model_dump_json())
    pipeline.expire(key, RESULT_SECONDS)
    pipeline.execute()


def run_operation(project_id: int, operation: Operation) -> OperationResult:
    """
    Send an operation to a project's CLI, and wait for its result.

    :param project_id: The project's id.
    :param operation: The operation.
    :returns: The result, whose status is ``failed`` if the CLI did not respond in time.
    :raises FolderNotConnectedError: If no CLI is connected.
    """
    connection = connection_of(project_id)
    if connection is None:
        raise FolderNotConnectedError()
    logger.debug("project %s: operation %s, %s", project_id, operation.id, operation.kind)
    message = operation.model_dump_json()
    queue = queue_key(connection.connection_id)
    pipeline = redis().pipeline()
    pipeline.rpush(queue, message)
    pipeline.expire(queue, RESULT_SECONDS)
    pipeline.execute()
    answer = wait_for(result_key(operation.id), operation.timeout_seconds + ANSWER_SECONDS)
    if answer is not None:
        return OperationResult.model_validate_json(answer)
    # LREM returns the number of removed elements. If the operation was still queued, the CLI never received it.
    removed = redis().lrem(queue, 1, message)
    if removed:
        return OperationResult(status="failed", message="The person's computer didn't answer, so nothing was done.")
    logger.warning("project %s: operation %s has no result", project_id, operation.id)
    return OperationResult(
        status="failed",
        message="The person's computer didn't say whether this was done. Check the folder before you try it again.",
    )


__all__ = [
    "CONNECTION_SECONDS",
    "POLL_SECONDS",
    "FolderConnection",
    "FolderNotConnectedError",
    "connection_of",
    "end_connection",
    "keep_connection",
    "new_id",
    "next_operation",
    "run_operation",
    "save_connection",
    "save_result",
]
