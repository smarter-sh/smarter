"""
Determine the version of the platform for display.

semantic-release writes the version to ``smarter/__version__.py`` when it creates a release. The web console, the api
and the log show it, so that users and operators know which release they are using.
:attr:`smarter_settings.version <smarter.common.conf.settings.Settings>` provides it to the rest of the code.
"""

import re
from functools import cache

from smarter.common.const import VERSION


@cache
def get_semantic_version() -> str:
    """
    Return the version of the platform, without the suffix of a ``next`` prerelease.

    The suffix is only relevant to the release process. Alpha and beta suffixes are preserved, because these versions
    are deployed.

    .. code-block:: python

        # smarter/__version__.py        get_semantic_version()
        # "1.4.0"                       "1.4.0"
        # "1.4.0-next.2"                "1.4.0"
        # "1.4.0-alpha.1"               "1.4.0-alpha.1"

    :returns: The version, or ``unknown`` if ``smarter/__version__.py`` doesn't contain one.
    """
    if not isinstance(VERSION, dict):
        return "unknown"

    version = VERSION.get("__version__")
    if not version:
        return "unknown"
    version = re.sub(r"-next\.\d+", "", version)
    return re.sub(r"-next-major\.\d+", "", version)


__all__ = ["get_semantic_version"]
