"""Join and decode the text of an attached document."""

from collections.abc import Iterable
from typing import Optional

from .const import DOCUMENT_PART_CHARACTERS, MAX_DOCUMENT_CHARACTERS
from .sql import without_rows

TRUNCATED_TEXT = "[The rest of the file is left out: it is too long.]"
"""The last line of a document whose text is longer than :data:`~.const.MAX_DOCUMENT_CHARACTERS`."""


def joined(lines: Iterable[str]) -> str:
    """
    Join lines of text until a document is as long as it may be.

    :param lines: The lines, which are read only as far as they are needed.
    :returns: The text, which ends with :data:`TRUNCATED_TEXT` if some of it was left out.
    """
    kept: list[str] = []
    length = 0
    for line in lines:
        room = MAX_DOCUMENT_CHARACTERS - length
        if len(line) >= room:
            kept.append(line[:room])
            kept.append(TRUNCATED_TEXT)
            break
        kept.append(line)
        # the line, and the line break after it.
        length += len(line) + 1
    text = "\n".join(kept)
    # a database can't store the character 0, which some PDFs' text has.
    return text.replace("\x00", "").strip()


def decoded(content: bytes) -> Optional[str]:
    """
    Decode a file that is text, whatever its extension: notes, CSV, JSON, YAML, HTML, source code.

    :param content: The file's bytes.
    :returns: The text, or None if the file isn't text.
    """
    encodings = ["utf-8-sig", "cp1252"]
    # a file that Windows saved as "Unicode" starts with one of these pairs of bytes, its byte order mark.
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    elif b"\x00" in content:
        # no text has the byte 0, and nearly every other kind of file does.
        return None
    for encoding in encodings:
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        return text
    return None


def plain_text(content: bytes, name: str = "") -> Optional[str]:
    """
    Return the text of a file that is text, as long as it may be.

    :param content: The file's bytes.
    :param name: The file's name. A long SQL file loses most of its rows: see
        :mod:`smarter.apps.backoffice.llmtool.attachments.sql`.
    :returns: The text, or None if the file isn't text.
    """
    text = decoded(content)
    if text is None:
        return None
    lines: Iterable[str] = text.splitlines()
    if name.lower().endswith(".sql") and len(text) > DOCUMENT_PART_CHARACTERS:
        lines = without_rows(lines)
    return joined(lines)


__all__ = ["TRUNCATED_TEXT", "decoded", "joined", "plain_text"]
