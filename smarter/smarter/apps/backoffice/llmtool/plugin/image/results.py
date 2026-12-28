"""
Filters image results by their url and file type, and puts them in order.

The order is random, unless the visitor has a profile of the images that they liked: then those that they are likely to
like come first.
"""

import os
import secrets
from typing import Any, Optional
from urllib.parse import unquote, urlparse

from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.enum import (
    FILE_TYPE_CONTENT_TYPES,
    FILE_TYPE_EXTENSIONS,
)

from .brave import ImageResult


def is_https_url(url: Any) -> bool:
    """
    Return True if the url is an https url with a host.

    :param url: The url.
    :returns: True if it is.
    """
    if not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    return parsed.scheme == "https" and bool(parsed.hostname)


def file_type_of_url(url: str) -> Optional[str]:
    """
    Return the file type of an image url, from its file extension.

    :param url: The image url.
    :returns: The file type, e.g. ``jpg``, or None if the url has no known image file extension.
    """
    extension = os.path.splitext(unquote(urlparse(url).path))[1].lstrip(".").lower()
    return FILE_TYPE_EXTENSIONS.get(extension)


def file_type_of_content_type(content_type: Optional[str]) -> Optional[str]:
    """
    Return the file type of a response, from its Content-Type.

    :param content_type: The media type, e.g. ``image/png``.
    :returns: The file type, e.g. ``png``, or None if the Content-Type is not a known image type.
    """
    return FILE_TYPE_CONTENT_TYPES.get((content_type or "").split(";", 1)[0].strip().lower())


_random = secrets.SystemRandom()


def shuffled(images: list[ImageResult]) -> list[ImageResult]:
    """
    Return the images in random order.

    Brave's results for a query, and therefore the cached results, are always in the same
    order. Shuffling them before :py:meth:`ImageSearchPlugin.validated_urls` picks the first
    ``count`` valid images means that repeated searches, e.g. "show me cats", return a
    different selection of the cached images each time, rather than always the same ones.

    :param images: The filtered images.
    :returns: A new list of the same images, in random order.
    """
    retval = list(images)
    _random.shuffle(retval)
    return retval


def personalized(images: list[ImageResult]) -> list[ImageResult]:
    """
    Return the images in the order to show them: ranked for a visitor who has a profile, shuffled for anyone else.

    A profiled visitor sees first the images like those they liked, with some chosen at random, so that their profile
    keeps learning. See :mod:`smarter.apps.backoffice.visitor.personalization.images`. Anyone else sees a random
    selection, as :func:`shuffled` explains.

    :param images: The filtered images.
    :returns: A new list of the same images.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.visitor.personalization import (
        current_visitor_profile,
        rank_images,
    )

    profile = current_visitor_profile()
    if profile is None or profile.is_empty():
        return shuffled(images)
    ranked = rank_images(images, lambda image: image.url, profile)
    return ranked
