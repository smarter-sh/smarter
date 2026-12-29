"""
Extract the text of a document, so that it can be split, embedded, and loaded into a vectorstore.

PDFs are read with `pypdf <https://pypdf.readthedocs.io/>`__, one page at a time, and their pages
are joined with :data:`~smarter.apps.backoffice.vectorstore.models.PAGE_BREAK`, so that each chunk records
its page. Text, Markdown, CSV, JSON and YAML are decoded as they are, and HTML has its markup
removed. Other formats, e.g. Word documents, are refused: convert them to PDF first.
"""

import io
import mimetypes
import os
import re
from html.parser import HTMLParser
from typing import Optional

from smarter.common.exceptions import SmarterValueError

from .models.document import PAGE_BREAK

MAX_DOCUMENT_BYTES = 50 * 1024 * 1024
"""The largest document that may be added, 50 MiB."""

PDF = "application/pdf"
"""The media type of a PDF."""

HTML = "text/html"
"""The media type of an HTML page."""

TEXT_TYPES = {
    "text/plain",
    "text/markdown",
    "text/x-markdown",
    "text/csv",
    "application/json",
    "application/x-yaml",
    "text/yaml",
    "application/yaml",
}
"""The media types whose text is decoded as it is."""

EXTENSIONS = {
    ".pdf": PDF,
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".html": HTML,
    ".htm": HTML,
}
"""The media type of each supported file extension."""

SUPPORTED_TYPES = {PDF, HTML, *TEXT_TYPES}
"""The media types whose text can be extracted."""


class VectorstoreExtractionError(SmarterValueError):
    """A document's text can't be extracted: it is too large, of an unsupported type, unreadable, or has no text."""


class _TextExtractor(HTMLParser):
    """A parser that collects the visible text of an HTML document, leaving out scripts, styles and templates."""

    SKIP = {"script", "style", "noscript", "template"}
    """The elements whose contents are not visible text."""

    def __init__(self):
        """Initialize the parser, which converts character references, e.g. ``&amp;``, to characters."""
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        """
        Begin skipping an element of :attr:`SKIP`, or start a new line at a block element or a line break.

        :param tag: The element's name.
        :param attrs: The element's attributes. Not used.
        """
        if tag in self.SKIP:
            self._skipping += 1
        elif tag in ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        """
        Stop skipping at the end of an element of :attr:`SKIP`.

        :param tag: The element's name.
        """
        if tag in self.SKIP and self._skipping:
            self._skipping -= 1

    def handle_data(self, data):
        """
        Keep a piece of text, unless it is inside an element that is skipped.

        :param data: The text.
        """
        if not self._skipping:
            self.parts.append(data)

    @property
    def text(self) -> str:
        """The text, with each run of spaces and tabs collapsed to one space, and at most one blank line in a row."""
        # the parser has already converted the character references, e.g. &amp;, once (convert_charrefs).
        text = "".join(self.parts)
        single_spaced = re.sub(r"[ \t]+", " ", text)
        paragraphs = re.sub(r"\n\s*\n+", "\n\n", single_spaced)
        return paragraphs.strip()


def content_type_for(name: str, content_type: Optional[str] = None) -> str:
    """
    Return the media type of a document, from its declared type or its name's extension.

    :param name: The document's name, a file name or url.
    :param content_type: The declared media type, e.g. a ``Content-Type`` header, or None.
    :returns: The declared type, if supported, else the type of the name's extension, else the guessed type, else the
        declared type, else ``application/octet-stream``.
    """
    media_type = (content_type or "").split(";", 1)[0]
    declared = media_type.strip().lower()
    if declared in SUPPORTED_TYPES:
        return declared
    path = name.lower().split("?", 1)[0]
    extension = os.path.splitext(path)[1]
    if extension in EXTENSIONS:
        return EXTENSIONS[extension]
    guessed, _ = mimetypes.guess_type(name)
    return guessed or declared or "application/octet-stream"


def extract_text(name: str, data: bytes, content_type: Optional[str] = None) -> tuple[str, str]:
    """
    Extract the text of a document.

    :param name: The document's name, e.g. its file name, whose extension determines its type if ``content_type`` does
        not.
    :param data: The document's bytes.
    :param content_type: The document's declared media type, or None.
    :returns: The text, with a PDF's pages separated by :data:`~smarter.apps.backoffice.vectorstore.models.PAGE_BREAK`,
        and the media type.
    :raises VectorstoreExtractionError: If the document is larger than :data:`MAX_DOCUMENT_BYTES`, of an unsupported
        type, an encrypted or unreadable PDF, or has no text.
    """
    if len(data) > MAX_DOCUMENT_BYTES:
        raise VectorstoreExtractionError(f"{name} is larger than {MAX_DOCUMENT_BYTES // (1024 * 1024)} MiB.")
    media_type = content_type_for(name, content_type)
    if media_type == PDF:
        text = _pdf_text(name, data)
    elif media_type == HTML:
        parser = _TextExtractor()
        parser.feed(_decode(data))
        text = parser.text
    elif media_type in TEXT_TYPES:
        text = _decode(data)
    else:
        raise VectorstoreExtractionError(
            f"{name}: {media_type} documents are not supported. Use PDF, text, Markdown, CSV, JSON, YAML or HTML."
        )
    if not text.replace(PAGE_BREAK, "").strip():
        raise VectorstoreExtractionError(f"{name} has no text. A scanned PDF needs OCR first.")
    return text, media_type


def _decode(data: bytes) -> str:
    """
    Decode a document's bytes as UTF-8, with or without a byte order mark, or else as Latin-1.

    Latin-1 maps every byte to a character, so decoding never fails.

    :param data: The bytes.
    :returns: The text.
    """
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _pdf_text(name: str, data: bytes) -> str:
    # pylint: disable=import-outside-toplevel
    """
    Return the text of a PDF, with its pages separated by :data:`PAGE_BREAK`.

    :param name: The document's name, for the error messages.
    :param data: The PDF's bytes.
    :returns: The text. A page without any, e.g. a scanned one, is empty.
    :raises VectorstoreExtractionError: If the PDF is encrypted, or can't be read.
    """
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise VectorstoreExtractionError(f"{name} is encrypted.")
        return PAGE_BREAK.join((page.extract_text() or "").strip() for page in reader.pages)
    except PdfReadError as e:
        raise VectorstoreExtractionError(f"{name} is not a readable PDF: {e}") from e


__all__ = ["MAX_DOCUMENT_BYTES", "VectorstoreExtractionError", "content_type_for", "extract_text"]
