"""
Exceptions raised by the storage app.

The two classes distinguish failures that may be transient, which Celery tasks retry, from requests that cannot succeed
until the user changes something.
"""

from smarter.common.exceptions import SmarterException


class AppStorageError(SmarterException):
    """
    Raised when a storage operation fails.

    Typical causes are that the database server is unreachable, or has not been initialized. The message never contains
    a password.
    """


class AppStorageRefusedError(AppStorageError):
    """
    Raised when a request is invalid, or conflicts with the current state of the resource.

    Retrying the same request would fail again until the user resolves the cause.

    The message is displayed to the user, or returned to the LLM, that made the request.
    """


__all__ = ["AppStorageError", "AppStorageRefusedError"]
