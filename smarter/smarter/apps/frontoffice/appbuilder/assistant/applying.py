"""
Apply a project's manifests to the platform, as the person who builds the app, in their account.

They are applied by the loader of the web console's Apply page
(:class:`~smarter.apps.backoffice.api.repositories.apply.RepositoryApplyLoader`), with the project's files in place of a
clone. So they are applied in the order of their dependencies, through the same brokers and permission checks as any
other manifest, one's failure doesn't stop the others, and no LLMClient is deployed.
"""

import os
import tempfile
from dataclasses import dataclass

from smarter.apps.backoffice.api.models import RepositoryApplyManifestStatus
from smarter.apps.backoffice.api.repositories.apply import RepositoryApplyLoader
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.annotation.validation import AnnotationsMap
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.llmclient.models import LLMClient


# pylint: disable=too-many-ancestors
class ProjectApplyLoader(RepositoryApplyLoader):
    """The Apply page's loader, for a project that has no repository yet."""

    def __init__(self, user_profile: UserProfile):
        super().__init__(None, user_profile)

    def source_annotations(self, path: str) -> AnnotationsMap:
        """
        Return no annotations: there is no repository to name as the resource's source.

        :param path: The manifest's path in the project.
        :returns: An empty map.
        """
        return {}


@dataclass(frozen=True)
class AppliedManifest:
    """What became of applying one manifest of a project."""

    path: str
    status: str
    """One of :class:`~smarter.apps.backoffice.api.models.RepositoryApplyManifestStatus`'s values."""
    message: str
    """Why it was skipped or failed, or empty."""


def write_files(folder: str, contents: dict[str, str]) -> None:
    """
    Write manifests to a folder, as a clone of the app's repository would hold them.

    :param folder: The folder.
    :param contents: Each manifest's text, by its path, which
        :func:`~smarter.apps.frontoffice.appbuilder.manifests.check_manifest` has checked, so none leaves the folder.
    """
    for path, content in contents.items():
        filespec = os.path.join(folder, path)
        os.makedirs(os.path.dirname(filespec), exist_ok=True)
        with open(filespec, "w", encoding="utf-8") as f:
            f.write(content)


def apply_manifests(user_profile: UserProfile, contents: dict[str, str]) -> list[AppliedManifest]:
    """
    Apply manifests, each one after those that it depends on.

    :param user_profile: The person, in the account of their project.
    :param contents: Each manifest's text, by its path in the project.
    :returns: What became of each one, in the order in which they were applied.
    """
    loader = ProjectApplyLoader(user_profile)
    loader.capture()
    applied = []
    with tempfile.TemporaryDirectory(prefix="app-builder-") as folder:
        write_files(folder, contents)
        for item in loader.find_manifests(folder):
            status, message, _ = loader.apply_one(item)
            applied.append(AppliedManifest(path=item.path, status=str(status), message=message))
    return applied


def workbench_url(user_profile: UserProfile, kind: str, name: str) -> str:
    """
    Return where the person tries an LLMClient that they just applied.

    :param user_profile: The person.
    :param kind: The resource's kind.
    :param name: Its name.
    :returns: The url of its workbench in the web console, or empty for any other kind.
    """
    if kind != SAMKinds.LLM_CLIENT.value:
        return ""
    llmclient = LLMClient.objects.filter(user_profile=user_profile, name=name).first()
    if llmclient is None:
        return ""
    return llmclient.workbench_url


APPLIED = RepositoryApplyManifestStatus.APPLIED.value
"""The status of a manifest that was applied."""

__all__ = ["APPLIED", "AppliedManifest", "ProjectApplyLoader", "apply_manifests", "workbench_url"]
