"""
Encrypt the tool calls that travel through Redis to the tool worker and the Extension worker, and their results.

A remote tool call (ADR-038) is a Celery message that holds the call's endpoint, its headers, with the decrypted
credential, and its arguments, and its result comes back through the result backend. Both sit in Redis, where a
backup, a replica or a Redis user with broader access than intended would read them. So the app encrypts each call
before it queues it, the worker decrypts it, runs it, and encrypts its result, and the app decrypts that (issue
#1293). Redis, Celery and Flower see only ciphertext.

Each queue has keys of its own: the tools queue :attr:`~smarter.common.conf.settings.Settings.app_llmtool_tool_call_encryption_keys`,
the Extensions queue :attr:`~smarter.common.conf.settings.Settings.app_llmtool_extension_call_encryption_keys`, so
that neither restricted worker can read the other's calls. Each setting lists Fernet keys, separated by commas: the
first encrypts, and every one decrypts (:class:`~cryptography.fernet.MultiFernet`), so a key is rotated without
draining the queue.

A worker needs its queue's keys, so code that takes it over could read every call waiting on that queue. So each
call is also encrypted with a key of its own (issue #1304): :func:`seal_call` encrypts it with a fresh Fernet key,
and stores that key in Redis, encrypted with the queue's keys, under :func:`call_key_name`, for no longer than the app
waits for the call. The task carries only the encrypted call and its id. The worker claims the key with ``GETDEL``
(:func:`claim_call`), which removes it, and encrypts the call's result with it, which only the app, which kept it,
can read. Redis's ACL lets a worker's user run ``GETDEL`` on its queue's call keys, and no other command on them,
nor list keys. A call whose key is gone when its worker claims it, because something else claimed it, fails, and
both the worker and the app log it, so that stealing a call breaks it rather than reading it quietly.
"""

import uuid
from dataclasses import dataclass
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django_redis import get_redis_connection
from pydantic import SecretStr

from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterException

CALL_KEY_PREFIX = "tool_call_key"
"""The prefix of a call's key in Redis: :func:`call_key_name` adds the queue and the call's id.

It must not start like any other key pattern of a worker's Redis user, which would give the user every command on
it: Redis's ACL lets the user only ``GETDEL`` keys under ``tool_call_key:<its queue>:``.
"""


class SmarterToolCallEncryptionError(SmarterException):
    """A tool call, or its result, could not be encrypted or decrypted: its queue has no key, or the wrong one."""


class SmarterToolCallKeyClaimedError(SmarterToolCallEncryptionError):
    """A tool call's key was gone when its worker claimed it: something else claimed it, or it expired."""


@dataclass(frozen=True)
class SealedToolCall:
    """
    A tool call, encrypted with a key of its own, as the app sends it.

    :ivar call_id: The call's id, which names its key in Redis.
    :ivar token: The call, encrypted with its key.
    :ivar cipher: The call's key, which the app keeps to read the call's result.
    """

    call_id: str
    token: str
    cipher: Fernet


def keys_for_queue(queue: str) -> Optional[SecretStr]:
    """
    Return the keys of a tool-call queue: the Extensions queue's, or else the tools queue's.

    :param queue: The queue's name.
    :returns: The keys, separated by commas, or None if none is configured.
    """
    if queue == smarter_settings.app_extensions_tasks_celery_task_queue:
        return smarter_settings.app_llmtool_extension_call_encryption_keys
    return smarter_settings.app_llmtool_tool_call_encryption_keys


def key_setting_for_queue(queue: str) -> str:
    """
    Return the environment variable that holds a queue's keys, to name it in an error.

    :param queue: The queue's name.
    :returns: The variable's name.
    """
    if queue == smarter_settings.app_extensions_tasks_celery_task_queue:
        return "SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS"
    return "SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS"


def fernet_for_queue(queue: str) -> MultiFernet:
    """
    Return the cipher of a tool-call queue, from its keys.

    :param queue: The queue's name.
    :returns: The cipher: the first key encrypts, every one decrypts.
    :raises SmarterToolCallEncryptionError: If the queue has no key.
    """
    keys = keys_for_queue(queue)
    if keys is None:
        variable = key_setting_for_queue(queue)
        raise SmarterToolCallEncryptionError(f"{variable} is not set: tool calls on the {queue} queue can't be sent.")
    fernets = []
    for key in keys.get_secret_value().split(","):
        fernet = Fernet(key)
        fernets.append(fernet)
    cipher = MultiFernet(fernets)
    return cipher


def encrypt_for_queue(queue: str, text: str) -> str:
    """
    Encrypt a tool call, or its result, for a queue.

    :param queue: The queue's name.
    :param text: The call or the result, as JSON.
    :returns: The Fernet token, as text.
    :raises SmarterToolCallEncryptionError: If the queue has no key.
    """
    cipher = fernet_for_queue(queue)
    token = cipher.encrypt(text.encode("utf-8"))
    retval = token.decode("ascii")
    return retval


def decrypt_for_queue(queue: str, token: str) -> str:
    """
    Decrypt a tool call, or its result, that was encrypted for a queue.

    :param queue: The queue's name.
    :param token: The Fernet token.
    :returns: The call or the result, as JSON.
    :raises SmarterToolCallEncryptionError: If the queue has no key, or none of its keys decrypts the token: a
        token encrypted with a key that was removed, with another queue's key, or not a token at all.
    """
    cipher = fernet_for_queue(queue)
    try:
        text = cipher.decrypt(token.encode("ascii"))
    except (InvalidToken, UnicodeEncodeError) as e:
        variable = key_setting_for_queue(queue)
        raise SmarterToolCallEncryptionError(f"no key of {variable} decrypts this message.") from e
    retval = text.decode("utf-8")
    return retval


def call_key_name(queue: str, call_id: str) -> str:
    """
    Return the name of a call's key in Redis.

    :param queue: The queue the call is sent to.
    :param call_id: The call's id.
    :returns: The key's name, e.g. ``tool_call_key:tools_celery_task_queue:<id>``.
    """
    name = f"{CALL_KEY_PREFIX}:{queue}:{call_id}"
    return name


def seal_call(queue: str, call_json: str, ttl: int) -> SealedToolCall:
    """
    Encrypt a tool call with a fresh key, and store the key, encrypted with the queue's keys, for its worker to claim.

    :param queue: The queue the call is sent to.
    :param call_json: The call, as JSON.
    :param ttl: Seconds that the key is kept: as long as the app waits for the call, after which nobody would read its
        result.
    :returns: The call's id, the encrypted call, and its key.
    :raises SmarterToolCallEncryptionError: If the queue has no key.
    """
    call_id = uuid.uuid4().hex
    key = Fernet.generate_key()
    cipher = Fernet(key)
    token = cipher.encrypt(call_json.encode("utf-8")).decode("ascii")
    wrapped_key = encrypt_for_queue(queue, key.decode("ascii"))
    connection = get_redis_connection("default")
    connection.set(call_key_name(queue, call_id), wrapped_key, ex=max(1, ttl))
    sealed = SealedToolCall(call_id=call_id, token=token, cipher=cipher)
    return sealed


def claim_call(queue: str, call_id: str, token: str) -> tuple[str, Fernet]:
    """
    Claim a tool call's key, which removes it from Redis, and decrypt the call with it.

    :param queue: The queue the call arrived on.
    :param call_id: The call's id.
    :param token: The call, encrypted with its key.
    :returns: The call, as JSON, and its key, which encrypts the call's result.
    :raises SmarterToolCallKeyClaimedError: If the key is gone: something else claimed it, or it expired.
    :raises SmarterToolCallEncryptionError: If the queue's keys don't open the call's key, or the call's key doesn't
        open the call.
    """
    connection = get_redis_connection("default")
    wrapped_key = connection.getdel(call_key_name(queue, call_id))
    if wrapped_key is None:
        raise SmarterToolCallKeyClaimedError(f"the key of the call {call_id} was claimed already, or expired.")
    # redis-py returns bytes, since the connection doesn't decode responses.
    if isinstance(wrapped_key, bytes):
        wrapped_key = wrapped_key.decode("ascii")
    key = decrypt_for_queue(queue, str(wrapped_key))
    cipher = Fernet(key.encode("ascii"))
    try:
        call_json = cipher.decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError) as e:
        raise SmarterToolCallEncryptionError(f"the key of the call {call_id} doesn't open it.") from e
    return call_json, cipher


def discard_call(queue: str, sealed: SealedToolCall) -> None:
    """
    Delete a call's key, if its worker hasn't claimed it, so that the call can't be run after the app stops waiting.

    :param queue: The queue the call was sent to.
    :param sealed: The call.
    """
    connection = get_redis_connection("default")
    connection.delete(call_key_name(queue, sealed.call_id))


def encrypt_result(cipher: Fernet, text: str) -> str:
    """
    Encrypt a tool call's result with the call's own key.

    :param cipher: The call's key, from :func:`claim_call`.
    :param text: The result, as JSON.
    :returns: The Fernet token, as text.
    """
    token = cipher.encrypt(text.encode("utf-8")).decode("ascii")
    return token


def decrypt_result(sealed: SealedToolCall, token: str) -> str:
    """
    Decrypt a tool call's result with the call's own key, which the app kept.

    :param sealed: The call.
    :param token: The result, encrypted with the call's key.
    :returns: The result, as JSON.
    :raises SmarterToolCallEncryptionError: If the call's key doesn't open it.
    """
    try:
        text = sealed.cipher.decrypt(token.encode("ascii"))
    except (InvalidToken, UnicodeEncodeError) as e:
        raise SmarterToolCallEncryptionError(f"the key of the call {sealed.call_id} doesn't open its result.") from e
    retval = text.decode("utf-8")
    return retval


__all__ = [
    "CALL_KEY_PREFIX",
    "SealedToolCall",
    "SmarterToolCallEncryptionError",
    "SmarterToolCallKeyClaimedError",
    "call_key_name",
    "claim_call",
    "decrypt_result",
    "discard_call",
    "encrypt_result",
    "seal_call",
    "decrypt_for_queue",
    "encrypt_for_queue",
    "fernet_for_queue",
    "key_setting_for_queue",
    "keys_for_queue",
]
