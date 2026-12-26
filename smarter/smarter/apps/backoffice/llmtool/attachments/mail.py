"""
Extract the text of an attached email, which the user exported from their mail client as an ``.eml`` file.

An email is a text file, so it is recognized by its headers (:func:`is_email`) rather than by a file signature.
"""

import re
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

from bs4 import BeautifulSoup

from .text import joined

EMAIL_HEADERS = re.compile(
    rb"^(from|to|subject|date|received|return-path|message-id|mime-version|delivered-to):", re.I | re.M
)
"""Matches the start of a header line that is characteristic of an email, e.g. ``Subject: Lunch``."""

EMAIL_HEADERS_WITHIN = 8192
"""The number of leading bytes of a file that are searched for email headers."""

MINIMUM_HEADERS = 3
"""The number of distinct :data:`EMAIL_HEADERS` that a file must contain to be treated as an email."""

SHOWN_HEADERS = ("From", "To", "Cc", "Date", "Subject")
"""The headers that are included in the text sent to the LLM."""


def is_email(content: bytes) -> bool:
    """
    Return whether a file is an email.

    :param content: The file's contents.
    :returns: True if the file begins with a header block that contains at least :data:`MINIMUM_HEADERS` of the
        :data:`EMAIL_HEADERS`.
    """
    # the header block ends at the first empty line.
    head = re.split(rb"\r?\n\r?\n", content[:EMAIL_HEADERS_WITHIN], maxsplit=1)[0]
    found = {name.lower() for name in EMAIL_HEADERS.findall(head)}
    return len(found) >= MINIMUM_HEADERS


def body_text(message: EmailMessage) -> str:
    """
    Return the text of an email's body.

    :param message: The email.
    :returns: The plain-text body if there is one, or else the text extracted from the HTML body, or an empty string if
        the email has neither.
    """
    body = message.get_body(preferencelist=("plain", "html"))
    if body is None:
        return ""
    # get_body() returns a MIMEPart, which also provides get_content().
    text = str(body.get_content())
    if body.get_content_subtype() == "html":
        text = BeautifulSoup(text, "lxml").get_text("\n", strip=True)
    return text


def email_text(content: bytes) -> str:
    """
    Return the text of an email: its principal headers, the file names of its attachments, and its body.

    The contents of the email's own attachments are not included.

    :param content: The file's contents.
    :returns: The text.
    """
    message = BytesParser(_class=EmailMessage, policy=policy.default).parsebytes(content)
    lines = []
    for name in SHOWN_HEADERS:
        value = message.get(name)
        if value:
            lines.append(f"{name}: {value}")
    for attachment in message.iter_attachments():
        filename = attachment.get_filename()
        if filename:
            lines.append(f"Attachment, not included: {filename}")
    lines.append("")
    lines.extend(body_text(message).splitlines())
    return joined(lines)


__all__ = ["email_text", "is_email"]
