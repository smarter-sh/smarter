"""
Prepare attached images for the LLM: photos, screenshots, and the pages of scanned PDFs.

Each image is rotated according to its EXIF orientation, downscaled to at most :data:`~.const.MAX_IMAGE_SIDE` pixels per
side, and re-encoded as a PNG or a JPEG. Re-encoding discards the image's metadata, such as the location at which a
phone took the photo.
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

# add support to Pillow for HEIC, the default photo format of the iPhone.
register_heif_opener()

IMAGE_FORMATS = ("PNG", "JPEG", "GIF", "WEBP", "BMP", "TIFF", "HEIF", "AVIF", "ICO")
"""The supported image formats, by their Pillow names.

Only the first frame of an animated image is used.
"""


@dataclass
class PreparedImage:
    """An image that has been re-encoded for the LLM, with its MIME type, file extension and dimensions in pixels."""

    content: bytes
    content_type: str
    extension: str
    width: int
    height: int


def open_image(content: bytes) -> Optional[Image.Image]:
    """
    Open a file as an image, without decoding its pixels.

    :param content: The file's contents.
    :returns: The image, or None if the file is not in one of the :data:`IMAGE_FORMATS`.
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
    Return whether an image may contain transparent pixels.

    :param image: The image.
    :returns: True if the image has an alpha channel, or a palette with a transparent color.
    """
    # the band A, in the modes RGBA, LA and PA, is the alpha channel: the opacity of each pixel.
    return "A" in image.getbands() or "transparency" in image.info


def on_white(image: Image.Image) -> Image.Image:
    """
    Convert an image to RGB, compositing any transparent areas onto a white background.

    :param image: The image, in any mode.
    :returns: The RGB image.
    """
    if not has_transparency(image):
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    background = Image.new("RGB", rgba.size, "white")
    # the alpha channel is the mask, so each pixel covers the background in proportion to its opacity.
    background.paste(rgba, mask=rgba.getchannel("A"))
    return background


def prepare_opened_image(image: Image.Image) -> PreparedImage:
    """
    Rotate, downscale and re-encode an image for the LLM.

    :param image: The image.
    :returns: The image as a PNG, or as a JPEG if the PNG would exceed :data:`~.const.MAX_PNG_BYTES`.
    :raises AttachmentError: If the pixels cannot be decoded, e.g. because the file is truncated.
    """
    try:
        # phones store a photo in the sensor's orientation, and record the rotation to apply in the EXIF metadata.
        upright = ImageOps.exif_transpose(image)
        flat = on_white(upright)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as e:
        raise AttachmentError("The image is damaged, or incomplete.") from e
    # thumbnail() downscales an image to fit the given box, preserving its aspect ratio. It never enlarges one.
    flat.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
    # copy the pixels to a new image, which carries none of the original's metadata.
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

    :param content: The file's contents.
    :returns: The prepared image, or None if the file is not an image.
    :raises AttachmentError: If the file is an image that is too large or cannot be decoded.
    """
    image = open_image(content)
    if image is None:
        return None
    with image:
        prepared = prepare_opened_image(image)
    return prepared


__all__ = ["IMAGE_FORMATS", "PreparedImage", "open_image", "prepare_image", "prepare_opened_image"]
