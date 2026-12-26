"""
Detect the type of an attached file from its contents, and prepare it for the LLM.

The Celery worker calls :func:`prepare_file`. A file's name and declared MIME type come from the user's device and may
be wrong, so the type is determined from the contents, in most cases from the file signature: the leading bytes that
identify a format. The name is used only to recognize a SQL file, which is otherwise indistinguishable from other text.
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
"""The signature of a PDF file.

Some programs write a few bytes before it, so it is not necessarily at the start of the file.
"""

PDF_SIGNATURE_WITHIN = 1024
"""The number of leading bytes of a file that are searched for :data:`PDF_SIGNATURE`."""

ZIP_SIGNATURE = b"PK\x03\x04"
"""The signature of a zip archive, the container of current Office and OpenDocument formats."""

OLD_OFFICE_SIGNATURE = b"\xd0\xcf\x11\xe0"
"""The signature of a pre-2007 Office file, and of a password-protected file in a current Office format."""

RTF_SIGNATURE = b"{\\rtf"
"""The signature of a Rich Text Format (RTF) file."""

Transcriber = Callable[[bytes, str], str]
"""A function that transcribes a recording, given its contents and its format, e.g. ``mp3``.

It raises an :class:`~.exceptions.AttachmentError` if the recording cannot be transcribed.
"""


@dataclass
class PreparedFile:
    """
    An attached file in the form in which the LLM receives it.

    Exactly one of its attributes is set: ``image`` for an image, ``text`` for a document or a recording, or ``pages``
    for the page images of a scanned PDF.
    """

    image: Optional[PreparedImage] = None
    text: str = ""
    pages: list[PreparedImage] = field(default_factory=list)


def prepare_pdf(content: bytes) -> PreparedFile:
    """
    Prepare a PDF, as text, or as page images if it is scanned.

    :param content: The file's contents.
    :returns: The prepared file.
    :raises AttachmentError: If the PDF cannot be read, or yields neither text nor page images.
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
    Return the text of an RTF file.

    :param content: The file's contents.
    :returns: The text, without its formatting.
    :raises AttachmentError: If the file cannot be read.
    """
    source = decoded(content) or ""
    try:
        text = rtf_to_text(source, errors="ignore")
    except Exception as e:  # pylint: disable=broad-exception-caught
        raise AttachmentError("The file can't be read. It may be damaged.") from e
    return joined(text.splitlines())


def document_text(content: bytes, name: str) -> str:
    """
    Return the text of a file that is not a PDF, an image or a recording.

    :param content: The file's contents.
    :param name: The file's name, by which :func:`~.text.plain_text` recognizes a SQL file.
    :returns: The text.
    :raises AttachmentError: If the file's type is not supported, or the file cannot be read or contains no text.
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

    :param content: The file's contents.
    :param name: The file's name.
    :param transcriber: The function that transcribes the file if it is a recording.
    :returns: The prepared file.
    :raises AttachmentError: If the file cannot be prepared. The message explains the reason to the user.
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
