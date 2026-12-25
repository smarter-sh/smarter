"""
Find out what an attached file is, from its contents, and prepare it for the LLM.

The worker calls :func:`prepare_file`. A file's name and declared type come from the person's device, and can be wrong,
so its first bytes decide. The name only says which kind of text a text file is.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Optional

from striprtf.striprtf import rtf_to_text

from .audio import audio_format
from .const import ACCEPTED_KINDS, MAX_RECORDING_BYTES
from .exceptions import AttachmentError
from .images import PreparedImage, prepare_image
from .mail import email_text, is_email
from .office import archive_text, old_office_text
from .pdf import pdf_page_images, pdf_reader, pdf_text
from .text import decoded, joined, plain_text

PDF_SIGNATURE = b"%PDF-"
"""How a PDF begins.

Some programs write a few bytes before it.
"""

PDF_SIGNATURE_WITHIN = 1024
"""How many of the first bytes may hold :data:`PDF_SIGNATURE`."""

ZIP_SIGNATURE = b"PK\x03\x04"
"""How a zip archive begins, which today's office documents are."""

OLD_OFFICE_SIGNATURE = b"\xd0\xcf\x11\xe0"
"""How an Office file begins that was saved in the format from before 2007, or with a password."""

RTF_SIGNATURE = b"{\\rtf"
"""How a rich text file begins."""

Transcriber = Callable[[bytes, str], str]
"""Turns a recording, of a format such as ``mp3``, into text, or raises an :class:`~.exceptions.AttachmentError`."""


@dataclass
class PreparedFile:
    """An attached file, as the LLM reads it: an image, a document's text, or the page images of a scanned PDF."""

    image: Optional[PreparedImage] = None
    text: str = ""
    pages: list[PreparedImage] = field(default_factory=list)


def prepare_pdf(content: bytes) -> PreparedFile:
    """
    Prepare a PDF: its text, or its pages as images if it was scanned.

    :param content: The file's bytes.
    :returns: The prepared file.
    :raises AttachmentError: If it can't be read.
    """
    reader = pdf_reader(content)
    text = pdf_text(reader)
    if text:
        return PreparedFile(text=text)
    pages = pdf_page_images(reader)
    if not pages:
        raise AttachmentError("The PDF has no text, and its pages can't be read as images.")
    return PreparedFile(pages=pages)


def rtf_text(content: bytes) -> str:
    """
    Return the text of a rich text file.

    :param content: The file's bytes.
    :returns: The text, without its formatting.
    :raises AttachmentError: If it can't be read.
    """
    source = decoded(content) or ""
    try:
        text = rtf_to_text(source, errors="ignore")
    except Exception as e:  # pylint: disable=broad-exception-caught
        raise AttachmentError("The file can't be read. It may be damaged.") from e
    return joined(text.splitlines())


def document_text(content: bytes, name: str) -> str:
    """
    Return the text of a file that is neither a PDF, an image nor a recording.

    :param content: The file's bytes.
    :param name: The file's name.
    :returns: The text.
    :raises AttachmentError: If the file can't be read, or has no text.
    """
    if content.startswith(ZIP_SIGNATURE):
        text = archive_text(content)
    elif content.startswith(OLD_OFFICE_SIGNATURE):
        text = old_office_text(content)
    elif content.startswith(RTF_SIGNATURE):
        text = rtf_text(content)
    elif is_email(content):
        text = email_text(content)
    else:
        plain = plain_text(content, name)
        if plain is None:
            raise AttachmentError(f"This kind of file can't be read. {ACCEPTED_KINDS}")
        text = plain
    if not text:
        raise AttachmentError("The file has no text.")
    return text


def prepare_file(content: bytes, name: str, transcriber: Transcriber) -> PreparedFile:
    """
    Prepare an attached file for the LLM.

    :param content: The file's bytes.
    :param name: The file's name.
    :param transcriber: Turns a recording into text.
    :returns: The prepared file.
    :raises AttachmentError: If the file can't be read, with the reason for the person.
    """
    if PDF_SIGNATURE in content[:PDF_SIGNATURE_WITHIN]:
        return prepare_pdf(content)
    recording = audio_format(content)
    if recording is not None:
        if len(content) > MAX_RECORDING_BYTES:
            raise AttachmentError("The recording is larger than 25 MB. Attach a shorter part of it.")
        said = joined(transcriber(content, recording).splitlines())
        if not said:
            raise AttachmentError("Nothing is said in the recording.")
        return PreparedFile(text=f"[What is said in the recording]\n{said}")
    image = prepare_image(content)
    if image is not None:
        return PreparedFile(image=image)
    return PreparedFile(text=document_text(content, name))


__all__ = ["PreparedFile", "Transcriber", "prepare_file"]
