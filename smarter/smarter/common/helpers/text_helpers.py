"""Helpers for text."""


def escape(text: str) -> str:
    """
    Escape ``&``, ``<`` and ``>`` as HTML entities.

    These are also the reserved characters of Slack's ``mrkdwn`` format, in which unescaped text could mention users or
    channels, e.g. ``<!channel>``. Unlike :func:`html.escape`, this function doesn't escape quotes.

    :param text: The text.
    :returns: The escaped text.
    """
    # "&" first, so that the "&" of the entities that the other two become isn't escaped again.
    escaped = text.replace("&", "&amp;")
    escaped = escaped.replace("<", "&lt;")
    escaped = escaped.replace(">", "&gt;")
    return escaped


__all__ = ["escape"]
