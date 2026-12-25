"""
Apply a project's manifests when the person asks for it themselves, with the page's Apply command.

It is the apply of App Builder's own tool (:class:`~smarter.apps.frontoffice.appbuilder.assistant.files.FileTools`), with
the same checks and records. Its messages are for the person, in their language, while the tool's are for the LLM.
"""

from django.utils.translation import gettext

from .assistant.base import ManifestResult
from .assistant.context import ProjectContext, ProjectFile
from .assistant.files import FileTools
from .models import AppProject
from .signals import app_apply_refused


def conflict_message(tools: FileTools, file: ProjectFile) -> str:
    """
    Return why a manifest can't be applied: it would replace a resource that this app didn't make.

    :param tools: The project's file tools.
    :param file: The manifest.
    :returns: What the person is told, or empty if it can be applied.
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
    Return the result of a manifest that wasn't applied.

    :param path: Its path.
    :param file: The manifest.
    :param message: Why it can't be applied, or empty if only the others can't.
    :returns: The result: ``failed``, or ``skipped`` without a message.
    """
    if message:
        return ManifestResult(path=path, kind=file.kind, name=file.name, status="failed", message=message)
    return ManifestResult(path=path, kind=file.kind, name=file.name, status="skipped")


def apply_project(project: AppProject, paths: list[str]) -> list[ManifestResult]:
    """
    Apply manifests of a project, as the person who asked for it, in their account.

    If one of them would replace a resource that this app didn't make, none is applied, because the others may need it.

    :param project: The project.
    :param paths: The manifests' paths. One that the project no longer has is left out.
    :returns: What became of each manifest.
    """
    # the context reads the same rows as a prompt does. An app whose conversation never started has no session yet.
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
