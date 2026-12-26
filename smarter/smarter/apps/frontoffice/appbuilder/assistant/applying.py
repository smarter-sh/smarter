"""
Apply a project's manifests to the platform, on behalf of the project's owner and in their account.

Manifests are applied by the loader behind the web console's Apply page
(:class:`~smarter.apps.backoffice.api.repositories.apply.RepositoryApplyLoader`), which reads the project's files
instead of a cloned repository. They are therefore applied in dependency order, and are subject to the same brokers and
permission checks as any other manifest. The failure of one manifest does not prevent the others from being applied, and
LLMClients are never deployed.
"""

import os
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass

from smarter.apps.backoffice.api.models import RepositoryApplyManifestStatus
from smarter.apps.backoffice.api.repositories.apply import RepositoryApplyLoader
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.annotation.validation import AnnotationsMap
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.llmclient.models import LLMClient


# pylint: disable=too-many-ancestors
class ProjectApplyLoader(RepositoryApplyLoader):
    """A repository loader that applies the files of an App Builder project instead of a cloned repository."""

    def __init__(self, user_profile: UserProfile):
        super().__init__(None, user_profile)

    def source_annotations(self, path: str) -> AnnotationsMap:
        """
        Return no annotations, because there is no source repository to record on the resource.

        :param path: The manifest's path in the project.
        :returns: An empty map.
        """
        return {}


@dataclass(frozen=True)
class AppliedManifest:
    """The outcome of applying a manifest."""

    path: str
    status: str
    """A value of :class:`~smarter.apps.backoffice.api.models.RepositoryApplyManifestStatus`."""
    message: str
    """The reason that the manifest was skipped or failed, or an empty string if it was applied."""


def write_files(folder: str, contents: dict[str, str]) -> None:
    """
    Write manifests to a folder, using the directory layout of the app's repository.

    :param folder: The destination folder.
    :param contents: The text of each manifest, keyed by its path. The paths have been validated by
        :func:`~smarter.apps.frontoffice.appbuilder.manifests.check_manifest`, so none of them can escape the folder.
    """
    for path, content in contents.items():
        filespec = os.path.join(folder, path)
        os.makedirs(os.path.dirname(filespec), exist_ok=True)
        with open(filespec, "w", encoding="utf-8") as f:
            f.write(content)


def apply_manifests(user_profile: UserProfile, contents: dict[str, str]) -> Iterator[AppliedManifest]:
    """
    Apply manifests in dependency order.

    :param user_profile: The project's owner, in the project's account.
    :param contents: The text of each manifest, keyed by its path in the project.
    :yields: The outcome of each manifest, as soon as it is known.
    """
    loader = ProjectApplyLoader(user_profile)
    loader.capture()
    with tempfile.TemporaryDirectory(prefix="app-builder-") as folder:
        write_files(folder, contents)
        for item in loader.find_manifests(folder):
            status, message, _ = loader.apply_one(item)
            yield AppliedManifest(path=item.path, status=str(status), message=message)


def workbench_url(user_profile: UserProfile, kind: str, name: str) -> str:
    """
    Return the URL of the workbench page of a newly applied LLMClient, where the user can test it.

    :param user_profile: The LLMClient's owner.
    :param kind: The resource's kind.
    :param name: The resource's name.
    :returns: The URL, or an empty string if the resource is not an LLMClient or does not exist.
    """
    if kind != SAMKinds.LLM_CLIENT.value:
        return ""
    llmclient = LLMClient.objects.filter(user_profile=user_profile, name=name).first()
    if llmclient is None:
        return ""
    return llmclient.workbench_url


APPLIED = RepositoryApplyManifestStatus.APPLIED.value
"""The status of a manifest that was applied successfully."""

__all__ = ["APPLIED", "AppliedManifest", "ProjectApplyLoader", "apply_manifests", "workbench_url"]
