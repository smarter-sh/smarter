"""The text of an email that a person attaches, saved from their mail program as an .eml file."""

import re
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

from bs4 import BeautifulSoup

from .text import joined

EMAIL_HEADERS = re.compile(
    rb"^(from|to|subject|date|received|return-path|message-id|mime-version|delivered-to):", re.I | re.M
)
"""The start of a header line that an email has, e.g. ``Subject: Lunch``."""

EMAIL_HEADERS_WITHIN = 8192
"""How many of the first bytes are searched for the headers."""

MINIMUM_HEADERS = 3
"""How many different headers a file has at least, to count as an email."""

SHOWN_HEADERS = ("From", "To", "Cc", "Date", "Subject")
"""The headers that the LLM reads."""


def is_email(content: bytes) -> bool:
    """
    Return whether a file is an email.

    :param content: The file's bytes.
    :returns: True if it begins with the headers of one.
    """
    # the headers end at the first empty line.
    head = re.split(rb"\r?\n\r?\n", content[:EMAIL_HEADERS_WITHIN], maxsplit=1)[0]
    found = {name.lower() for name in EMAIL_HEADERS.findall(head)}
    return len(found) >= MINIMUM_HEADERS


def body_text(message: EmailMessage) -> str:
    """
    Return the text of an email's body.

    :param message: The email.
    :returns: Its plain text, or else the text of its HTML.
    """
    body = message.get_body(preferencelist=("plain", "html"))
    if body is None:
        return ""
    # a part of an EmailMessage is a MIMEPart, which has get_content() too.
    text = str(body.get_content())
    if body.get_content_subtype() == "html":
        text = BeautifulSoup(text, "lxml").get_text("\n", strip=True)
    return text


def email_text(content: bytes) -> str:
    """
    Return the text of an email: who wrote it to whom, its subject, its body, and its attachments' names.

    :param content: The file's bytes.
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
