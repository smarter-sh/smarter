"""
Lists the files of a skill's directory in a GitHub repository, through GitHub's api.

The platform's GitHub token, if it has one, raises the api's rate limit. A redirect to another host is refused, because
it would receive the token.
"""

from urllib.parse import quote, urlparse

from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.document import (
    SKILL_FILENAME,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.source import (
    SkillSourceError,
    SkillSourceLocation,
)
from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.common.conf import smarter_settings
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .const import GITHUB_API_URL, MAX_GITHUB_TREE_BYTES
from .http import fetch

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


def github_api_headers() -> dict[str, str]:
    """
    Return the headers of a GitHub api request: its Accept header, and the token, if there is one.

    :returns: The headers. With ``smarter_settings.github_token``, they include its ``Authorization`` header.
    """
    headers = {"Accept": "application/vnd.github+json"}
    if smarter_settings.github_token:
        headers["Authorization"] = f"Bearer {smarter_settings.github_token.get_secret_value()}"
    return headers


def github_api_redirect_policy(url: str) -> None:
    """
    Refuse a redirect away from the GitHub api, which would send its token to another host.

    :param url: The redirect URL.
    :raises safe_http.SafeHttpError: If the URL's host is not the GitHub api's.
    """
    if urlparse(url).hostname != urlparse(GITHUB_API_URL).hostname:
        raise safe_http.SafeHttpError(f"the GitHub api redirected to another host: {urlparse(url).netloc}")


def list_github_skill_files(location: SkillSourceLocation) -> list[tuple[str, int]]:
    """
    List the files beneath a skill directory in a GitHub repository.

    :param location: The skill's location.
    :returns: The (path relative to the skill root, size in bytes) of each file, excluding SKILL.md.
    :raises SkillSourceError: If the repository, ref or directory cannot be found.
    """
    tree_url = (
        f"{GITHUB_API_URL}/repos/{quote(str(location.owner))}/{quote(str(location.repo))}"
        f"/git/trees/{quote(str(location.ref))}?recursive=1"
    )
    content = fetch(
        tree_url,
        max_bytes=MAX_GITHUB_TREE_BYTES,
        headers=github_api_headers(),
        redirect_policy=github_api_redirect_policy,
    )
    try:
        tree = json.loads(content)
    except ValueError as e:
        raise SkillSourceError(f"GitHub returned an invalid tree listing for {location.url}") from e
    if not isinstance(tree, dict) or not isinstance(tree.get("tree"), list):
        raise SkillSourceError(f"GitHub returned an invalid tree listing for {location.url}")
    if tree.get("truncated"):
        logger.warning(
            "GitHub tree listing of %s is truncated.",
            location.url,
        )

    prefix = f"{location.path}/" if location.path else ""
    files: list[tuple[str, int]] = []
    skill_found = False
    for entry in tree["tree"]:
        if not isinstance(entry, dict) or entry.get("type") != "blob":
            continue
        path = entry.get("path", "")
        if not path.startswith(prefix):
            continue
        relative_path = path[len(prefix) :]
        if relative_path == SKILL_FILENAME:
            skill_found = True
            continue
        files.append((relative_path, int(entry.get("size") or 0)))
    if not skill_found and not tree.get("truncated"):
        raise SkillSourceError(f"{SKILL_FILENAME} was not found at {location.url}")
    return sorted(files)
