"""
Building the app: how App Builder writes the app's files, and applies them to the platform.

An app consists of SAM resources, such as LLMClients and Guardrails, and each resource has a manifest, a YAML file that declares the
resource. To build an app, App Builder writes a manifest for each resource in the app's design, and then applies the manifests to
the platform, which creates the resources. App Builder does this work with the tools in :class:`FileTools`, which enforce four rules:

- **The user's permission rules apply to every file.** ``ProjectContext.decide()``, in ``context.py``, determines whether App Builder
  may read or change a file.
- **App Builder saves only valid manifests.** :func:`~smarter.apps.frontoffice.appbuilder.manifests.check_manifest` validates each
  manifest that App Builder writes. If a manifest is invalid, Smarter returns the validation errors to the LLM instead of saving the
  manifest.
- **The user decides whether to replace a resource.** If the user already has a resource with the same kind and name, from outside the
  app, App Builder asks the user before it replaces the resource. If the resource belongs to another user, App Builder has to
  choose a different name.
- **The user enters every password and API key** in a form in the web console. App Builder's LLM sees only the name of the Secret.

**How it works**

For example, App Builder builds an LLMClient that answers a clinic's calls. The LLM uses the following tools:

1. ``smarter_app_open_skill`` returns one of the project's skills, which contains instructions for the LLM, from
   :meth:`FileTools.open_skill`.
2. ``smarter_app_write_manifest`` validates the manifest that the LLM wrote, and saves the manifest as
   ``src/frontoffice/llm-clients/clinic-front-desk.yaml``, with :meth:`FileTools.write`.
3. ``smarter_app_edit_manifest`` replaces part of the manifest, with :meth:`FileTools.edit`. For example, the user asks App Builder to
   change the LLMClient's greeting.
4. ``smarter_app_apply`` asks the user for approval, and then applies the manifest to the platform, with :meth:`FileTools.apply`. The
   result includes the URL of the workbench page, where the user can test the LLMClient.

**Where Smarter saves the app's files**

Smarter saves the app's files in its database. A user can also connect a folder on their own computer to the project, with the Smarter
CLI. While a folder is connected, App Builder writes each file to the folder first, and then to the database.
:mod:`~smarter.apps.frontoffice.appbuilder.assistant.folder` explains connected folders.
"""

from typing import Literal, Optional

from smarter.apps.core.platform.sam.kinds import current_kind
from smarter.apps.frontoffice.appbuilder.folder.contract import OperationResult
from smarter.apps.frontoffice.appbuilder.manifests import (
    ManifestIdentity,
    ManifestRefusedError,
    check_manifest,
    existing_owner,
)
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.apps.frontoffice.appbuilder.signals import (
    app_apply_failed,
    app_apply_initiated,
    app_apply_refused,
    app_apply_succeeded,
    app_manifest_applied,
    app_manifest_apply_failed,
    app_manifest_refused,
    app_manifest_validated,
)
from smarter.apps.frontoffice.appbuilder.tasks.queue import (
    queue_delete_app_file,
    queue_save_app_apply,
    queue_save_app_file,
    queue_save_app_secret,
)

from .applying import APPLIED, AppliedManifest, apply_manifests, workbench_url
from .base import AppToolResult, ManifestResult, edited_text, invalid
from .context import ProjectContext, ProjectFile
from .folder import NOT_CONNECTED, ConnectedFolder
from .tools import (
    ApplyArguments,
    DeleteManifestArguments,
    EditManifestArguments,
    KeepVersionArguments,
    OpenSkillArguments,
    ReadFileArguments,
    RequestSecretArguments,
    RunCommandArguments,
    WriteManifestArguments,
)

ConflictOwner = Literal["person", "other"]
"""The owner of the resource that a manifest would replace: the user (``person``) or somebody else (``other``)."""


COMMAND_DENIED = (
    "command: the rules on the person's computer deny this command, so it didn't run. If it is needed, tell the person what "
    "it does and why, and give it to them to run themselves."
)
"""The error message that the LLM receives when a command is denied."""


class FileTools:
    """
    The tools with which App Builder reads, writes and applies the app's files.

    - **Reading files**: :meth:`open_skill` returns a skill, and :meth:`read` returns any other file.
    - **Writing manifests**: :meth:`write` saves a complete manifest, :meth:`edit` replaces part of a manifest, and :meth:`delete`
      deletes a manifest.
    - **Creating the app's resources**: :meth:`request_secret` asks the user for a password or an API key, and :meth:`apply` applies
      manifests to the platform.
    - **Working in a connected folder**: :meth:`run_command` runs a command in the folder. :meth:`keep_version` resolves a conflict
      between the folder's version of a file and the platform's version.

    :meth:`put` saves a file to the connected folder and to the database. App Builder's tools use :meth:`put` to save manifests, the
    design document and SQL scripts.

    :param context: The state of the project.
    """

    def __init__(self, context: ProjectContext):
        self.context = context

    def open_skill(self, request: OpenSkillArguments) -> AppToolResult:
        """
        Return the content of one of the project's skills.

        :param request: The tool's arguments.
        :returns: The tool result, with the content of the skill's ``SKILL.md``.
        """
        skills = self.context.guidance.skills
        skill = skills.get(request.name)
        if skill is None:
            return invalid(f"name: the project's skills are: {', '.join(skills) or 'none yet'}.")
        return AppToolResult(status="found", content=skill.content)

    def read(self, request: ReadFileArguments) -> AppToolResult:
        """
        Return the content of a project file.

        :param request: The tool's arguments.
        :returns: The tool result, with the file's text, or with both versions of a file that has a synchronization
            conflict.
        """
        file = self.context.files.get(request.path)
        if file is None or file.is_deleted:
            return invalid(f"path: the project has no file {request.path}.")
        if self.context.decide("Read", request.path) != "allow":
            return invalid(f"path: the project's permissions don't let you read {request.path}.")
        folder = self.context.folder
        if folder is not None and request.path in folder.connection.conflicts:
            return self.both_versions(folder, request.path, file)
        return AppToolResult(status="found", content=file.content)

    def both_versions(self, folder: ConnectedFolder, path: str, file: ProjectFile) -> AppToolResult:
        """
        Return both versions of a file that has a synchronization conflict.

        :param folder: The connected folder.
        :param path: The file's path.
        :param file: The platform's version of the file.
        :returns: The tool result, with the text of the folder's version followed by that of the platform's.
        """
        theirs = folder.read(path)
        if theirs.status != "done":
            return invalid(theirs.message)
        in_folder = theirs.content if theirs.content is not None else "(The file was deleted there.)"
        content = f"<folder>\n{in_folder}\n</folder>\n<platform>\n{file.content}\n</platform>"
        return AppToolResult(status="found", message="The file changed on both sides.", content=content)

    def put(self, path: str, content: str, kind: str = "", name: str = "") -> AppToolResult:
        """
        Write a file to the connected folder, if there is one, and then to the project.

        :param path: The file's path.
        :param content: The complete new text.
        :param kind: The manifest's kind, or an empty string if the file is not a manifest.
        :param name: The manifest's name, or an empty string if the file is not a manifest.
        :returns: The tool result.
        """
        context = self.context
        if context.folder is not None:
            earlier = context.files.get(path)
            expected = earlier.content if earlier is not None and not earlier.is_deleted else None
            result = context.folder.write(path, content, expected)
            if result.status != "done":
                return self.not_written(path, result)
        is_in_folder = context.folder is not None
        file = context.write(path, content, kind, name)
        queue_save_app_file(context.project_id, path, content, file.written_at, kind, name, is_in_folder)
        return AppToolResult(status="saved")

    def not_written(self, path: str, result: OperationResult) -> AppToolResult:
        """
        Report that a file could not be written to, or deleted from, the connected folder.

        :param path: The file's path.
        :param result: The outcome that the CLI reported.
        :returns: The tool result. If the user has modified the file since it was last read, the result includes its
            current text.
        """
        if result.status != "changed":
            return invalid(f"path: {path} wasn't changed: {result.message or result.status}")
        file = self.context.files.get(path)
        if file is not None and result.content is not None:
            file.content = result.content
        return AppToolResult(
            status="invalid",
            message=f"path: the person changed {path} in their folder since you read it. This is what it has now. Make "
            "your change to this version.",
            content=result.content,
        )

    def write(self, request: WriteManifestArguments) -> AppToolResult:
        """
        Write a complete manifest.

        :param request: The tool's arguments.
        :returns: The tool result.
        """
        return self.save(request.path, request.content)

    def edit(self, request: EditManifestArguments) -> AppToolResult:
        """
        Replace a passage of a manifest.

        :param request: The tool's arguments.
        :returns: The tool result.
        """
        file = self.context.manifests.get(request.path)
        if file is None:
            return invalid(f"path: the project has no manifest {request.path}.")
        edited, message = edited_text(request.path, file.content, request.oldText, request.newText)
        if edited is None:
            return invalid(message)
        return self.save(request.path, edited)

    def other_path(self, path: str, identity: ManifestIdentity) -> Optional[str]:
        """
        Find another manifest of the project that declares the same resource.

        :param path: The path of the manifest that is being written.
        :param identity: The manifest's kind and name.
        :returns: The path of the other manifest, or None if there is none.
        """
        for other, file in self.context.manifests.items():
            if other == path or file.name != identity.name:
                continue
            # a manifest may use a deprecated name of its kind, e.g. Plugin for a StaticPlugin.
            if current_kind(file.kind) == current_kind(identity.kind):
                return other
        return None

    def save(self, path: str, content: str) -> AppToolResult:
        """
        Validate a manifest, and save it if it is valid.

        :param path: The manifest's path.
        :param content: The manifest's complete text.
        :returns: The tool result, with the validation errors if the manifest was rejected.
        """
        context = self.context
        refusal = context.refusal("Edit", path)
        if refusal:
            return invalid(refusal)
        try:
            identity = check_manifest(path, content)
        except ManifestRefusedError as e:
            app_manifest_refused.send(sender=self.__class__, project_id=context.project_id)
            return invalid(str(e))
        app_manifest_validated.send(sender=self.__class__, project_id=context.project_id, kind=identity.kind)
        other = self.other_path(path, identity)
        if other is not None:
            return invalid(f"path: {other} declares {identity.kind} {identity.name} already. Change that one.")
        result = self.put(path, content, identity.kind, identity.name)
        if result.status == "saved":
            result.message = f"Smarter checked it: it is a valid {identity.kind}."
        return result

    def delete(self, request: DeleteManifestArguments) -> AppToolResult:
        """
        Delete a manifest from the project.

        The resource that the manifest declares is not deleted from the platform.

        :param request: The tool's arguments.
        :returns: The tool result.
        """
        context = self.context
        refusal = context.refusal("Edit", request.path)
        if refusal:
            return invalid(refusal)
        file = context.manifests.get(request.path)
        if file is None:
            return invalid(f"path: the project has no manifest {request.path}.")
        if context.folder is not None:
            result = context.folder.delete(request.path, file.content)
            if result.status != "done":
                return self.not_written(request.path, result)
        file.is_deleted = True
        file.content = ""
        file.written_at = context.next_write()
        queue_delete_app_file(context.project_id, request.path, file.written_at, context.folder is not None)
        if not file.applied_digest:
            return AppToolResult(status="saved")
        message = f"{file.kind} {file.name} is still on the platform. The person can delete it in the web console."
        return AppToolResult(status="saved", message=message)

    def keep_version(self, request: KeepVersionArguments) -> AppToolResult:
        """
        Resolve a synchronization conflict by keeping one version of the file.

        :param request: The tool's arguments.
        :returns: The tool result.
        """
        context = self.context
        folder = context.folder
        path = request.path
        if folder is None or path not in folder.connection.conflicts:
            return invalid(f"path: {path} doesn't differ between the folder and the platform.")
        refusal = context.refusal("Edit", path)
        if refusal:
            return invalid(refusal)
        theirs = folder.read(path)
        if theirs.status != "done":
            return invalid(theirs.message)
        ours = context.files.get(path)
        kept = theirs.content
        if request.keep == "platform":
            kept = ours.content if ours is not None and not ours.is_deleted else None
            result = self.replace_in_folder(folder, path, theirs.content, kept)
            if result is not None and result.status != "done":
                return self.not_written(path, result)
        folder.connection.conflicts.remove(path)
        if kept is None:
            queue_delete_app_file(context.project_id, path, context.next_write(), True)
            context.files.pop(path, None)
            return AppToolResult(status="saved")
        kind = ours.kind if ours is not None else ""
        name = ours.name if ours is not None else ""
        file = context.write(path, kept, kind, name)
        queue_save_app_file(context.project_id, path, kept, file.written_at, kind, name, True)
        return AppToolResult(status="saved")

    @staticmethod
    def replace_in_folder(
        folder: ConnectedFolder, path: str, theirs: Optional[str], kept: Optional[str]
    ) -> Optional[OperationResult]:
        """
        Replace the folder's version of a file with the platform's.

        :param folder: The connected folder.
        :param path: The file's path.
        :param theirs: The text of the folder's version, or None if the file does not exist there.
        :param kept: The text of the platform's version, or None if the file was deleted there.
        :returns: The outcome of the operation, or None if neither side has the file.
        """
        if kept is not None:
            return folder.write(path, kept, theirs)
        if theirs is not None:
            return folder.delete(path, theirs)
        return None

    def run_command(self, request: RunCommandArguments, is_always: bool) -> AppToolResult:
        """
        Run a command in the connected folder.

        :param request: The tool's arguments.
        :param is_always: Whether the user approved this command permanently.
        :returns: The tool result, with the command's output and exit code.
        """
        folder = self.context.folder
        if folder is None:
            return invalid(NOT_CONNECTED)
        decision = folder.decide(request.command)
        if decision == "deny":
            return invalid(COMMAND_DENIED)
        # if the rules require the user's approval, the harness obtained it before calling this tool.
        result = folder.command(request.command, is_approved=decision == "ask", is_always=is_always)
        if result.status == "denied":
            return invalid(COMMAND_DENIED)
        if result.status == "ask":
            return invalid("command: the person's rules changed, and now say to ask them. Call this again.")
        if result.status != "done":
            return AppToolResult(
                status="failed", message=result.message or result.status, content=result.output or None
            )
        return AppToolResult(status="ran", content=result.output, exit_code=result.exit_code)

    def request_secret(self, request: RequestSecretArguments) -> AppToolResult:
        """
        Request a Secret from the user, which the console prompts for in a separate form.

        :param request: The tool's arguments.
        :returns: The tool result.
        """
        context = self.context
        context.secrets.setdefault(request.name, False)
        queue_save_app_secret(context.project_id, request.name, request.description)
        return AppToolResult(
            status="saved", message="The page shows the person a form for it, under Passwords and keys."
        )

    def conflict_owner(self, file: ProjectFile) -> Optional[ConflictOwner]:
        """
        Identify the owner of an existing resource that a manifest would replace and that the app did not create.

        :param file: The manifest.
        :returns: The owner, or None if there is no conflict, either because no such resource exists or because the app
            created it.
        """
        person = self.context.user_profile
        owner = existing_owner(person, ManifestIdentity(kind=file.kind, name=file.name))
        if owner is None:
            return None
        if owner != person:
            return "other"
        if file.applied_digest:
            return None
        return "person"

    def conflict(self, path: str, file: ProjectFile, replaces: list[str]) -> str:
        """
        Describe the conflict between a manifest and an existing resource that the app did not create.

        :param path: The manifest's path.
        :param file: The manifest.
        :param replaces: The names of the user's own resources that the user has agreed to replace.
        :returns: An error message for the LLM, or an empty string if there is no conflict.
        """
        owner = self.conflict_owner(file)
        if owner is None:
            return ""
        if owner == "other":
            return f"{path}: somebody else's {file.kind} is named {file.name} already. Choose another name."
        if file.name in replaces:
            return ""
        return (
            f"{path}: the person has a {file.kind} named {file.name} already, which this app didn't make. Choose another "
            "name, or ask the person whether to replace it."
        )

    def problems(self, request: ApplyArguments) -> list[str]:
        """
        Check whether manifests can be applied.

        :param request: The tool's arguments.
        :returns: An error message for each manifest that cannot be applied, or an empty list.
        """
        manifests = self.context.manifests
        found = []
        for path in request.manifests:
            file = manifests.get(path)
            if file is None:
                found.append(f"{path}: the project has no such manifest.")
                continue
            conflict = self.conflict(path, file, request.replaces)
            if conflict:
                found.append(conflict)
        return found

    def record_apply(self, applied: AppliedManifest) -> ManifestResult:
        """
        Record the outcome of applying a manifest, and send the corresponding signal.

        :param applied: The outcome.
        :returns: The outcome in the form that is returned to the LLM.
        """
        context = self.context
        file = context.files[applied.path]
        url = ""
        file.apply_error = applied.message or applied.status
        if applied.status == APPLIED:
            file.apply_error = ""
            file.applied_digest = content_digest(file.content)
            url = workbench_url(context.user_profile, file.kind, file.name)
        queue_save_app_apply(
            context.project_id, applied.path, file.content, file.written_at, file.kind, file.name, file.apply_error
        )
        signal = app_manifest_applied if applied.status == APPLIED else app_manifest_apply_failed
        signal.send(
            sender=self.__class__, project_id=context.project_id, path=applied.path, kind=file.kind, name=file.name
        )
        return ManifestResult.model_validate(
            {
                "path": applied.path,
                "kind": file.kind,
                "name": file.name,
                "status": applied.status,
                "message": applied.message,
                "url": url,
            }
        )

    def apply(self, request: ApplyArguments) -> AppToolResult:
        """
        Apply manifests to the platform, after the user has approved the call.

        If any of the manifests cannot be applied, none of them is.

        :param request: The tool's arguments.
        :returns: The tool result, with the outcome of each manifest.
        """
        problems = self.problems(request)
        if problems:
            app_apply_refused.send(sender=self.__class__, project_id=self.context.project_id)
            return invalid("; ".join(problems))
        results = self.apply_and_record(request.manifests)
        is_applied = all(result.status == APPLIED for result in results)
        return AppToolResult(status="applied" if is_applied else "failed", results=results)

    def apply_and_record(self, paths: list[str]) -> list[ManifestResult]:
        """
        Apply manifests to the platform, and record the outcome of each.

        :param paths: The paths of the manifests, all of which must exist in the project.
        :returns: The outcome of each manifest, in the order in which they were applied.
        """
        context = self.context
        project_id = context.project_id
        contents = {path: context.files[path].content for path in paths}
        app_apply_initiated.send(sender=self.__class__, project_id=project_id, count=len(contents))
        results: list[ManifestResult] = []
        try:
            # record each outcome before applying the next manifest, so that the page can display progress.
            for applied in apply_manifests(context.user_profile, contents):
                result = self.record_apply(applied)
                results.append(result)
        except Exception:
            applied_count = len([result for result in results if result.status == APPLIED])
            app_apply_failed.send(sender=self.__class__, project_id=project_id, count=len(contents) - applied_count)
            raise
        failed = [result for result in results if result.status != APPLIED]
        if failed:
            app_apply_failed.send(sender=self.__class__, project_id=project_id, count=len(failed))
        else:
            app_apply_succeeded.send(sender=self.__class__, project_id=project_id, count=len(results))
        return results


__all__ = ["FileTools"]
