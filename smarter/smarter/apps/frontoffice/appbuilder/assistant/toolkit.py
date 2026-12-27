"""
The toolkit: what App Builder can do, and which actions require the user's approval.

App Builder's LLM works by using tools. To use a tool, the LLM replies with the tool's name and arguments, instead of an answer for the
user. Smarter runs the tool, and sends the result back to the LLM. :class:`AppBuilderToolkit` receives every request from the LLM to use
a tool, checks the request, and passes the request to the Python method that does the work.

**What App Builder can do**

- **Design the app.** App Builder names the app, and writes ``docs/Design.md``. The methods are in :class:`AppBuilderToolkit`.
- **Record requirements, decisions and notes.** The methods are in :class:`AppBuilderToolkit`.
- **Search the conversation**, with :mod:`~smarter.apps.frontoffice.appbuilder.assistant.history`.
- **List the user's other apps**, with :mod:`~smarter.apps.frontoffice.appbuilder.assistant.apps`.
- **Look up Smarter's documentation and source code**, with :mod:`~smarter.apps.frontoffice.appbuilder.assistant.references`.
- **Build the app**: write manifests, ask the user for passwords and API keys, and apply the manifests to the platform, with
  :mod:`~smarter.apps.frontoffice.appbuilder.assistant.files`.
- **Create and change the app's database tables**, with :mod:`~smarter.apps.frontoffice.appbuilder.assistant.databases`.
- **Delegate work to a team of LLMClients**, with :mod:`~smarter.apps.frontoffice.appbuilder.assistant.teamwork`.

**What requires the user's approval**

Smarter asks the user for approval in the chat before App Builder:

- applies manifests, because applying a manifest creates or changes a resource on the platform;
- runs an SQL script, because an SQL script changes the app's data;
- runs a command on the user's computer, unless the user's permission rules already allow or deny the command;
- changes a file for which the user's permission rules say ``ask``.
  :mod:`~smarter.apps.frontoffice.appbuilder.assistant.permissions` explains the rules.

All other tools run immediately.

App Builder's team works in the background, where the user is absent. If a member of the team uses a tool that requires approval, Smarter
rejects the request, and tells the LLM to say in its answer what the user should do, and why.

**How it works**

The harness is the part of Smarter that manages the conversation between a user and an LLM. For example, the LLM asks to apply the
manifest of a clinic's LLMClient. The harness then makes the following Python calls:

.. code-block:: python

   toolkit = AppBuilderToolkit(context)
   arguments = {"manifests": ["src/frontoffice/llm-clients/clinic-front-desk.yaml"]}

   # 1. The harness asks whose approval smarter_app_apply requires. waits_for() returns ToolWait.USER, so the harness displays
   #    the request in the chat, and waits for the user to allow or deny it.
   toolkit.waits_for("smarter_app_apply", arguments)  # ToolWait.USER

   # 2. The user allows the request. answer() validates the arguments, and calls FileTools.apply(), which applies the manifest.
   answer = toolkit.answer("smarter_app_apply", arguments)

   # 3. The harness sends answer.output to the LLM, and the LLM continues the conversation.
   answer.output["status"]  # "applied"

**Privacy**

What a user says about their app is private. :class:`AppBuilderToolkit` logs only the project's id and the name of the tool.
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
"""A placeholder path that represents any manifest, for evaluating a call whose arguments are not yet known."""

ATTENDED_TOOLS = frozenset((APPLY, RUN_DATABASE_SCRIPT, RUN_COMMAND, KEEP_VERSION, START_TEAM, CANCEL_TEAM))
"""The tools that App Builder may use only while the user is present.

The user must either approve these calls or have requested them.
"""

ASK_FIRST = (
    "The person must allow this, and isn't here to be asked, so it wasn't done. Say in your answer what should be done and "
    "why, so that they can decide."
)
"""The error message that the LLM receives when a call requires approval but no user is present to give it."""

WRITTEN_PATHS = {
    WRITE_DESIGN: DESIGN_PATH,
    EDIT_DESIGN: DESIGN_PATH,
    WRITE_MANIFEST: ANY_MANIFEST,
    EDIT_MANIFEST: ANY_MANIFEST,
    DELETE_MANIFEST: ANY_MANIFEST,
    KEEP_VERSION: ANY_MANIFEST,
}
"""The path that each tool writes to, keyed by the tool's function name.

If the call's arguments include a ``path``, it takes precedence.
"""


class AppBuilderToolkit:
    """
    The connection between the harness and App Builder's tools.

    The harness, which manages the conversation of every LLMClient, uses the tools of any class that implements the
    :class:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit` protocol. :class:`AppBuilderToolkit` implements the protocol for App
    Builder. The most important parts of the protocol are:

    - :attr:`tools`: the description of each tool, which the harness sends to the LLM.
    - :meth:`owns`: whether a tool is one of App Builder's.
    - :meth:`waits_for`: whose approval a tool requires before it runs.
    - :meth:`display_name`: the message that the chat displays while a tool runs.
    - :meth:`answer`: runs a tool, and returns the tool's result.

    :meth:`answer` runs a tool in two steps. :meth:`call` validates the arguments, and :meth:`run` calls the Python method that does
    the tool's work.

    A member of App Builder's team has only the tools that the Orchestrator's manifest lists for the member. When App Builder answers
    a message that Smarter sent, instead of the user, App Builder has every tool except the :data:`ATTENDED_TOOLS`.

    :param context: The state of the project.
    :param allowed: The function names of the tools that a member of the team may use, or None for App Builder itself,
        which is not restricted to a list.
    :param is_alone: Whether the prompt runs unattended, so that no user is present to approve a call. This is the case
        for a team member's prompt, and for one that Smarter sends to have App Builder report on the team's work.
    """

    tool_rounds = TOOL_ROUNDS
    """The maximum number of tool call rounds in a prompt.

    See :class:`~smarter.apps.backoffice.llmtool.toolkit.NeedsToolRounds`.
    """

    def __init__(self, context: ProjectContext, allowed: Optional[Collection[str]] = None, is_alone: bool = False):
        self.context = context
        self.allowed = allowed
        self.is_alone = is_alone
        self.files = FileTools(context)
        self.databases = DatabaseTools(context, self.files)
        self.references = ReferenceTools()
        self.team = TeamTools(context)
        self.is_always = False
        """Whether the user permanently approved the command that is about to run."""

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the tool definitions, in the OpenAI API's format.

        :returns: The definitions of the tools that this prompt may use. Those in :data:`~.tools.FOLDER_TOOLS` are
            included only while a folder is connected.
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
        :returns: For a member of the team, whether the tool is in the member's list. For App Builder itself, True,
            except for :data:`ATTENDED_TOOLS` in an unattended prompt.
        """
        if self.allowed is not None:
            return function_name in self.allowed
        return not (self.is_alone and function_name in ATTENDED_TOOLS)

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function belongs to this toolkit.

        :param function_name: The name of the function that the LLM called.
        :returns: True if it is one of App Builder's tools.
        """
        return function_name in ALL_TOOLS

    def display_name(self, function_name: str) -> str:
        """
        Return the progress message that the chat displays while a tool runs.

        :param function_name: The name of the function that the LLM called.
        :returns: The localized message, or the function name if the tool has none.
        """
        return display_names().get(function_name, function_name)

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return None, because the tools belong to App Builder itself rather than to a separate resource.

        :param function_name: The name of the function that the LLM called.
        :returns: None.
        """
        return None

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return whose approval a call requires before it runs.

        In an unattended prompt, this is always :attr:`~smarter.apps.backoffice.llmtool.toolkit.ToolWait.NONE`, because
        nobody is present to give approval. :meth:`call` then rejects any call that would require it.

        :param function_name: The name of the function that the LLM called.
        :param arguments: The call's arguments, or None if they are not yet known.
        :returns: Whose approval is required, if any.
        """
        if self.is_alone:
            return ToolWait.NONE
        return self.needs(function_name, arguments)

    def needs(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return whose approval a call requires, regardless of whether a user is present.

        Applying manifests and running a database script always require the user's approval, because they change the
        platform or the user's data. The exception is a script for a database that does not exist, which is rejected
        without asking the user. A tool that writes to a project file requires approval only if the project's permission
        rules say so.

        :param function_name: The name of the function that the LLM called.
        :param arguments: The call's arguments, or None if they are not yet known.
        :returns: Whose approval is required, if any.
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
        Return whose approval a command requires before it runs.

        :param arguments: The call's arguments, or None if they are not yet known.
        :returns: The user's, unless their permission rules allow or deny the command. A denied command is rejected
            without asking the user.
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
        Return whether the user may approve calls of a function permanently.

        A permanent approval is stored as a rule in the permissions file on the user's computer.

        :param function_name: The name of the function that the LLM called.
        :returns: True only for the tool that runs commands.
        """
        return function_name == RUN_COMMAND

    def allow_always(self, function_name: str) -> None:
        """
        Record that the user permanently approved the call that is about to run.

        :param function_name: The name of the function that the LLM called.
        """
        self.is_always = self.can_always_allow(function_name)

    def run_command(self, request: RunCommandArguments) -> AppToolResult:
        """
        Run a command in the connected folder.

        A permanent approval that :meth:`allow_always` recorded applies to this call only, and is then cleared.

        :param request: The tool's arguments.
        :returns: The tool result.
        """
        is_always = self.is_always
        self.is_always = False
        return self.files.run_command(request, is_always)

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return None, because the tools do not use any resource that is subject to a budget.

        :param function_name: The name of the function that the LLM called.
        :returns: None.
        """
        return None

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return False, because the tools either modify a project or read a user's private data.

        :param function_name: The name of the function that the LLM called.
        :param result: The result of the call.
        :returns: False.
        """
        return False

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Run a tool call, and return its result to the harness.

        The result names no resources, so the call is not charged to any.

        :param function_name: The name of the function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The result.
        """
        result = self.call(function_name, arguments)
        output = result.model_dump(mode="json", exclude_none=True)
        return ToolCallAnswer(output=output)

    def call(self, function_name: str, arguments: Union[SmarterDictType, str, None] = None) -> AppToolResult:
        """
        Validate the arguments of a tool call, and run the tool.

        :param function_name: The name of the function that the LLM called.
        :param arguments: The arguments, as a dict or as a JSON string.
        :returns: The tool result. Its status is ``invalid`` if the tool is not available to this prompt, the arguments
            are invalid, or the call requires approval in an unattended prompt.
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
        Dispatch validated arguments to the tool's handler.

        :param request: The validated arguments, whose class identifies the tool.
        :returns: The tool result.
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
        Set the app's name and description.

        :param request: The tool's arguments.
        :returns: The tool result. If the project has no manifests yet, it includes the new prefixes for the names of
            resources and annotations.
        """
        self.context.name = request.name
        self.context.description = request.description
        queue_describe_app_project(self.context.project_id, request.name, request.description)
        if self.context.manifests:
            return AppToolResult(status="saved", message="The manifests that exist keep the names that they have.")
        # the guidance in this prompt still contains the app's previous name, until a worker regenerates it.
        message = (
            f"From now on, the names of the app's resources start with {prefix_of(request.name)}_, and its annotations with "
            f"{slug_of(request.name)}.example/. This replaces the prefixes that the guidance in this prompt gives."
        )
        return AppToolResult(status="saved", message=message)

    def write_design(self, request: WriteDesignArguments) -> AppToolResult:
        """
        Replace the entire design document.

        :param request: The tool's arguments.
        :returns: The tool result.
        """
        return self.save_design(request.content)

    def save_design(self, content: str) -> AppToolResult:
        """
        Save the design document, subject to the project's permission rules.

        :param content: The complete text of the document.
        :returns: The tool result.
        """
        context = self.context
        refusal = context.refusal("Edit", DESIGN_PATH)
        if refusal:
            return invalid(refusal)
        return self.files.put(DESIGN_PATH, content)

    def edit_design(self, request: EditDesignArguments) -> AppToolResult:
        """
        Replace a passage of the design document.

        :param request: The tool's arguments.
        :returns: The tool result, with an error message if the passage does not occur exactly once.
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
        :returns: The tool result, with the keys of the new records, in the order in which they were given.
        """
        context = self.context
        keys = []
        for record in request.records:
            # use a prefix of a random UUID, e.g. "3f2a91bc", because an LLM may not reproduce a full UUID accurately.
            key = uuid.uuid4().hex[:KEY_LENGTH]
            context.records[key] = ProjectRecord(kind=record.kind, text=record.text, reason=record.reason)
            queue_save_app_record(context.project_id, key, record.kind, record.text, record.reason)
            keys.append(key)
        return AppToolResult(status="saved", message=f"keys: {', '.join(keys)}")

    def withdraw(self, request: WithdrawArguments) -> AppToolResult:
        """
        Withdraw a requirement, a decision or a note.

        :param request: The tool's arguments.
        :returns: The tool result.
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
        Search the project's entire conversation.

        :param request: The tool's arguments.
        :returns: The tool result, with the matching messages.
        """
        found = search_history(self.context.prompt_id, request.query)
        matches: list[JsonValue] = [match.model_dump(mode="json") for match in found]
        return AppToolResult(status="found", matches=matches)

    def list_apps(self, request: ListAppsArguments) -> AppToolResult:
        """
        List the user's apps.

        :param request: The tool's arguments, of which there are none.
        :returns: The tool result, with a summary of each app. It includes the current time, so that the LLM can
            interpret relative dates such as "last month".
        """
        context = self.context
        apps = apps_of(context.user_profile.user, context.project_id)
        now = timezone.now().isoformat(timespec="minutes")
        return AppToolResult(status="found", message=f"It is {now} now.", matches=apps)


__all__ = ["WRITTEN_PATHS", "AppBuilderToolkit"]
