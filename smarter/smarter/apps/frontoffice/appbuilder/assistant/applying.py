"""
Applying the app: how the manifests that App Builder wrote become resources on the platform.

App Builder plans an app as a set of SAM manifests, which are YAML text files. Applying a manifest creates the SAM resource that the
manifest declares, such as an LLMClient or a Guardrail, or updates the resource if it already exists.

The user can apply an app in two ways:

- **In the chat.** App Builder uses its ``smarter_app_apply`` tool, and Smarter asks the user for approval before the tool runs.
- **With the Apply button**, at the top of App Builder's page. The button opens a dialog that lists the resources that Smarter will
  create or update. When the user agrees, Smarter applies the manifests, and the dialog displays the outcome of each one.

**How it works**

:func:`apply_manifests` applies the app, whether the user approves the tool or clicks the button. Its input is the project's
manifests, which Smarter keeps in its database, so the user needs neither a GitHub repository nor a connected folder.
:func:`apply_manifests` writes the manifests to a temporary folder, and :class:`ProjectApplyLoader` applies every manifest in the
temporary folder, by the following rules:

- **Dependency order.** Smarter applies a Guardrail before the LLMClient that uses the Guardrail, whatever the order in which the
  LLM lists the manifests.
- **The owner's permissions.** The project's owner owns every resource that App Builder creates, in the owner's account.
- **One outcome per manifest.** If a manifest fails, Smarter reports the reason, and continues with the remaining manifests.
- **Deployment is a separate step.** Smarter creates a new LLMClient undeployed. The user tests the LLMClient in the workbench, at
  :func:`workbench_url`, before they deploy it.

For example, the following Python code applies a Guardrail and the LLMClient that uses the Guardrail:

.. code-block:: python

   contents = {
       "src/frontoffice/llm-clients/clinic-front-desk.yaml": llmclient_yaml,
       "src/backoffice/guardrails/no-medical-advice.yaml": guardrail_yaml,
   }
   for applied in apply_manifests(project.user_profile, contents):
       print(applied.path, applied.status)

   # src/backoffice/guardrails/no-medical-advice.yaml applied
   # src/frontoffice/llm-clients/clinic-front-desk.yaml applied

:func:`apply_manifests` yields the outcome of each manifest before it applies the next one, so that App Builder's page in the web
console can display progress.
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
    """
    Finds the manifests in a folder, puts them in dependency order, and applies them.

    :class:`ProjectApplyLoader` inherits all of this from :class:`~smarter.apps.backoffice.api.repositories.apply.RepositoryApplyLoader`,
    which applies the manifests of a GitHub repository. ``RepositoryApplyLoader`` also annotates each resource with the URL of the
    repository. :class:`ProjectApplyLoader` omits the annotation, because an App Builder project's manifests are in Smarter's database.

    :param user_profile: The project's owner, in the project's account.
    """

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
    """
    The outcome of applying one manifest: applied, skipped or failed, and the reason.

    :func:`apply_manifests` yields one :class:`AppliedManifest` for each manifest, as soon as its outcome is known.
    :class:`~smarter.apps.frontoffice.appbuilder.assistant.files.FileTools` then records the outcome in the project, and
    converts it to a :class:`~smarter.apps.frontoffice.appbuilder.assistant.base.ManifestResult`, which adds the
    resource's kind and name.
    """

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
