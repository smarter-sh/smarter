"""
Read the PDFs that a person attaches.

A PDF is read page by page. A scanned PDF holds pictures of its pages rather than text, so its pages are prepared as
images.
"""

import io
from typing import Optional

from pypdf import PageObject, PdfReader

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .const import (
    MAX_DOCUMENT_CHARACTERS,
    MAX_IMAGE_PIXELS,
    MAX_PDF_PAGES,
    MAX_SCANNED_PAGES,
)
from .exceptions import AttachmentError
from .images import PreparedImage, prepare_opened_image
from .text import joined

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)

SCANNED_CHARACTERS_PER_PAGE = 20
"""The most characters per page of a PDF that counts as scanned: a scanner may still add a page number or a stamp."""


def pdf_reader(content: bytes) -> PdfReader:
    """
    Open a PDF.

    :param content: The file's bytes.
    :returns: Its reader.
    :raises AttachmentError: If it needs a password, or can't be read.
    """
    try:
        reader = PdfReader(io.BytesIO(content))
        # a PDF that only restricts printing or copying opens with an empty password: decrypt() then returns 1 or 2.
        locked = reader.is_encrypted and not reader.decrypt("")
        pages = 0
        if not locked:
            # reads the list of the pages, so that a broken PDF fails here.
            pages = len(reader.pages)
    except Exception as e:  # pylint: disable=broad-exception-caught
        # pypdf raises many kinds of errors for a broken file.
        raise AttachmentError("The PDF can't be read. It may be damaged.") from e
    if locked:
        raise AttachmentError("The PDF is protected with a password. Attach a copy without one.")
    if pages == 0:
        raise AttachmentError("The PDF has no pages.")
    return reader


def page_text(page: PageObject) -> str:
    """
    Return the text of a PDF's page.

    :param page: The page.
    :returns: Its text, or an empty string if it has none, or it can't be read.
    """
    try:
        text = page.extract_text() or ""
    except Exception as e:  # pylint: disable=broad-exception-caught
        # one broken page doesn't cost the person the rest of the document.
        logger.info("a page of an attached PDF can't be read: %s", type(e).__name__)
        return ""
    return text.strip()


def pdf_text(reader: PdfReader) -> str:
    """
    Return a PDF's text, each page under a line with its number.

    :param reader: The PDF.
    :returns: The text, or an empty string for a scanned PDF.
    """
    characters = 0
    texts: list[str] = []
    for page in reader.pages[:MAX_PDF_PAGES]:
        text = page_text(page)
        characters += len(text)
        texts.append(text)
        if characters > MAX_DOCUMENT_CHARACTERS:
            break
    if characters <= SCANNED_CHARACTERS_PER_PAGE * len(texts) and has_pictures(reader):
        return ""
    if characters == 0:
        return ""
    lines: list[str] = []
    for number, text in enumerate(texts, start=1):
        lines.append(f"[Page {number}]")
        lines.extend(text.splitlines())
    return joined(lines)


def has_pictures(reader: PdfReader) -> bool:
    """
    Return whether a PDF's first page shows a picture, as each page of a scan does.

    :param reader: The PDF.
    :returns: True if it does.
    """
    try:
        # the names of the page's pictures, without decoding them.
        names = reader.pages[0].images.keys()
    except Exception:  # pylint: disable=broad-exception-caught
        return False
    return len(names) > 0


def largest_image(page: PageObject) -> Optional[PreparedImage]:
    """
    Return the largest picture on a PDF's page, which on a scanned page is the page itself.

    :param page: The page.
    :returns: The picture, turned as the page is, or None if the page has none that can be read.
    """
    largest = None
    largest_pixels = 0
    try:
        for embedded in page.images:
            image = embedded.image
            if image is None:
                continue
            pixels = image.width * image.height
            if largest_pixels < pixels <= MAX_IMAGE_PIXELS:
                largest = image
                largest_pixels = pixels
        if largest is None:
            return None
        # a page's rotation is clockwise, in degrees, and Pillow's is counterclockwise.
        turned = largest.rotate(-page.rotation, expand=True)
        prepared = prepare_opened_image(turned)
    except Exception as e:  # pylint: disable=broad-exception-caught
        # a picture's compression may be one that this server can't decode.
        logger.info("a scanned page of an attached PDF can't be read: %s", type(e).__name__)
        return None
    return prepared


def pdf_page_images(reader: PdfReader) -> list[PreparedImage]:
    """
    Return the pages of a scanned PDF as images.

    :param reader: The PDF.
    :returns: The images of its first :data:`~.const.MAX_SCANNED_PAGES` pages.
    """
    images = []
    for page in reader.pages[:MAX_SCANNED_PAGES]:
        image = largest_image(page)
        if image is not None:
            images.append(image)
    return images


__all__ = ["pdf_page_images", "pdf_reader", "pdf_text"]
