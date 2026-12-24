"""Text helper functions."""


def escape(text: str) -> str:
    """
    Escape the characters that markup reserves, ``&``, ``<`` and ``>``, as HTML entities.

    Use it on text that is not markup, so that it is shown as it is: a log or an LLM's message posted to Slack,
    whose ``mrkdwn`` reserves the same three characters, and where it then cannot mention people or channels, e.g.
    ``<!channel>``. Unlike :func:`html.escape`, it leaves quotes as they are.

    :param text: The text.
    :returns: The text, escaped.
    """
    # "&" first, so that the "&" of the entities that the other two become isn't escaped again.
    escaped = text.replace("&", "&amp;")
    escaped = escaped.replace("<", "&lt;")
    escaped = escaped.replace(">", "&gt;")
    return escaped


__all__ = ["escape"]
