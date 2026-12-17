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
"""

from typing import Optional

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from pydantic import SecretStr

from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterException


class SmarterToolCallEncryptionError(SmarterException):
    """A tool call, or its result, could not be encrypted or decrypted: its queue has no key, or the wrong one."""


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


__all__ = [
    "SmarterToolCallEncryptionError",
    "decrypt_for_queue",
    "encrypt_for_queue",
    "fernet_for_queue",
    "key_setting_for_queue",
    "keys_for_queue",
]
