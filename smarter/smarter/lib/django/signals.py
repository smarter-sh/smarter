"""
Identification of the sender of a Django signal in log messages.

Django passes the sender to each receiver as an object, which can be a class or a method. :func:`get_sender_name`
returns a short name for either.
"""

from typing import Any


def get_sender_name(sender: Any) -> str:
    """
    Return the short name of the sender of a signal, for a log message.

    .. code-block:: python

        get_sender_name(dict)  # "dict"

    :param sender: The class or bound method that sent the signal.
    :returns: The name of the class, or the class and name of the method, e.g. ``SmarterHarness.harness``.
    """
    if isinstance(sender, type):
        return sender.__name__
    return f"{sender.__self__.__class__.__name__}.{sender.__name__}"


__all__ = ["get_sender_name"]
