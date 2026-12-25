"""
Prepare the images that a person attaches, for the LLM: a photo, a screenshot, or a page of a scanned PDF.

An image is turned the way that its camera says it was taken, shrunk to :data:`~.const.MAX_IMAGE_SIDE` pixels, and saved
again as a PNG or a JPEG, without its metadata, such as the place where a phone took the photo.
"""

import io
from dataclasses import dataclass
from typing import Optional

from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .const import (
    JPEG_QUALITY,
    MAX_IMAGE_PIXELS,
    MAX_IMAGE_SIDE,
    MAX_PNG_BYTES,
)
from .exceptions import AttachmentError

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)

# teaches Pillow to open HEIC, the format of an iPhone's photos.
register_heif_opener()

IMAGE_FORMATS = ("PNG", "JPEG", "GIF", "WEBP", "BMP", "TIFF", "HEIF", "AVIF", "ICO")
"""The formats that are read, by Pillow's names.

Of an animation, the first frame is.
"""


@dataclass
class PreparedImage:
    """An image as the LLM reads it."""

    content: bytes
    content_type: str
    extension: str
    width: int
    height: int


def open_image(content: bytes) -> Optional[Image.Image]:
    """
    Open a file as an image, without decoding its pixels.

    :param content: The file's bytes.
    :returns: The image, or None if the file isn't one of :data:`IMAGE_FORMATS`.
    :raises AttachmentError: If the image has more than :data:`~.const.MAX_IMAGE_PIXELS` pixels.
    """
    try:
        image = Image.open(io.BytesIO(content), formats=IMAGE_FORMATS)
    except UnidentifiedImageError:
        return None
    except Image.DecompressionBombError as e:
        raise AttachmentError("The image is too large. Attach a smaller one.") from e
    if image.width * image.height > MAX_IMAGE_PIXELS:
        raise AttachmentError("The image is too large. Attach a smaller one.")
    return image


def has_transparency(image: Image.Image) -> bool:
    """
    Return whether an image may have transparent pixels.

    :param image: The image.
    :returns: True for an image with an alpha channel, or a palette with a transparent color.
    """
    # a mode names an image's channels. The A of RGBA, LA and PA is alpha, the opacity of each pixel.
    return "A" in image.getbands() or "transparency" in image.info


def on_white(image: Image.Image) -> Image.Image:
    """
    Return an image as plain red, green and blue, with a transparent background made white.

    :param image: The image, of any mode.
    :returns: An RGB image.
    """
    if not has_transparency(image):
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    background = Image.new("RGB", rgba.size, "white")
    # the alpha channel says how much of each pixel covers the white.
    background.paste(rgba, mask=rgba.getchannel("A"))
    return background


def prepare_opened_image(image: Image.Image) -> PreparedImage:
    """
    Turn, shrink and save an image for the LLM.

    :param image: The image.
    :returns: It, as a PNG of at most :data:`~.const.MAX_PNG_BYTES`, or else a JPEG.
    :raises AttachmentError: If its pixels can't be decoded, e.g. the file is cut off.
    """
    try:
        # a phone saves a photo as its sensor saw it, and notes in the metadata how it was held.
        upright = ImageOps.exif_transpose(image)
        flat = on_white(upright)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as e:
        raise AttachmentError("The image is damaged, or incomplete.") from e
    # thumbnail() shrinks an image to fit in a box, keeps its proportions, and leaves a smaller one as it is.
    flat.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
    # a new image has none of the original's metadata.
    clean = Image.new("RGB", flat.size)
    clean.paste(flat)
    buffer = io.BytesIO()
    clean.save(buffer, format="PNG", optimize=True)
    content = buffer.getvalue()
    if len(content) <= MAX_PNG_BYTES:
        return PreparedImage(content, "image/png", "png", clean.width, clean.height)
    buffer = io.BytesIO()
    clean.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return PreparedImage(buffer.getvalue(), "image/jpeg", "jpg", clean.width, clean.height)


def prepare_image(content: bytes) -> Optional[PreparedImage]:
    """
    Prepare a file for the LLM, if it is an image.

    :param content: The file's bytes.
    :returns: The image, or None if the file isn't one.
    :raises AttachmentError: If it is an image that can't be read.
    """
    image = open_image(content)
    if image is None:
        return None
    with image:
        prepared = prepare_opened_image(image)
    return prepared


__all__ = ["IMAGE_FORMATS", "PreparedImage", "open_image", "prepare_image", "prepare_opened_image"]
