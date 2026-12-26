"""
Decode text files, and assemble the extracted text of every type of document.

:func:`plain_text` reads files that are themselves text. :func:`joined` enforces the maximum length of a document's
text, and is also used by the modules that extract text from other formats, such as :mod:`~.pdf` and :mod:`~.office`.
"""

from collections.abc import Iterable
from typing import Optional

from .const import DOCUMENT_PART_CHARACTERS, MAX_DOCUMENT_CHARACTERS
from .sql import without_rows

TRUNCATED_TEXT = "[The rest of the file is left out: it is too long.]"
"""The final line of a document whose text was truncated to :data:`~.const.MAX_DOCUMENT_CHARACTERS`."""


def joined(lines: Iterable[str]) -> str:
    """
    Join lines into a single text, truncated to :data:`~.const.MAX_DOCUMENT_CHARACTERS`.

    :param lines: The lines. An iterator is consumed only until the maximum length is reached.
    :returns: The text, which ends with :data:`TRUNCATED_TEXT` if it was truncated.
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
        # add 1 for the line break that follows the line.
        length += len(line) + 1
    text = "\n".join(kept)
    # remove NUL characters, which the text of some PDFs contains and the database cannot store.
    return text.replace("\x00", "").strip()


def decoded(content: bytes) -> Optional[str]:
    """
    Decode the contents of a text file, such as notes, CSV, JSON, YAML, HTML or source code.

    The file is decoded as UTF-16 if it has that encoding's byte order mark, and otherwise as UTF-8 or, failing that,
    Windows-1252.

    :param content: The file's contents.
    :returns: The text, or None if the file is not text.
    """
    encodings = ["utf-8-sig", "cp1252"]
    # these are the byte order marks of UTF-16, the encoding that some Windows programs call "Unicode".
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    elif b"\x00" in content:
        # a NUL byte indicates a binary file: it does not occur in UTF-8 or Windows-1252 text.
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
    Return the text of a text file, truncated to :data:`~.const.MAX_DOCUMENT_CHARACTERS`.

    :param content: The file's contents.
    :param name: The file's name. If it ends in ``.sql`` and the text is longer than
        :data:`~.const.DOCUMENT_PART_CHARACTERS`, most of the rows are omitted: see
        :mod:`smarter.apps.backoffice.llmtool.attachments.sql`.
    :returns: The text, or None if the file is not text.
    """
    text = decoded(content)
    if text is None:
        return None
    lines: Iterable[str] = text.splitlines()
    if name.lower().endswith(".sql") and len(text) > DOCUMENT_PART_CHARACTERS:
        lines = without_rows(lines)
    return joined(lines)


__all__ = ["TRUNCATED_TEXT", "decoded", "joined", "plain_text"]
