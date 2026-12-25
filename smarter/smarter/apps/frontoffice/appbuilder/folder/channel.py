"""
The messages between App Builder and a connected folder's cli, in Redis.

A prompt puts an operation in the connection's queue and waits for its result. The cli's request for its next operation
waits for that queue. Nothing here is a record: the conversation has every operation and its output, so each key expires
by itself. If Redis restarts, an operation that was on its way is lost, and the prompt is told that it doesn't know what
became of it.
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
"""The start of each key's name."""

CONNECTION_SECONDS = 75
"""How long a connection lasts after the cli's last request.

The cli sends one at least every 25 seconds.
"""

POLL_SECONDS = 24
"""How long the cli's request for its next operation waits, below the 30 seconds that a proxy may allow a request."""

WAIT_SECONDS = 4
"""How long one command waits in Redis, below the cache's own socket timeout of 5 seconds."""

RESULT_SECONDS = 300
"""How long a result is kept for the prompt that waits for it."""

ANSWER_SECONDS = 15
"""How much longer than the operation itself a prompt waits, for the messages to travel."""


class FolderNotConnectedError(Exception):
    """The project has no connected folder, or the cli stopped."""


class FolderConnection(AppBuilderModel):
    """A connected folder, as the cli last described it."""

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
    Return the Redis connection of Django's default cache.

    :returns: The connection.
    """
    connection: Redis = get_redis_connection("default")
    return connection


def connection_key(project_id: int) -> str:
    """
    Return the key of a project's connection.

    :param project_id: The project's id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}:folder:{project_id}"


def queue_key(connection_id: str) -> str:
    """
    Return the key of the operations that wait for a connection's cli.

    :param connection_id: The connection's id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}:operations:{connection_id}"


def result_key(operation_id: str) -> str:
    """
    Return the key of an operation's result.

    :param operation_id: The operation's id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}:result:{operation_id}"


def new_id() -> str:
    """
    Return an id that nobody can guess.

    :returns: 32 hexadecimal characters.
    """
    return uuid.uuid4().hex


def save_connection(project_id: int, connection: FolderConnection) -> None:
    """
    Save a project's connection, for :data:`CONNECTION_SECONDS` more.

    :param project_id: The project's id.
    :param connection: The connection.
    """
    redis().set(connection_key(project_id), connection.model_dump_json(), ex=CONNECTION_SECONDS)


def connection_of(project_id: int) -> Optional[FolderConnection]:
    """
    Return a project's connection.

    :param project_id: The project's id.
    :returns: The connection, or None if no cli is connected.
    """
    saved = redis().get(connection_key(project_id))
    if saved is None:
        return None
    try:
        return FolderConnection.model_validate_json(saved)  # type: ignore[arg-type]
    except ValidationError:
        # another release of the platform wrote it. The cli connects again.
        logger.warning("project %s: its connection can't be read", project_id)
        return None


def keep_connection(project_id: int) -> None:
    """
    Keep a project's connection for :data:`CONNECTION_SECONDS` more, because its cli sent a request.

    :param project_id: The project's id.
    """
    redis().expire(connection_key(project_id), CONNECTION_SECONDS)


def end_connection(project_id: int, connection_id: str) -> None:
    """
    End a project's connection.

    :param project_id: The project's id.
    :param connection_id: The connection's id.
    """
    redis().delete(connection_key(project_id), queue_key(connection_id))


def wait_for(key: str, seconds: float) -> Optional[bytes]:
    """
    Wait for the first message of a list, and take it.

    :param key: The list's key.
    :param seconds: How long to wait.
    :returns: The message, or None if none came.
    """
    deadline = time.monotonic() + seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        # Redis reads a timeout of 0 as forever.
        wait = max(1, min(WAIT_SECONDS, round(remaining)))
        # BLPOP answers with the list's key and the message, or None.
        popped = redis().blpop([key], timeout=wait)
        if popped:
            message: bytes = popped[1]  # type: ignore[index,assignment]
            return message


def next_operation(project_id: int, connection_id: str, seconds: float = POLL_SECONDS) -> Optional[Operation]:
    """
    Wait for the next operation of a connection.

    :param project_id: The project's id.
    :param connection_id: The connection's id.
    :param seconds: How long to wait.
    :returns: The operation, or None if there is none yet.
    """
    keep_connection(project_id)
    message = wait_for(queue_key(connection_id), seconds)
    keep_connection(project_id)
    if message is None:
        return None
    return Operation.model_validate_json(message)


def save_result(operation_id: str, result: OperationResult) -> None:
    """
    Give an operation's result to the prompt that waits for it.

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
    Ask a project's cli to do something in the folder, and wait for what became of it.

    :param project_id: The project's id.
    :param operation: The operation.
    :returns: The result. Its status is ``failed`` if the cli didn't answer in time.
    :raises FolderNotConnectedError: If no cli is connected.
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
    # LREM returns how many it removed: one that is still in the queue never reached the cli.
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
