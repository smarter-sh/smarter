"""
Detection of the platform's source code repository.

The web console links to the repository that the code was cloned from, so that a fork links to its own workflows and
badges. The Docker image has no ``.git`` directory, and uses :data:`DEFAULT_REPOSITORY_URL`.
"""

import re
import subprocess  # nosec B404
from functools import cache
from typing import Optional
from urllib.parse import urlparse, urlunparse

from smarter.common.const import REPO_ROOT
from smarter.lib import logging

DEFAULT_REPOSITORY_URL = "https://github.com/smarter-sh/smarter"
"""The repository that is used if there is no ``.git`` directory, as in the Docker image."""

logger = logging.getSmarterLogger(__name__)

GIT_TIMEOUT = 2  # seconds. git answers instantly, or not at all.

# git@github.com:smarter-sh/smarter.git
SCP_LIKE_REMOTE = re.compile(r"^(?:[\w.-]+@)?(?P<host>[\w.-]+):(?P<path>(?!//)[^\s]+)$")


def normalize_remote_url(remote: str) -> Optional[str]:
    """
    Convert the url of a git remote to an https url.

    Both forms of ssh url are supported, ``git@github.com:org/repo.git`` and ``ssh://git@github.com/org/repo``.
    Credentials, the port of an ssh url, a trailing ``.git`` and a trailing slash are removed, so that a token in the
    url can't reach the browser.

    :param remote: The url of the remote.
    :returns: The https url, or None if the remote isn't on a server, e.g. a local path.
    """
    remote = remote.strip()
    match = SCP_LIKE_REMOTE.match(remote)
    if match and "://" not in remote:
        host, path = match.group("host"), match.group("path")
    else:
        parsed = urlparse(remote)
        if parsed.scheme not in ("http", "https", "ssh", "git") or not parsed.hostname:
            return None
        host, path = parsed.hostname, parsed.path
        # an https remote's port is the web server's; an ssh remote's isn't.
        if parsed.scheme in ("http", "https") and parsed.port:
            host = f"{host}:{parsed.port}"
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[: -len(".git")]
    if not path:
        return None
    return urlunparse(("https", host, f"/{path}", "", "", ""))


def parse_git_remotes(output: str) -> Optional[str]:
    """
    Return the https url of a repository from the output of ``git remote -v``.

    The ``origin`` remote takes precedence over the others.

    :param output: The output, whose lines have the format ``<name> <url> (fetch|push)``.
    :returns: The https url, or None if no remote has one.
    """
    fetch_remotes: list[tuple[str, str]] = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2] == "(fetch)":
            fetch_remotes.append((parts[0], parts[1]))
    fetch_remotes.sort(key=lambda remote: remote[0] != "origin")
    for _, url in fetch_remotes:
        normalized = normalize_remote_url(url)
        if normalized:
            return normalized
    return None


@cache
def get_repository_url() -> str:
    """
    Return the https url of the platform's source code repository.

    :returns: The url from ``git remote -v``, without credentials, or :data:`DEFAULT_REPOSITORY_URL` if it can't be
        determined.
    """
    try:
        result = subprocess.run(  # nosec B603 B607
            ["git", "remote", "-v"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as e:
        logger.debug("git remote -v failed, using the default: %s", e)
        return DEFAULT_REPOSITORY_URL
    return parse_git_remotes(result.stdout) or DEFAULT_REPOSITORY_URL


__all__ = ["get_repository_url", "normalize_remote_url", "parse_git_remotes"]
