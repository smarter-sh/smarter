"""
The HTTP requests with which a skill is retrieved.

Only public https urls are allowed, on every redirect too, and each response has a limit of size. See
:mod:`smarter.apps.backoffice.llmtool.plugin.safe_http`.
"""

from typing import Callable, Optional

from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.source import (
    SkillSourceError,
)
from smarter.apps.backoffice.llmtool.plugin import safe_http

from .const import MAX_REDIRECTS, MAX_RESPONSE_BYTES, REQUEST_TIMEOUT, USER_AGENT


def validate_public_https_url(url: str) -> None:
    """
    Validate that a URL is https, and that every address its host resolves to is public.

    :param url: The url.
    :raises SkillSourceError: If the URL is not https, has no host, cannot be resolved, or
        resolves to a loopback, private, link-local, reserved or otherwise non-public address.

    See :func:`smarter.apps.backoffice.llmtool.plugin.safe_http.validate_public_url`.
    """
    try:
        safe_http.validate_public_url(url)
    except safe_http.SafeHttpError as e:
        raise SkillSourceError(f"skill source is not permitted: {e}") from e


def fetch(
    url: str,
    max_bytes: int = MAX_RESPONSE_BYTES,
    headers: Optional[dict[str, str]] = None,
    redirect_policy: Optional[Callable[[str], None]] = None,
) -> bytes:
    """
    Download a remote file, safely.

    :param url: The https URL to download.
    :param max_bytes: The maximum size of the response body.
    :param headers: Additional request headers. They are sent with each redirect too.
    :param redirect_policy: Called with each redirect URL. It raises
        :py:class:`~smarter.apps.backoffice.llmtool.plugin.safe_http.SafeHttpError` to refuse the redirect.
    :returns: The response body.
    :raises SkillSourceError: If the URL is not a public https URL, the request fails or
        times out, the response is not 200 OK, or the response is too large.

    .. seealso:: :py:func:`smarter.apps.backoffice.llmtool.plugin.safe_http.fetch`
    """
    try:
        return safe_http.fetch(
            url,
            headers={"User-Agent": USER_AGENT, **(headers or {})},
            timeout=REQUEST_TIMEOUT,
            max_bytes=max_bytes,
            max_redirects=MAX_REDIRECTS,
            redirect_policy=redirect_policy,
        ).content
    except safe_http.SafeHttpError as e:
        raise SkillSourceError(f"skill source could not be retrieved: {e}") from e


def fetch_text(url: str, max_bytes: int = MAX_RESPONSE_BYTES) -> Optional[str]:
    """
    Download a remote text file.

    :param url: The file's url.
    :param max_bytes: The largest file that is read.
    :returns: The file contents, or None if the file is not UTF-8 text, such as an image.
    :raises SkillSourceError: If the file cannot be downloaded.
    """
    content = fetch(url, max_bytes=max_bytes)
    if b"\x00" in content:
        return None
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return None
