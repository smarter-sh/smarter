"""
Reads the responses and the errors of the Brave Image Search API.

:func:`parse_brave_images` turns a response into :class:`ImageResult` objects, and :func:`describe_brave_error` turns a
failed request into a message without the api key.
"""

from dataclasses import dataclass
from typing import Any, Optional

from smarter.apps.backoffice.llmtool.plugin.safe_http import SafeHttpError

BRAVE_PROVIDER = "brave"
"""The image search API, as the image search request lifecycle signals name it."""


BRAVE_MAX_COUNT = 200
"""The most images that one Brave Image Search API request returns."""


BRAVE_MIN_COUNT = 50
"""The fewest images to request from Brave, since many may be filtered out.

Brave bills per request, not per image.
"""


OVERFETCH_FACTOR = 5
"""Request at least this many times the number of images wanted from Brave, since many may be filtered out."""


@dataclass(frozen=True)
class ImageResult:
    """
    An image found by the Brave Image Search API.

    :ivar url: The url of the original image.
    :ivar page_url: The url of the web page on which the image appears, if known.
    :ivar width: The image width in pixels, if known.
    :ivar height: The image height in pixels, if known.
    """

    url: str
    page_url: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None


def as_dimension(value: Any) -> Optional[int]:
    """
    Return an image width or height reported by the API as a positive int, or None.

    :param value: The value in the response.
    :returns: The dimension, or None if it is not a positive number.
    """
    if isinstance(value, bool):
        return None
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def parse_brave_images(data: Any) -> list[ImageResult]:
    """
    Parse a Brave Image Search API response.

    :param data: The response, e.g.
        ``{"results": [{"url": "https://page", "properties": {"url": "https://image.png"}}]}``.
    :returns: The images, in Brave's order. Results without an original image url are skipped.
    """
    results = data.get("results") if isinstance(data, dict) else None
    retval: list[ImageResult] = []
    for item in results if isinstance(results, list) else []:
        if not isinstance(item, dict):
            continue
        properties = item.get("properties") if isinstance(item.get("properties"), dict) else {}
        if not isinstance(properties, dict):
            continue
        url = properties.get("url")
        if not isinstance(url, str) or not url.strip():
            continue
        page_url = item.get("url")
        retval.append(
            ImageResult(
                url=url.strip(),
                page_url=page_url if isinstance(page_url, str) and page_url.strip() else None,
                width=as_dimension(properties.get("width")),
                height=as_dimension(properties.get("height")),
            )
        )
    return retval


def describe_brave_error(error: SafeHttpError) -> str:
    """
    Describe a failed Brave Image Search API request, without disclosing the api key.

    :param error: The failed request's error.
    :returns: The message.
    """
    if error.status_code in (401, 403):
        return "the Brave Search API rejected the api key, or the api key's plan does not include image search."
    if error.status_code == 422:
        return "the Brave Search API rejected the search parameters."
    if error.status_code == 429:
        return "the Brave Search API rate limit, or the plan's monthly quota, was exceeded."
    if error.status_code:
        return f"the Brave Search API responded with HTTP {error.status_code}."
    return "the Brave Search API could not be reached."
