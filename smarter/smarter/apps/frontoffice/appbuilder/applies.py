"""
Apply a project's manifests on behalf of the user, for the Apply command of the project page.

This performs the same checks, and records the same results, as App Builder's own apply tool
(:class:`~smarter.apps.frontoffice.appbuilder.assistant.files.FileTools`). The two differ in their messages: these are
addressed to the user and translated, whereas the tool's are addressed to the LLM.
"""

from django.utils.translation import gettext

from .assistant.base import ManifestResult
from .assistant.context import ProjectContext, ProjectFile
from .assistant.files import FileTools
from .models import AppProject
from .signals import app_apply_refused


def conflict_message(tools: FileTools, file: ProjectFile) -> str:
    """
    Return an error message if applying a manifest would replace a resource that this app did not create.

    :param tools: The project's file tools.
    :param file: The manifest.
    :returns: The message for the user, or an empty string if there is no conflict.
    """
    owner = tools.conflict_owner(file)
    if owner is None:
        return ""
    if owner == "other":
        return gettext("Somebody else has a resource of this kind and name. Ask App Builder to choose another name.")
    return gettext(
        "You already have a resource of this kind and name, which this app didn't make. Tell App Builder whether to "
        "replace it or to choose another name."
    )


def refused(path: str, file: ProjectFile, message: str) -> ManifestResult:
    """
    Return the result of a manifest that was not applied.

    :param path: The manifest's path.
    :param file: The manifest.
    :param message: The reason that the manifest cannot be applied, or an empty string if it was skipped only because of
        a conflict in another manifest.
    :returns: A result with the status ``failed``, or ``skipped`` if there is no message.
    """
    if message:
        return ManifestResult(path=path, kind=file.kind, name=file.name, status="failed", message=message)
    return ManifestResult(path=path, kind=file.kind, name=file.name, status="skipped")


def apply_project(project: AppProject, paths: list[str]) -> list[ManifestResult]:
    """
    Apply manifests of a project, as the project's owner and in their account.

    If any manifest would replace a resource that this app did not create, none of them is applied, because the others
    may depend on it.

    :param project: The project.
    :param paths: The paths of the manifests. Paths that are no longer in the project are ignored.
    :returns: The result of each manifest.
    """
    # the context reads the same rows as a prompt does. A project has no chat session until its conversation starts.
    prompt_id = project.prompt.pk if project.prompt is not None else 0
    context = ProjectContext.from_project(project, prompt_id)
    tools = FileTools(context)
    manifests = {}
    for path in dict.fromkeys(paths):
        if path in context.manifests:
            manifests[path] = context.manifests[path]
    if not manifests:
        return []
    messages = {path: conflict_message(tools, file) for path, file in manifests.items()}
    if any(messages.values()):
        app_apply_refused.send(sender=apply_project, project_id=project.pk)
        return [refused(path, file, messages[path]) for path, file in manifests.items()]
    results = tools.apply_and_record(list(manifests))
    return results


__all__ = ["apply_project"]
