"""
Retrieves a skill from its url: its SKILL.md, and its bundled files.

:func:`retrieve_skill` returns a :class:`RetrievedSkill`. In a GitHub repository, the bundled files are those of the
skill's directory. Anywhere else, they are those that SKILL.md refers to.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from cache_results import cache_results

from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.document import (
    MAX_RESOURCE_LENGTH,
    MAX_RESOURCES,
    MAX_SKILL_DOCUMENT_LENGTH,
    SKILL_FILENAME,
    SkillDocument,
    SkillDocumentError,
    find_resource_references,
    normalize_resource_path,
    parse_skill_document,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.source import (
    SkillSourceError,
    SkillSourceLocation,
    parse_source_url,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .const import MAX_RESPONSE_BYTES, MAX_TOTAL_RESOURCE_BYTES
from .github import list_github_skill_files
from .http import fetch_text

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


@dataclass
class RetrievedSkill:
    """
    A skill retrieved from a remote source.

    :ivar location: The resolved source location.
    :ivar document: The parsed SKILL.md document.
    :ivar resources: The bundled files, keyed by path relative to the skill root. A ``None``
        value denotes a file whose contents are unavailable, such as a binary asset.
    :ivar retrieved_at: When the skill was retrieved.
    """

    location: SkillSourceLocation
    document: SkillDocument
    resources: dict[str, Optional[str]] = field(default_factory=dict)
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def _retrieve_resources(
    location: SkillSourceLocation, files: list[tuple[str, Optional[int]]]
) -> dict[str, Optional[str]]:
    """
    Download the bundled files of a skill, within the resource limits.

    :param location: The skill's location.
    :param files: The (path, size in bytes) of each file. A size of None denotes a file that
        SKILL.md merely appears to refer to, which is skipped if it cannot be downloaded.
        Listed files that cannot be downloaded are recorded without contents.
    :returns: The files' contents, by path. The contents are None if they are unavailable.
    """
    resources: dict[str, Optional[str]] = {}
    total_bytes = 0
    for path, size in files:
        if len(resources) >= MAX_RESOURCES:
            logger.warning(
                "%s bundles more than %s files. The remainder are ignored.",
                location.url,
                MAX_RESOURCES,
            )
            break
        try:
            path = normalize_resource_path(path)
        except SkillDocumentError:
            logger.warning(
                "ignoring invalid bundled file path %s in %s",
                path,
                location.url,
            )
            continue
        if size is not None and (size > MAX_RESPONSE_BYTES or total_bytes + size > MAX_TOTAL_RESOURCE_BYTES):
            logger.warning(
                "bundled file %s of %s is too large to retrieve.",
                path,
                location.url,
            )
            resources[path] = None
            continue
        try:
            content = fetch_text(location.resource_url(path))
        except SkillSourceError as e:
            logger.warning(
                "bundled file %s of %s could not be retrieved: %s",
                path,
                location.url,
                e,
            )
            if size is not None:
                resources[path] = None
            continue
        if content is not None and len(content) > MAX_RESOURCE_LENGTH:
            content = None
        total_bytes += len(content.encode("utf-8")) if content else 0
        resources[path] = content
    return resources


@cache_results(timeout=PluginCacheTtl.SKILL)
def retrieve_skill(url: str) -> RetrievedSkill:
    """
    Retrieve a skill and its bundled files from a remote source.

    Retrieved skills are cached for :attr:`PluginCacheTtl.SKILL` seconds, keyed on the URL, so that
    applying the same skill for many users downloads it once. Failures raise, and so are never
    cached. Applying a SkillPlugin manifest invalidates its skill first, with
    ``retrieve_skill.invalidate(url)``, so that an account admin always gets the current skill.

    :param url: A skill source URL. See :py:func:`parse_source_url`.
    :returns: The retrieved skill.
    :raises SkillSourceError: If the skill cannot be retrieved.
    :raises SkillDocumentError: If the retrieved SKILL.md is invalid.

    **Example:**

    .. code-block:: python

        skill = retrieve_skill("https://github.com/anthropics/skills/tree/main/skills/pdf")
        skill.document.name  # 'pdf'
        list(skill.resources)  # ['LICENSE.txt', 'forms.md', 'reference.md', 'scripts/...', ...]
    """
    location = parse_source_url(url)
    logger.info("retrieving skill from %s", location.skill_url)

    files: list[tuple[str, Optional[int]]] = []
    if location.is_github:
        files.extend(list_github_skill_files(location))

    document_text = fetch_text(location.skill_url, max_bytes=4 * MAX_SKILL_DOCUMENT_LENGTH)
    if document_text is None:
        raise SkillSourceError(f"{SKILL_FILENAME} at {location.skill_url} is not UTF-8 text.")
    document = parse_skill_document(document_text)

    expected_name = location.skill_directory_name
    if expected_name and expected_name != document.name:
        logger.warning(
            "skill name %s does not match its directory name %s at %s",
            document.name,
            expected_name,
            location.url,
        )

    if not location.is_github:
        files.extend((path, None) for path in find_resource_references(document.body))

    resources = _retrieve_resources(location, files)
    logger.info(
        "retrieved skill %s with %s bundled files from %s",
        document.name,
        len(resources),
        location.url,
    )
    return RetrievedSkill(location=location, document=document, resources=resources)
