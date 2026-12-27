"""The version of the platform."""

import re
from functools import cache

from smarter.common.const import VERSION


@cache
def get_semantic_version() -> str:
    """
    Return the platform's version, without the suffix of a ``next`` prerelease.

    For example, ``0.1.17-next.1`` and ``0.1.17-next-major.1`` become ``0.1.17``. Alpha and beta versions, e.g.
    ``0.1.17-alpha.1``, are returned unchanged.

    :returns: The version, or ``unknown`` if it can't be determined.
    """
    if not isinstance(VERSION, dict):
        return "unknown"

    version = VERSION.get("__version__")
    if not version:
        return "unknown"
    version = re.sub(r"-next\.\d+", "", version)
    return re.sub(r"-next-major\.\d+", "", version)


__all__ = ["get_semantic_version"]
