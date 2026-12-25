"""
The tools with which App Builder's LLM works in a project.

Smarter answers them itself, in the prompt. Each changes the prompt's copy of the project
(:class:`~smarter.apps.frontoffice.appbuilder.assistant.context.ProjectContext`), and queues the change for a worker to
save (:mod:`smarter.apps.frontoffice.appbuilder.tasks.queue`). The design, the requirements and the decisions are here;
the skills, the manifests and the Secrets are in :mod:`~smarter.apps.frontoffice.appbuilder.assistant.files`. Only an apply
and a database's script change anything outside the project, so they wait for the person to allow them.

What the person says about their app is private, so nothing here logs it.
"""

import uuid
from collections.abc import Callable, Collection
from typing import Optional, Union

from django.utils import timezone
from pydantic import BaseModel, JsonValue, ValidationError

from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.frontoffice.appbuilder.const import (
    DESIGN_PATH,
    MAXIMUM_FILE_LENGTH,
    TOOL_ROUNDS,
)
from smarter.apps.frontoffice.appbuilder.models.app_record import KEY_LENGTH
from smarter.apps.frontoffice.appbuilder.repositories import prefix_of, slug_of
from smarter.apps.frontoffice.appbuilder.tasks.queue import (
    queue_describe_app_project,
    queue_save_app_record,
    queue_withdraw_app_record,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.tools import arguments_of, function_tool, validation_errors
from smarter.lib.typing import SmarterDictType

from .apps import apps_of
from .base import AppToolResult, edited_text, invalid
from .context import ProjectContext, ProjectRecord
from .databases import DatabaseTools
from .files import FileTools
from .history import search_history
from .references import ReferenceTools
from .teamwork import TeamTools
from .tools import (
    ALL_TOOLS,
    APPLY,
    CANCEL_TEAM,
    DELETE_MANIFEST,
    EDIT_DESIGN,
    EDIT_MANIFEST,
    KEEP_VERSION,
    RUN_COMMAND,
    RUN_DATABASE_SCRIPT,
    START_TEAM,
    TOOLS,
    WRITE_DESIGN,
    WRITE_MANIFEST,
    AnswerTeamArguments,
    ApplyArguments,
    CancelTeamArguments,
    DatabaseStatusArguments,
    DeleteManifestArguments,
    DescribeArguments,
    EditDesignArguments,
    EditManifestArguments,
    ExampleManifestsArguments,
    KeepVersionArguments,
    ListAppsArguments,
    OpenSkillArguments,
    ReadFileArguments,
    ReadReferenceArguments,
    RecordArguments,
    RequestSecretArguments,
    RunCommandArguments,
    RunDatabaseScriptArguments,
    SearchHistoryArguments,
    SearchReferencesArguments,
    StartTeamArguments,
    WithdrawArguments,
    WriteDesignArguments,
    WriteManifestArguments,
    display_names,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

ANY_MANIFEST = "src/frontoffice/llm-clients/any.yaml"
"""A path that stands for every manifest's, for a call whose arguments aren't known yet."""

ATTENDED_TOOLS = frozenset((APPLY, RUN_DATABASE_SCRIPT, RUN_COMMAND, KEEP_VERSION, START_TEAM, CANCEL_TEAM))
"""The tools that App Builder uses only while the person is there, because they allowed the call or asked for it."""

ASK_FIRST = (
    "The person must allow this, and isn't here to be asked, so it wasn't done. Say in your answer what should be done and "
    "why, so that they can decide."
)
"""What the LLM is told of a call that would ask a person who isn't there."""

WRITTEN_PATHS = {
    WRITE_DESIGN: DESIGN_PATH,
    EDIT_DESIGN: DESIGN_PATH,
    WRITE_MANIFEST: ANY_MANIFEST,
    EDIT_MANIFEST: ANY_MANIFEST,
    DELETE_MANIFEST: ANY_MANIFEST,
    KEEP_VERSION: ANY_MANIFEST,
}
"""The file that each tool writes, by the tool's function name, unless the call's own ``path`` names it."""


class AppBuilderToolkit:
    """
    The App Builder tools of one prompt, for one project.

    :param context: The project, as the prompt reads and changes it.
    :param allowed: The names of the tools that a member of the team has, or None for App Builder itself, which has all.
    :param is_alone: Whether nobody reads the answer as it is written, so that no call can ask the person: a member's
        prompt, or a report that Smarter had App Builder write.
    """

    tool_rounds = TOOL_ROUNDS
    """See :class:`~smarter.apps.backoffice.llmtool.toolkit.NeedsToolRounds`."""

    def __init__(self, context: ProjectContext, allowed: Optional[Collection[str]] = None, is_alone: bool = False):
        self.context = context
        self.allowed = allowed
        self.is_alone = is_alone
        self.files = FileTools(context)
        self.databases = DatabaseTools(context, self.files)
        self.references = ReferenceTools()
        self.team = TeamTools(context)
        self.is_always = False
        """Whether the person agreed for good to the command that runs next."""

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the tools, as the OpenAI api expects them.

        :returns: One function tool for each of :data:`TOOLS`, and those that work in a folder while one is connected.
        """
        tools = []
        available = TOOLS if self.context.folder is None else ALL_TOOLS
        for name, (model, description) in available.items():
            if not self.offers(name):
                continue
            tools.append(function_tool(name, description, model))
        return tools

    def offers(self, function_name: str) -> bool:
        """
        Return whether this prompt may use a tool.

        :param function_name: The tool's function name.
        :returns: True if a member's list has it, or for App Builder itself, unless the person must be there for it.
        """
        if self.allowed is not None:
            return function_name in self.allowed
        return not (self.is_alone and function_name in ATTENDED_TOOLS)

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function is one of this toolkit's.

        :param function_name: The function that the LLM called.
        :returns: True for the App Builder tools.
        """
        return function_name in ALL_TOOLS

    def display_name(self, function_name: str) -> str:
        """
        Return what the person reads while the tool runs.

        :param function_name: The function that the LLM called.
        :returns: The tool's name in plain language.
        """
        return display_names().get(function_name, function_name)

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return None: the tools belong to App Builder itself, not to a resource of their own.

        :param function_name: The function that the LLM called.
        :returns: None.
        """
        return None

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call before it runs, or nobody while the person isn't there: :meth:`call` refuses it.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: Whether the person must allow it.
        """
        if self.is_alone:
            return ToolWait.NONE
        return self.needs(function_name, arguments)

    def needs(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call.

        The person allows each apply and each database script, because it changes the platform or their data. A script for
        a database that doesn't exist is refused without asking them. A tool that writes in the project waits for them
        only if the project's permissions say to ask about the files that it writes.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: Whether the person must allow it.
        """
        if function_name == APPLY:
            return ToolWait.USER
        if function_name == RUN_DATABASE_SCRIPT:
            name = (arguments or {}).get("database")
            if isinstance(name, str) and not self.databases.must_ask(name):
                return ToolWait.NONE
            return ToolWait.USER
        if function_name == RUN_COMMAND:
            return self.command_waits_for(arguments)
        path = WRITTEN_PATHS.get(function_name)
        named_path = (arguments or {}).get("path")
        if path is not None and isinstance(named_path, str):
            path = named_path
        if path is not None and self.context.decide("Edit", path) == "ask":
            return ToolWait.USER
        return ToolWait.NONE

    def command_waits_for(self, arguments: Optional[SmarterDictType]) -> ToolWait:
        """
        Return who must agree to a command before it runs.

        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: The person, unless their rules allow or deny it. A denied command is refused without asking them.
        """
        folder = self.context.folder
        command = (arguments or {}).get("command")
        if folder is None or not isinstance(command, str):
            return ToolWait.USER
        if folder.decide(command) == "ask":
            return ToolWait.USER
        return ToolWait.NONE

    def can_always_allow(self, function_name: str) -> bool:
        """
        Return whether the person may agree to a call for good, which their own rules then remember.

        :param function_name: The function that the LLM called.
        :returns: True for a command.
        """
        return function_name == RUN_COMMAND

    def allow_always(self, function_name: str) -> None:
        """
        Remember that the person agreed for good to the call that runs next.

        :param function_name: The function that the LLM called.
        """
        self.is_always = self.can_always_allow(function_name)

    def run_command(self, request: RunCommandArguments) -> AppToolResult:
        """
        Run a command in the person's folder.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM.
        """
        is_always = self.is_always
        self.is_always = False
        return self.files.run_command(request, is_always)

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return None: the tools use no resource that a budget applies to.

        :param function_name: The function that the LLM called.
        :returns: None.
        """
        return None

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return False: the tools write, or read one person's private project.

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: False.
        """
        return False

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer a call of one of the tools, which uses no resource and is charged to none.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The result.
        """
        result = self.call(function_name, arguments)
        output = result.model_dump(mode="json", exclude_none=True)
        return ToolCallAnswer(output=output)

    def call(self, function_name: str, arguments: Union[SmarterDictType, str, None] = None) -> AppToolResult:
        """
        Validate a call's arguments, and run the tool.

        :param function_name: The function that the LLM called.
        :param arguments: Its arguments, as a dict or a JSON string.
        :returns: What the tool tells the LLM.
        """
        entry = ALL_TOOLS.get(function_name)
        if entry is None or not self.offers(function_name):
            return invalid(f"{function_name} is not one of your tools.")
        model, _ = entry
        try:
            request = model.model_validate(arguments_of(arguments))
        except ValidationError as e:
            return invalid("; ".join(validation_errors(e)))
        except ValueError as e:
            return invalid(str(e))
        if self.is_alone and self.needs(function_name, request.model_dump(mode="json")) != ToolWait.NONE:
            return invalid(ASK_FIRST)
        logger.debug("project %s: %s", self.context.project_id, function_name)
        return self.run(request)

    def run(self, request: BaseModel) -> AppToolResult:
        """
        Run the tool whose arguments these are.

        :param request: The validated arguments, whose class says which tool was called.
        :returns: What the tool tells the LLM.
        """
        handlers: dict[type[BaseModel], Callable[..., AppToolResult]] = {
            DescribeArguments: self.describe,
            WriteDesignArguments: self.write_design,
            EditDesignArguments: self.edit_design,
            RecordArguments: self.record,
            WithdrawArguments: self.withdraw,
            SearchHistoryArguments: self.search,
            ListAppsArguments: self.list_apps,
            OpenSkillArguments: self.files.open_skill,
            ReadFileArguments: self.files.read,
            ExampleManifestsArguments: self.references.examples,
            SearchReferencesArguments: self.references.search,
            ReadReferenceArguments: self.references.read,
            WriteManifestArguments: self.files.write,
            EditManifestArguments: self.files.edit,
            DeleteManifestArguments: self.files.delete,
            RequestSecretArguments: self.files.request_secret,
            ApplyArguments: self.files.apply,
            RunDatabaseScriptArguments: self.databases.run_script,
            DatabaseStatusArguments: self.databases.status,
            RunCommandArguments: self.run_command,
            StartTeamArguments: self.team.start,
            AnswerTeamArguments: self.team.answer,
            CancelTeamArguments: self.team.cancel,
            KeepVersionArguments: self.files.keep_version,
        }
        return handlers[type(request)](request)

    def describe(self, request: DescribeArguments) -> AppToolResult:
        """
        Name and describe the app.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM.
        """
        self.context.name = request.name
        self.context.description = request.description
        queue_describe_app_project(self.context.project_id, request.name, request.description)
        if self.context.manifests:
            return AppToolResult(status="saved", message="The manifests that exist keep the names that they have.")
        # the guidance in this prompt was generated with the app's earlier name, and a worker is generating it again.
        message = (
            f"From now on, the names of the app's resources start with {prefix_of(request.name)}_, and its annotations with "
            f"{slug_of(request.name)}.example/. This replaces the prefixes that the guidance in this prompt gives."
        )
        return AppToolResult(status="saved", message=message)

    def write_design(self, request: WriteDesignArguments) -> AppToolResult:
        """
        Write the whole design document.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM.
        """
        return self.save_design(request.content)

    def save_design(self, content: str) -> AppToolResult:
        """
        Save the design document, if the project's permissions let App Builder write it.

        :param content: The whole document.
        :returns: What the tool tells the LLM.
        """
        context = self.context
        refusal = context.refusal("Edit", DESIGN_PATH)
        if refusal:
            return invalid(refusal)
        return self.files.put(DESIGN_PATH, content)

    def edit_design(self, request: EditDesignArguments) -> AppToolResult:
        """
        Replace one passage of the design document.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM: what to correct, unless the passage occurs exactly once.
        """
        edited, message = edited_text(DESIGN_PATH, self.context.design, request.oldText, request.newText)
        if edited is None:
            return invalid(message)
        if len(edited) > MAXIMUM_FILE_LENGTH:
            return invalid(f"newText: {DESIGN_PATH} would be longer than {MAXIMUM_FILE_LENGTH} characters.")
        return self.save_design(edited)

    def record(self, request: RecordArguments) -> AppToolResult:
        """
        Record requirements, decisions and notes.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM, with the new records' keys, in the order of the call.
        """
        context = self.context
        keys = []
        for record in request.records:
            # the first characters of a random UUID, e.g. "3f2a91bc": short enough for the LLM to repeat without a mistake.
            key = uuid.uuid4().hex[:KEY_LENGTH]
            context.records[key] = ProjectRecord(kind=record.kind, text=record.text, reason=record.reason)
            queue_save_app_record(context.project_id, key, record.kind, record.text, record.reason)
            keys.append(key)
        return AppToolResult(status="saved", message=f"keys: {', '.join(keys)}")

    def withdraw(self, request: WithdrawArguments) -> AppToolResult:
        """
        Withdraw a requirement, a decision or a note.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM.
        """
        context = self.context
        if request.key not in context.records:
            message = f"key: the project has no active requirement, decision or note {request.key}."
            return invalid(message)
        del context.records[request.key]
        queue_withdraw_app_record(context.project_id, request.key, request.reason)
        return AppToolResult(status="saved")

    def search(self, request: SearchHistoryArguments) -> AppToolResult:
        """
        Search the project's whole conversation.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM, with the messages that were found.
        """
        found = search_history(self.context.prompt_id, request.query)
        matches: list[JsonValue] = [match.model_dump(mode="json") for match in found]
        return AppToolResult(status="found", matches=matches)

    def list_apps(self, request: ListAppsArguments) -> AppToolResult:
        """
        List the person's apps.

        :param request: The tool's arguments, which are none.
        :returns: What the tool tells the LLM, with the apps, and the time, to which "last month" is relative.
        """
        context = self.context
        apps = apps_of(context.user_profile.user, context.project_id)
        now = timezone.now().isoformat(timespec="minutes")
        return AppToolResult(status="found", message=f"It is {now} now.", matches=apps)


__all__ = ["WRITTEN_PATHS", "AppBuilderToolkit"]
