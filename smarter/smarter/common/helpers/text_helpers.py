"""
Escaping of text for display in HTML and in Slack.

A message to Slack can contain text that users or programs have written, e.g. the log of a Job. In such text, Slack
interprets sequences like ``<!channel>`` as commands, which would notify every member of the channel. :func:`escape`
prevents this.
"""


def escape(text: str) -> str:
    """
    Escape the characters ``&``, ``<`` and ``>`` as HTML entities.

    These are the reserved characters of Slack's ``mrkdwn`` format as well as of HTML. Quotes aren't escaped, unlike in
    :func:`html.escape`, because Slack would display the entity. The result is therefore not safe in an HTML attribute.

    .. code-block:: python

        escape("<!channel> R&D")  # "&lt;!channel&gt; R&amp;D"

    :param text: The text.
    :returns: The escaped text.
    """
    # "&" first, so that the "&" of the entities that the other two become isn't escaped again.
    escaped = text.replace("&", "&amp;")
    escaped = escaped.replace("<", "&lt;")
    escaped = escaped.replace(">", "&gt;")
    return escaped


__all__ = ["escape"]
