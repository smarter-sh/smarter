"""
What an image's url says about the image, before any model looks at it.

Two things, both free. :func:`url_words` reads the words in the url's path and file name, e.g.
``/photos/2024/alpine-lake_sunset.jpg`` gives ``alpine``, ``lake`` and ``sunset``: sites name their files after what they
show, and the vision model is given these words as a hint. Numbers, hashes, file extensions and the words that every
image url has (``images``, ``uploads``, ``cdn``, ...) are dropped, and at most :data:`MAXIMUM_URL_WORDS` are kept.

:func:`site_of` reads the site that the image comes from, its host's last two labels, e.g. ``unsplash.com``, which
becomes the dossier's ``site`` label. It is kept even when the vision model fails, e.g. because the site refuses to serve
the image to it, so that a failed analysis still teaches the profile something. A host that isn't a domain name, e.g.
``localhost`` or an ip address, gives no site.

Nothing here makes a request: the words come from the url's text alone.
"""

import re
from typing import Optional
from urllib.parse import unquote, urlparse

MAXIMUM_URL_WORDS = 12
"""The most words from an image's url that the vision model is given."""

URL_WORD_PATTERN = re.compile(r"[a-z]{3,}")
"""A word of three or more letters, in a lower-cased url path.

Numbers, ids and hashes have none, or are split.
"""

URL_NOISE_WORDS = frozenset(
    {
        "jpg",
        "jpeg",
        "png",
        "gif",
        "webp",
        "svg",
        "avif",
        "img",
        "image",
        "images",
        "photo",
        "photos",
        "upload",
        "uploads",
        "media",
        "content",
        "files",
        "static",
        "assets",
        "thumb",
        "thumbnail",
        "large",
        "small",
        "medium",
        "original",
        "wp",
        "www",
        "cdn",
        "the",
        "and",
    }
)
"""Words of image urls that say nothing about the image."""

SITE_PATTERN = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
"""A host name: labels of letters, digits and hyphens, joined by dots."""


def url_words(url: str) -> list[str]:
    """
    Return the words in an image url's path and file name that may say what the image shows.

    For example, ``https://example.com/photos/2024/alpine-lake_sunset.jpg`` gives ``["alpine", "lake", "sunset"]``.

    :param url: The image's url.
    :returns: The words, lower-cased, each once, without numbers and words that every url has, e.g. ``images``.
    """
    path = unquote(urlparse(url).path).lower()
    words: list[str] = []
    for word in URL_WORD_PATTERN.findall(path):
        if word in URL_NOISE_WORDS:
            continue
        if word in words:
            continue
        words.append(word)
    return words[:MAXIMUM_URL_WORDS]


def site_of(url: str) -> Optional[str]:
    """
    Return the site that an image comes from: its host's last two labels, e.g. ``unsplash.com``.

    :param url: The image's url.
    :returns: The site, or None if the url's host isn't a host name.
    """
    host = (urlparse(url).hostname or "").lower()
    if not SITE_PATTERN.match(host):
        return None
    labels = host.split(".")
    site = ".".join(labels[-2:])
    return site


__all__ = [
    "MAXIMUM_URL_WORDS",
    "SITE_PATTERN",
    "URL_NOISE_WORDS",
    "URL_WORD_PATTERN",
    "site_of",
    "url_words",
]
