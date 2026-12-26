"""Helpers for the receivers of Django signals."""

from typing import Any


def get_sender_name(sender: Any) -> str:
    """
    Return a readable name for the sender of a signal.

    :param sender: The class, or the bound method, that sent the signal.
    :returns: The class's name, or the method's with its object's class, e.g. ``SmarterHarness.harness``.
    """
    if isinstance(sender, type):
        return sender.__name__
    return f"{sender.__self__.__class__.__name__}.{sender.__name__}"


__all__ = ["get_sender_name"]
