"""Exceptions of the storage app."""

from smarter.common.exceptions import SmarterException


class AppStorageError(SmarterException):
    """The database server can't do what was asked, e.g. it can't be reached, or it isn't set up.

    Its message never holds a password.
    """


class AppStorageRefusedError(AppStorageError):
    """What was asked can't be done as things stand, and trying again won't help.

    Its message is written for the person who asked.
    """


__all__ = ["AppStorageError", "AppStorageRefusedError"]
