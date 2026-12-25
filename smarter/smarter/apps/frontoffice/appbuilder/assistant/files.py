"""
The tools with which App Builder's LLM works on a project's files: its skills, its manifests and its Secrets' names.

Every file is read and written as the project's permissions allow. A manifest is saved only if the platform would accept it
(:func:`~smarter.apps.frontoffice.appbuilder.manifests.check_manifest`).
"""

from typing import Literal, Optional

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
"""Whose the resource is that a manifest would replace: the person's own, or somebody else's."""


COMMAND_DENIED = (
    "command: the rules on the person's computer deny this command, so it didn't run. If it is needed, tell the person what "
    "it does and why, and give it to them to run themselves."
)
"""What the LLM is told of a command that isn't run."""


class FileTools:
    """
    The tools of one prompt that work on its project's files.

    :param context: The project, as the prompt reads and changes it.
    """

    def __init__(self, context: ProjectContext):
        self.context = context

    def open_skill(self, request: OpenSkillArguments) -> AppToolResult:
        """
        Return a skill of the project.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM, with the skill's text.
        """
        skills = self.context.guidance.skills
        skill = skills.get(request.name)
        if skill is None:
            return invalid(f"name: the project's skills are: {', '.join(skills) or 'none yet'}.")
        return AppToolResult(status="found", content=skill.content)

    def read(self, request: ReadFileArguments) -> AppToolResult:
        """
        Return one of the project's files.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM, with the file's text.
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
        Return the two versions of a file that changed on both sides.

        :param folder: The person's folder.
        :param path: The file's path.
        :param file: The project's version.
        :returns: What the tool tells the LLM.
        """
        theirs = folder.read(path)
        if theirs.status != "done":
            return invalid(theirs.message)
        in_folder = theirs.content if theirs.content is not None else "(The file was deleted there.)"
        content = f"<folder>\n{in_folder}\n</folder>\n<platform>\n{file.content}\n</platform>"
        return AppToolResult(status="found", message="The file changed on both sides.", content=content)

    def put(self, path: str, content: str, kind: str = "", name: str = "") -> AppToolResult:
        """
        Write a file, in the person's folder first if one is connected.

        :param path: Its path.
        :param content: Its whole text.
        :param kind: A manifest's kind, or empty.
        :param name: A manifest's name, or empty.
        :returns: What the tool tells the LLM.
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
        Return why a file wasn't written or deleted in the person's folder.

        :param path: The file's path.
        :param result: What the cli said.
        :returns: What the tool tells the LLM. If the person changed the file meanwhile, that is its new text.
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
        Write a manifest.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM.
        """
        return self.save(request.path, request.content)

    def edit(self, request: EditManifestArguments) -> AppToolResult:
        """
        Replace one passage of a manifest.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM.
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
        Return the path of another manifest of the project that declares the same resource.

        :param path: The path of the manifest that is written.
        :param identity: Its kind and name.
        :returns: The other path, or None.
        """
        for other, file in self.context.manifests.items():
            if other != path and (file.kind, file.name) == (identity.kind, identity.name):
                return other
        return None

    def save(self, path: str, content: str) -> AppToolResult:
        """
        Check a manifest, and save it.

        :param path: Its path.
        :param content: Its whole text.
        :returns: What the tool tells the LLM: everything to correct, if the platform wouldn't accept it.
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

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM.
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
        Keep one version of a file that changed on both sides.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM.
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
        Replace the folder's version of a file with the project's.

        :param folder: The person's folder.
        :param path: The file's path.
        :param theirs: The folder's text, or None if it has no such file.
        :param kept: The project's text, or None if it deleted the file.
        :returns: What became of it, or None if there was nothing to do.
        """
        if kept is not None:
            return folder.write(path, kept, theirs)
        if theirs is not None:
            return folder.delete(path, theirs)
        return None

    def run_command(self, request: RunCommandArguments, is_always: bool) -> AppToolResult:
        """
        Run a command in the person's folder.

        :param request: The tool's arguments.
        :param is_always: Whether the person agreed to this command for good.
        :returns: What the tool tells the LLM, with what the command printed.
        """
        folder = self.context.folder
        if folder is None:
            return invalid(NOT_CONNECTED)
        decision = folder.decide(request.command)
        if decision == "deny":
            return invalid(COMMAND_DENIED)
        # the prompt waited for the person before it called this, if their rules say to ask.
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
        Ask the person for a Secret, in a form that the page shows them.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM.
        """
        context = self.context
        context.secrets.setdefault(request.name, False)
        queue_save_app_secret(context.project_id, request.name, request.description)
        return AppToolResult(
            status="saved", message="The page shows the person a form for it, under Passwords and keys."
        )

    def conflict_owner(self, file: ProjectFile) -> Optional[ConflictOwner]:
        """
        Return whose resource a manifest would replace, if this app didn't make that resource.

        :param file: The manifest.
        :returns: Its owner, or None if applying the manifest replaces nothing, or what this app made.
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
        Return why applying a manifest would change a resource that isn't this app's.

        :param path: The manifest's path.
        :param file: The manifest.
        :param replaces: The names of the person's own resources that they want replaced.
        :returns: What the LLM is told, or empty.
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
        Return why these manifests can't be applied.

        :param request: The tool's arguments.
        :returns: What the LLM is told of each problem, or an empty list.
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
        Record what became of applying a manifest.

        :param applied: What the platform said.
        :returns: What the LLM is told of it.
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
        Apply manifests to the platform, once the person has allowed it.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM, with what became of each manifest.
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
        Apply manifests to the platform, and record what became of each one.

        :param paths: The paths of manifests that the project has.
        :returns: What became of each one, in the order in which they were applied.
        """
        context = self.context
        project_id = context.project_id
        contents = {path: context.files[path].content for path in paths}
        app_apply_initiated.send(sender=self.__class__, project_id=project_id, count=len(contents))
        try:
            applied_manifests = apply_manifests(context.user_profile, contents)
        except Exception:
            app_apply_failed.send(sender=self.__class__, project_id=project_id, count=len(contents))
            raise
        results = []
        for applied in applied_manifests:
            result = self.record_apply(applied)
            results.append(result)
        failed = [result for result in results if result.status != APPLIED]
        if failed:
            app_apply_failed.send(sender=self.__class__, project_id=project_id, count=len(failed))
        else:
            app_apply_succeeded.send(sender=self.__class__, project_id=project_id, count=len(results))
        return results


__all__ = ["FileTools"]
