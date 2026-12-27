"""
The Apply button: how a user applies an app from App Builder's page, without a conversation.

Applying a manifest creates or updates the resource that the manifest declares. App Builder applies manifests in the
chat, with its ``smarter_app_apply`` tool. The page of a project also has an Apply button, whose dialog lists the app's
manifests. ``applies.py`` applies the manifests that the user selects in the dialog, and the public API uses it for the
same purpose.

**How it works**

:func:`apply_project` does the work, in three steps:

1. **It loads the project**, as the same :class:`~smarter.apps.frontoffice.appbuilder.assistant.context.ProjectContext`
   that App Builder's tools use.
2. **It checks every manifest for a conflict**, with :func:`conflict_message`. A manifest is in conflict if a resource
   of the same kind and name already exists, and the app did not create that resource. If any manifest is in conflict,
   :func:`apply_project` applies none of the manifests, because the others may depend on it.
3. **It applies the manifests**, with :class:`~smarter.apps.frontoffice.appbuilder.assistant.files.FileTools`. The
   platform therefore performs the same checks, and records the same results, as it does for the ``smarter_app_apply``
   tool.

For example, a user selects the manifests of a Guardrail and an LLMClient, and already has another LLMClient of the same
name, which they created in the web console. The result of the LLMClient's manifest is ``failed``, with a message that
says how to resolve the conflict. The result of the Guardrail's manifest is ``skipped``.

The button and the tool differ in their messages. ``applies.py`` addresses the user, in the user's language. The tool
addresses the LLM.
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
