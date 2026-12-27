"""
Determine the source code repository that the platform was cloned from.

The web console links to the repository, e.g. to its workflows and their status badges. If somebody runs a fork, the
links refer to the fork.

The url is read from the git remotes of the working copy. The Docker image contains no ``.git`` directory, so a deployed
platform uses :data:`DEFAULT_REPOSITORY_URL`.
"""

import re
import subprocess  # nosec B404
from functools import cache
from typing import Optional
from urllib.parse import urlparse, urlunparse

from smarter.common.const import REPO_ROOT
from smarter.lib import logging

DEFAULT_REPOSITORY_URL = "https://github.com/smarter-sh/smarter"
"""The repository of The Smarter Project, which is used if the remotes can't be read."""

logger = logging.getSmarterLogger(__name__)

GIT_TIMEOUT = 2
"""The number of seconds to wait for git, which reads only a local file and normally responds immediately."""

# git@github.com:smarter-sh/smarter.git
SCP_LIKE_REMOTE = re.compile(r"^(?:[\w.-]+@)?(?P<host>[\w.-]+):(?P<path>(?!//)[^\s]+)$")
"""
Matches the short form of an ssh url, ``[user@]host:path``, e.g. ``git@github.com:smarter-sh/smarter.git``.

:mod:`urllib` can't parse this form, because it has no scheme.
"""


def normalize_remote_url(remote: str) -> Optional[str]:
    """
    Convert the url of a git remote to an https url that a browser can open.

    .. code-block:: python

        normalize_remote_url("git@github.com:org/repo.git")               # "https://github.com/org/repo"
        normalize_remote_url("ssh://git@github.com:22/org/repo.git")      # "https://github.com/org/repo"
        normalize_remote_url("https://user:token@example.com/org/repo/")  # "https://example.com/org/repo"

    Credentials are removed, because the web console sends the url to the browser, and a remote can contain an access
    token.

    :param remote: The url of the remote.
    :returns: The https url, or None if the remote isn't on a server, e.g. a path in the file system.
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
    Extract the url of the repository from the output of ``git remote -v``.

    A working copy can have several remotes. ``origin``, the one that it was cloned from, takes precedence.

    :param output: The output. Its lines have the format ``<name> <url> (fetch|push)``.
    :returns: The https url, or None if no remote is on a server.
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
    Return the url of the repository that the platform was cloned from.

    git is executed only once per process, and the result is cached.

    :returns: The https url, without credentials. It is :data:`DEFAULT_REPOSITORY_URL` if git isn't installed, the code
        isn't in a git repository, or no remote is on a server.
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
