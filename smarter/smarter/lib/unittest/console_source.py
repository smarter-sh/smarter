"""
Read source files of the installed web console release, to verify that the console and the platform are consistent.

The web console has its own repository, smarter-sh/smarter-console. ``make console`` installs the release in
``smarter-console-version.txt``, and writes its version to ``console/version.txt``. The source files are read from
GitHub, at the tag of that release.

If the installed console is a local build, or GitHub is unavailable, the test is skipped.
"""

import unittest
import urllib.error
import urllib.request
from pathlib import Path

from django.conf import settings

CONSOLE_RAW_URL = "https://raw.githubusercontent.com/smarter-sh/smarter-console"
"""The base url of the console repository's files on GitHub."""

TIMEOUT_SECONDS = 30
"""The maximum duration of a request, in seconds."""


def installed_console_version() -> str:
    """
    Return the version of the installed web console.

    :returns: The version, e.g. ``1.0.3``.
    :raises unittest.SkipTest: If no console is installed, or if it is a local build.
    """
    version_file = Path(settings.PROJECT_ROOT) / "console" / "version.txt"
    if not version_file.is_file():
        raise unittest.SkipTest(f"{version_file} is missing: run make console.")
    version = version_file.read_text(encoding="utf-8").strip()
    if version == "local":
        raise unittest.SkipTest("The installed console is a local build, which has no release to compare with.")
    return version


def console_source_url(path: str, version: str) -> str:
    """
    Return the url of a source file of a console release.

    :param path: The path of the file in the console repository, e.g. ``packages/smarter-onboarding/src/lib/const.ts``.
    :param version: The version of the release, e.g. ``1.0.3``.
    :returns: The url.
    """
    return f"{CONSOLE_RAW_URL}/v{version}/{path}"


def console_source(path: str) -> str:
    """
    Return the content of a source file of the installed console release.

    :param path: The path of the file in the console repository, e.g. ``packages/smarter-onboarding/src/lib/const.ts``.
    :returns: The content.
    :raises unittest.SkipTest: If the installed console isn't a release, or GitHub is unavailable.
    :raises AssertionError: If the file doesn't exist in the release.
    """
    url = console_source_url(path, installed_console_version())
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:  # nosec B310: a fixed https url
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        # the release exists, so a missing file is a real disagreement: the file moved or was renamed.
        raise AssertionError(f"{url} answered {error.code}: the console's file moved, or the test is wrong.") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise unittest.SkipTest(f"Could not read {url}: {error}") from error


__all__ = ["CONSOLE_RAW_URL", "console_source", "console_source_url", "installed_console_version"]
