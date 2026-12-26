"""
Extract the text of attached PDFs, or the page images of scanned ones.

:func:`pdf_text` extracts a PDF's text page by page. A scanned PDF contains an image of each page rather than text, so
:func:`pdf_page_images` extracts those images for the LLM to read instead.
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
"""The maximum average number of characters per page of a PDF that is treated as scanned.

The limit is greater than zero because scanning software may add text such as a page number or a stamp.
"""


def pdf_reader(content: bytes) -> PdfReader:
    """
    Open a PDF.

    :param content: The file's contents.
    :returns: The PDF's reader.
    :raises AttachmentError: If the PDF requires a password, has no pages, or cannot be read.
    """
    try:
        reader = PdfReader(io.BytesIO(content))
        # a PDF that only restricts printing or copying is encrypted with an empty user password. decrypt() returns 0,
        # which is falsy, if the password is wrong.
        locked = reader.is_encrypted and not reader.decrypt("")
        pages = 0
        if not locked:
            # len() parses the page tree, so a malformed PDF raises its error here.
            pages = len(reader.pages)
    except Exception as e:  # pylint: disable=broad-exception-caught
        # pypdf raises many different exceptions for a malformed file.
        raise AttachmentError("The PDF can't be read. It may be damaged.") from e
    if locked:
        raise AttachmentError("The PDF is protected with a password. Attach a copy without one.")
    if pages == 0:
        raise AttachmentError("The PDF has no pages.")
    return reader


def page_text(page: PageObject) -> str:
    """
    Return the text of a page.

    :param page: The page.
    :returns: The page's text, or an empty string if it has none or cannot be read.
    """
    try:
        text = page.extract_text() or ""
    except Exception as e:  # pylint: disable=broad-exception-caught
        # skip an unreadable page, rather than reject the whole document.
        logger.info("a page of an attached PDF can't be read: %s", type(e).__name__)
        return ""
    return text.strip()


def pdf_text(reader: PdfReader) -> str:
    """
    Return the text of a PDF, with a heading that numbers each page.

    At most :data:`~.const.MAX_PDF_PAGES` pages are read, and reading stops once the text exceeds
    :data:`~.const.MAX_DOCUMENT_CHARACTERS`.

    :param reader: The PDF's reader.
    :returns: The text, or an empty string if the PDF is scanned or contains no text.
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
    Return whether the first page of a PDF contains an image, as every page of a scanned PDF does.

    :param reader: The PDF's reader.
    :returns: True if it does, or False if it does not or the page cannot be read.
    """
    try:
        # keys() lists the names of the page's images without decoding them.
        names = reader.pages[0].images.keys()
    except Exception:  # pylint: disable=broad-exception-caught
        return False
    return len(names) > 0


def largest_image(page: PageObject) -> Optional[PreparedImage]:
    """
    Return the largest image on a page, which on a scanned page is the scan itself.

    Images of more than :data:`~.const.MAX_IMAGE_PIXELS` pixels are ignored.

    :param page: The page.
    :returns: The image, with the page's rotation applied, or None if the page has no readable image.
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
        # a PDF page's rotation is in degrees clockwise, whereas Pillow rotates counterclockwise.
        turned = largest.rotate(-page.rotation, expand=True)
        prepared = prepare_opened_image(turned)
    except Exception as e:  # pylint: disable=broad-exception-caught
        # the image may use a compression format that has no decoder on this server.
        logger.info("a scanned page of an attached PDF can't be read: %s", type(e).__name__)
        return None
    return prepared


def pdf_page_images(reader: PdfReader) -> list[PreparedImage]:
    """
    Return the pages of a scanned PDF as images.

    :param reader: The PDF's reader.
    :returns: The images of the first :data:`~.const.MAX_SCANNED_PAGES` pages, omitting any page that cannot be read.
    """
    images = []
    for page in reader.pages[:MAX_SCANNED_PAGES]:
        image = largest_image(page)
        if image is not None:
            images.append(image)
    return images


__all__ = ["pdf_page_images", "pdf_reader", "pdf_text"]
