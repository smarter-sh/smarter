"""
Tool descriptions: what the LLM reads to decide which tool to call, when, and with which arguments.

With every message, Smarter sends the LLM a description of each of App Builder's tools. The LLM chooses its tools from the descriptions
alone. If a description is unclear, the LLM uses the wrong tool, or uses the right tool at the wrong time. ``tools.py`` defines four
things for each tool:

- **The tool's name**, such as ``smarter_app_write_manifest``.
- **The tool's description**, which tells the LLM what the tool does and when to use the tool. :data:`TOOLS` contains the descriptions.
  :data:`FOLDER_TOOLS` contains the descriptions of the tools that App Builder has only while the user has a folder connected.
- **The tool's arguments**, which a Pydantic model defines. For example, :class:`WriteManifestArguments` defines the arguments of
  ``smarter_app_write_manifest``.
- **The tool's progress message**, such as "Writing a manifest", which the chat displays to the user while the tool runs.
  :func:`display_names` returns the progress messages, in the user's language.

.. warning::

   The docstring of an argument model is part of App Builder's instructions. Pydantic adds the docstring, and the ``description`` of each
   field, to the JSON Schema that Smarter sends to the LLM. If you change the docstring of an argument model, you change how App Builder
   behaves.

For example, Smarter sends the LLM the following JSON Schema for the arguments of ``smarter_app_search_history``. The first
``description`` is the docstring of :class:`SearchHistoryArguments`, and the second is the ``description`` of its ``query`` field:

.. code-block:: json

   {
     "description": "What to search the conversation for.",
     "properties": {
       "query": {
         "description": "A few words that the message holds.",
         "maxLength": 200,
         "minLength": 2,
         "type": "string"
       }
     },
     "required": ["query"]
   }

**Adding a tool**

1. Add the tool's name, argument model, description and progress message to ``tools.py``.
2. Write the Python method that does the tool's work. For example, the methods of the tools for manifests are in ``files.py``.
3. Add the argument model and the method to ``AppBuilderToolkit.run()``, in ``toolkit.py``.
"""

from typing import Literal, Optional

from django.utils.translation import gettext
from pydantic import BaseModel, Field

from smarter.apps.frontoffice.appbuilder.const import DESIGN_PATH, MAXIMUM_FILE_LENGTH
from smarter.apps.frontoffice.appbuilder.folder.contract import (
    MAXIMUM_COMMAND_LENGTH,
)
from smarter.apps.frontoffice.appbuilder.manifests import SNAKE_CASE
from smarter.apps.frontoffice.appbuilder.models.app_project import (
    MAXIMUM_DESCRIPTION_LENGTH,
    MAXIMUM_NAME_LENGTH,
)
from smarter.apps.frontoffice.appbuilder.models.app_record import (
    MAXIMUM_REASON_LENGTH,
    MAXIMUM_TEXT_LENGTH,
)
from smarter.apps.frontoffice.appbuilder.models.app_secret import (
    MAXIMUM_SECRET_DESCRIPTION_LENGTH,
    MAXIMUM_SECRET_NAME_LENGTH,
)

from .base import FUNCTION_NAME_PREFIX, TextArguments, ToolArguments

DESCRIBE = f"{FUNCTION_NAME_PREFIX}describe"
"""The name of the tool that sets the app's name and description."""

WRITE_DESIGN = f"{FUNCTION_NAME_PREFIX}write_design"
"""The name of the tool that writes the design document."""

EDIT_DESIGN = f"{FUNCTION_NAME_PREFIX}edit_design"
"""The name of the tool that replaces a passage of the design document."""

RECORD = f"{FUNCTION_NAME_PREFIX}record"
"""The name of the tool that records requirements, decisions and notes."""

WITHDRAW = f"{FUNCTION_NAME_PREFIX}withdraw"
"""The name of the tool that withdraws a requirement, a decision or a note."""

SEARCH_HISTORY = f"{FUNCTION_NAME_PREFIX}search_history"
"""The name of the tool that searches the user's messages in the project's conversation."""

LIST_APPS = f"{FUNCTION_NAME_PREFIX}list_apps"
"""The name of the tool that lists the user's apps."""

OPEN_SKILL = f"{FUNCTION_NAME_PREFIX}open_skill"
"""The name of the tool that reads one of the project's skills."""

READ_FILE = f"{FUNCTION_NAME_PREFIX}read_file"
"""The name of the tool that reads a file of the project."""

SEARCH_REFERENCES = f"{FUNCTION_NAME_PREFIX}search_references"
"""The name of the tool that searches Smarter's skills, ADRs, documentation and source code."""

READ_REFERENCE = f"{FUNCTION_NAME_PREFIX}read_reference"
"""The name of the tool that reads a file of Smarter's references, or lists a folder of them."""

EXAMPLE_MANIFESTS = f"{FUNCTION_NAME_PREFIX}example_manifests"
"""The name of the tool that returns an example manifest of each given kind."""

WRITE_MANIFEST = f"{FUNCTION_NAME_PREFIX}write_manifest"
"""The name of the tool that writes a manifest, and validates it."""

EDIT_MANIFEST = f"{FUNCTION_NAME_PREFIX}edit_manifest"
"""The name of the tool that replaces a passage of a manifest, and validates it."""

DELETE_MANIFEST = f"{FUNCTION_NAME_PREFIX}delete_manifest"
"""The name of the tool that deletes a manifest from the project."""

REQUEST_SECRET = f"{FUNCTION_NAME_PREFIX}request_secret"
"""The name of the tool that asks the user for the value of a Secret, on the project page."""

APPLY = f"{FUNCTION_NAME_PREFIX}apply"
"""The name of the tool that applies manifests to the platform, as the user."""

RUN_COMMAND = f"{FUNCTION_NAME_PREFIX}run_command"
"""The name of the tool that runs a command in the folder on the user's computer."""

KEEP_VERSION = f"{FUNCTION_NAME_PREFIX}keep_version"
"""The name of the tool that resolves a conflict between two versions of a file."""

RUN_DATABASE_SCRIPT = f"{FUNCTION_NAME_PREFIX}run_database_script"
"""The name of the tool that runs a SQL script in one of the app's databases."""

DATABASE_STATUS = f"{FUNCTION_NAME_PREFIX}database_status"
"""The name of the tool that returns the state of one of the app's databases."""

START_TEAM = f"{FUNCTION_NAME_PREFIX}start_team"
"""The name of the tool that starts App Builder's team."""

ANSWER_TEAM = f"{FUNCTION_NAME_PREFIX}answer_team"
"""The name of the tool that answers the question that the team is waiting for."""

CANCEL_TEAM = f"{FUNCTION_NAME_PREFIX}cancel_team"
"""The name of the tool that cancels the team's run."""

MANIFEST_PATH_DESCRIPTION = (
    "The manifest's path, e.g. src/frontoffice/llm-clients/clinic-front-desk.yaml. The README.md of src/core/, "
    "src/backoffice/ and src/frontoffice/ says which folder each kind has."
)
"""The description of the ``path`` argument, which several of the tools for manifests share."""

MAXIMUM_NEW_RECORDS = 20
"""The maximum number of requirements, decisions and notes that a single call may record."""

MAXIMUM_APPLIED = 100
"""The maximum number of manifests that a single call may apply."""


class DescribeArguments(ToolArguments):
    """The app's name and description."""

    name: str = Field(min_length=1, max_length=MAXIMUM_NAME_LENGTH, description="The app's name, in a few words.")
    description: str = Field(
        max_length=MAXIMUM_DESCRIPTION_LENGTH,
        description="What the app does and for whom, in one or two plain sentences.",
    )


class WriteDesignArguments(ToolArguments):
    """The new design document."""

    content: str = Field(
        min_length=1, max_length=MAXIMUM_FILE_LENGTH, description="The whole document, as GitHub flavored markdown."
    )


class EditDesignArguments(TextArguments):
    """The passage to replace, and what replaces it."""

    oldText: str = Field(
        min_length=1,
        description="The text to replace, exactly as the document has it, long enough to occur only once.",
    )
    newText: str = Field(max_length=MAXIMUM_FILE_LENGTH, description="The text to put in its place, or empty.")


class NewRecord(ToolArguments):
    """A requirement, a decision or a note."""

    kind: Literal["requirement", "decision", "note"] = Field(
        description=(
            "requirement: something that the app must do or respect. decision: a choice between alternatives. note: "
            "something that you worked out yourself, and that would cost you or the person time to work out again."
        )
    )
    text: str = Field(
        min_length=1,
        max_length=MAXIMUM_TEXT_LENGTH,
        description="What is required, was decided, or is to be remembered, so that it makes sense on its own.",
    )
    reason: str = Field(
        default="",
        max_length=MAXIMUM_REASON_LENGTH,
        description="Why, in the person's own terms, and for a decision what the alternatives were.",
    )


class RecordArguments(ToolArguments):
    """The requirements, decisions and notes to record."""

    records: list[NewRecord] = Field(
        min_length=1,
        max_length=MAXIMUM_NEW_RECORDS,
        description="Every requirement and decision of the person's last message, and your notes, in one call.",
    )


class WithdrawArguments(ToolArguments):
    """The requirement, decision or note to withdraw."""

    key: str = Field(description="The key of the requirement, decision or note, e.g. 3f2a91bc.")
    reason: str = Field(max_length=MAXIMUM_REASON_LENGTH, description="Why it no longer holds.")


class SearchHistoryArguments(ToolArguments):
    """What to search the conversation for."""

    query: str = Field(min_length=2, max_length=200, description="A few words that the message holds.")


class ListAppsArguments(ToolArguments):
    """Nothing: the tool lists every app of the person's."""


class OpenSkillArguments(ToolArguments):
    """The skill to open."""

    name: str = Field(description="The skill's name, e.g. smarter-app-architecture.")


class SearchReferencesArguments(ToolArguments):
    """What to look for in Smarter's own files."""

    query: str = Field(min_length=2, max_length=200, description="A few words, e.g. FileStore write access.")
    folder: str = Field(
        default="",
        description="Search only this folder, e.g. docs/source/smarter-resources, skills, smarter/smarter/apps, or "
        "smarter_types. Leave it out to search them all.",
    )


class ReadReferenceArguments(ToolArguments):
    """One of Smarter's own files, or a folder of them."""

    path: str = Field(description="Its path in Smarter's repository, e.g. docs/source/adr/054-app-storage.rst.")
    startLine: int = Field(default=1, ge=1, description="The first line to read, for a file that is read in parts.")


class ExampleManifestsArguments(ToolArguments):
    """The kinds whose examples to read."""

    kinds: list[str] = Field(
        min_length=1,
        max_length=30,
        description="Every kind that you are about to write, together, e.g. Database, SqlPlugin and LLMClient.",
    )


class PathArguments(ToolArguments):
    """
    The base class of the argument models of tools that operate on a project file.

    No tool uses :class:`PathArguments` itself. :class:`ReadFileArguments`, :class:`DeleteManifestArguments` and
    :class:`KeepVersionArguments` inherit ``path``, so the LLM reads the same description of the field in each. Pydantic
    does not add the docstring of a base class to the JSON Schema of a subclass, so the LLM does not receive this
    docstring.
    """

    path: str = Field(description="The file's path in the project, e.g. src/frontoffice/README.md.")


class ReadFileArguments(PathArguments):
    """The file to read."""


class DeleteManifestArguments(PathArguments):
    """The manifest to delete."""


class WriteManifestArguments(TextArguments):
    """The manifest to write."""

    path: str = Field(description=MANIFEST_PATH_DESCRIPTION)
    content: str = Field(
        min_length=1, max_length=MAXIMUM_FILE_LENGTH, description="The whole manifest, as YAML, with a comment on top."
    )


class EditManifestArguments(TextArguments):
    """The passage of a manifest to replace, and what replaces it."""

    path: str = Field(description=MANIFEST_PATH_DESCRIPTION)
    oldText: str = Field(
        min_length=1,
        description="The text to replace, exactly as the manifest has it, long enough to occur only once.",
    )
    newText: str = Field(max_length=MAXIMUM_FILE_LENGTH, description="The text to put in its place, or empty.")


class RequestSecretArguments(ToolArguments):
    """The Secret that the app needs."""

    name: str = Field(
        max_length=MAXIMUM_SECRET_NAME_LENGTH,
        pattern=SNAKE_CASE.pattern,
        description="The Secret's name, in snake_case, by which the manifests refer to it, e.g. clinic_db_password.",
    )
    description: str = Field(
        min_length=1,
        max_length=MAXIMUM_SECRET_DESCRIPTION_LENGTH,
        description="What it is for and where the person finds it, in their own words. Never the value.",
    )


class ApplyArguments(ToolArguments):
    """What to apply to the platform.

    The person reads all of it before they decide.
    """

    summary: str = Field(
        min_length=1,
        max_length=500,
        description="What this makes or changes on the platform, in one or two plain sentences for the person.",
    )
    manifests: list[str] = Field(
        min_length=1, max_length=MAXIMUM_APPLIED, description="The paths of the manifests to apply, in any order."
    )
    replaces: list[str] = Field(
        default_factory=list,
        max_length=MAXIMUM_APPLIED,
        description="The names of resources that the person has already, which this app didn't make, and which these "
        "manifests replace. Leave it empty, unless the person said that they want them replaced.",
    )


class DatabaseStatusArguments(ToolArguments):
    """The database to look at."""

    database: str = Field(description="The Database's name, as its manifest has it.")


class StartTeamArguments(ToolArguments):
    """What the team is to do."""

    objective: str = Field(
        min_length=1,
        max_length=8_000,
        description="What the team is to build or change, which parts of the app it covers, what is settled that the "
        "design doesn't say yet, and how it will know that it is done.",
    )


class AnswerTeamArguments(ToolArguments):
    """The answer to the team's question."""

    answer: str = Field(min_length=1, max_length=8_000, description="What the person decided, and why if they said.")


class CancelTeamArguments(ToolArguments):
    """Nothing: a project has one run at a time."""


class RunDatabaseScriptArguments(TextArguments):
    """The script to run in the app's database.

    The person reads all of it before they decide.
    """

    purpose: str = Field(
        min_length=1,
        max_length=500,
        description="What the script does to their data, in one or two plain sentences for the person. Say so if it "
        "deletes anything.",
    )
    database: str = Field(description="The Database's name, as its manifest has it.")
    name: str = Field(
        min_length=1, max_length=80, description="What the script does, in a few words, e.g. create appointments."
    )
    sql: str = Field(
        min_length=1,
        max_length=MAXIMUM_FILE_LENGTH,
        description="The whole script: MariaDB statements, separated by semicolons, with a comment on what each does.",
    )
    number: Optional[int] = Field(
        default=None,
        ge=1,
        description="The number of a script that failed, to run this one in its place. Leave it out for a new script.",
    )


class RunCommandArguments(ToolArguments):
    """The command to run on the person's computer.

    The person reads all of it before they decide.
    """

    command: str = Field(
        min_length=1,
        max_length=MAXIMUM_COMMAND_LENGTH,
        description="One command for bash, e.g. git status. Run several one by one, rather than joined.",
    )
    purpose: str = Field(
        min_length=1, max_length=300, description="What it does and why, in one plain sentence for the person."
    )


class KeepVersionArguments(PathArguments):
    """Which version of a file that changed on both sides to keep."""

    keep: Literal["folder", "platform"] = Field(
        description="folder: the version in the person's folder. platform: the version that you have here."
    )


TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    DESCRIBE: (
        DescribeArguments,
        "Names the app and says what it does. Call it once you have learned what the person is building, and again "
        "when that changes.",
    ),
    WRITE_DESIGN: (
        WriteDesignArguments,
        f"Writes {DESIGN_PATH} from the start, replacing all of it. The person sees it beside this chat at once. Use "
        f"it for the first version, or to reorganize the document. For any smaller change use {EDIT_DESIGN}.",
    ),
    EDIT_DESIGN: (
        EditDesignArguments,
        f"Replaces one passage of {DESIGN_PATH}. The person sees the change beside this chat at once.",
    ),
    RECORD: (
        RecordArguments,
        "Records requirements, decisions and your own notes, which you will read in every later prompt of this project. "
        "Record a requirement or a decision as soon as the person states or confirms it, and a note as soon as you have "
        "worked something out, all of them in one call.",
    ),
    WITHDRAW: (
        WithdrawArguments,
        "Withdraws a requirement, a decision or a note that no longer holds or is of no more use. To change one, "
        "withdraw it and record the new one.",
    ),
    SEARCH_HISTORY: (
        SearchHistoryArguments,
        "Searches this project's whole conversation, from its first message, for the person's own words. Use it "
        "before you ask about something that they may have told you already.",
    ),
    LIST_APPS: (
        ListAppsArguments,
        "Lists all of the person's apps, the one that they worked on last first, with what each does, when they last "
        "worked on it, and its url. Use it when they mean another app than this conversation's.",
    ),
    OPEN_SKILL: (
        OpenSkillArguments,
        "Opens one of the project's skills, which say how to do a kind of work well. Open the skill before the work that "
        "it is about, and follow it.",
    ),
    READ_FILE: (ReadFileArguments, "Reads one of the project's files, e.g. a manifest before you change it."),
    SEARCH_REFERENCES: (
        SearchReferencesArguments,
        "Searches Smarter's own skills, ADRs, documentation and source code, of the version that runs here. Prefer it to "
        "any other source about Smarter.",
    ),
    READ_REFERENCE: (
        ReadReferenceArguments,
        "Reads one of Smarter's own skills, ADRs, pages of documentation or source files, or lists a folder of them.",
    ),
    EXAMPLE_MANIFESTS: (
        ExampleManifestsArguments,
        "Returns a complete example manifest of each kind, which Smarter's own code writes: it is valid on this platform, "
        "and its values show what a good one looks like. Start each manifest that you write from its kind's example.",
    ),
    WRITE_MANIFEST: (
        WriteManifestArguments,
        "Writes a manifest from the start, replacing any that the path has, and checks it as the platform would. The "
        "person sees it beside this chat at once. Nothing changes on the platform until it is applied. First open the "
        "skill for its kind, and get the kind's example. Its schema has every other field.",
    ),
    EDIT_MANIFEST: (EditManifestArguments, "Replaces one passage of a manifest, and checks the manifest."),
    DELETE_MANIFEST: (
        DeleteManifestArguments,
        "Deletes a manifest from the project. A resource that it already made stays on the platform, until the person "
        "deletes it in the web console.",
    ),
    REQUEST_SECRET: (
        RequestSecretArguments,
        "Shows the person a form, beside this chat, for the value of a password or a key that the app needs. The value "
        "goes to Smarter, encrypted, and never to you. The manifests then name the Secret.",
    ),
    APPLY: (
        ApplyArguments,
        "Applies manifests to the platform, as the person, in the order of their dependencies. Smarter asks the person "
        "to allow it first, so don't ask them yourself. Every Secret that the manifests name must be saved before.",
    ),
    RUN_DATABASE_SCRIPT: (
        RunDatabaseScriptArguments,
        "Runs an SQL script in the app's own database: it creates or changes tables, or loads or corrects data. Apply the "
        "Database's manifest first. Smarter shows the person the script and asks them to allow it, so don't ask them "
        "yourself. It backs the database up, runs the script once, and keeps it in the app's repository. A script that ran "
        "can't be changed: write a new one. If one fails, MariaDB keeps the tables that it had already created or "
        "changed, so use IF NOT EXISTS and IF EXISTS.",
    ),
    DATABASE_STATUS: (
        DatabaseStatusArguments,
        "Says whether one of the app's databases is ready, the name of the SqlConnection that its SqlPlugins use, how full "
        "it is, and what became of each script.",
    ),
    START_TEAM: (
        StartTeamArguments,
        "Starts your team on this app, in the background: a planner, writers, a researcher and a reviewer, who work from "
        "docs/Design.md and write the app's manifests. Up to three of them work at once. You go on talking to the person "
        "meanwhile, and are told when the team is done or needs an answer. It is for a whole app or a large change.",
    ),
    ANSWER_TEAM: (AnswerTeamArguments, "Answers the question that your team waits for, so that it goes on."),
    CANCEL_TEAM: (
        CancelTeamArguments,
        "Cancels your team's run. What it has written stays. Call it only if the person asks you to stop, or if what "
        "they want has changed so much that the work is of no use.",
    ),
}
"""The argument model and the description of each tool that is always available, keyed by function name."""

FOLDER_TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    RUN_COMMAND: (
        RunCommandArguments,
        "Runs a command in the person's folder, on their own computer, and returns what it printed. Smarter asks the "
        "person first whenever their rules say so, so don't ask them yourself. A command that their rules deny never "
        "runs: give it to the person to run, if it is needed at all. Files of the app are written with your other tools.",
    ),
    KEEP_VERSION: (
        KeepVersionArguments,
        "Settles a file that changed both here and in the person's folder, by keeping one version and replacing the "
        "other. Call it only once the person has said which one to keep.",
    ),
}
"""The additional tools that are available while a folder is connected, in the same format as :data:`TOOLS`."""

ALL_TOOLS = {**TOOLS, **FOLDER_TOOLS}
"""All of App Builder's tools, whether or not a folder is connected."""


def display_names() -> dict[str, str]:
    """
    Return the progress message to display while each tool runs, keyed by the tool's function name.

    This is a function rather than a constant so that the messages are translated into the language of the current
    request.

    :returns: The localized messages.
    """
    return {
        DESCRIBE: gettext("Naming the app"),
        WRITE_DESIGN: gettext("Writing the design document"),
        EDIT_DESIGN: gettext("Updating the design document"),
        RECORD: gettext("Recording requirements, decisions and notes"),
        WITHDRAW: gettext("Withdrawing a requirement, decision or note"),
        SEARCH_HISTORY: gettext("Searching this conversation"),
        LIST_APPS: gettext("Looking through your apps"),
        OPEN_SKILL: gettext("Reading how to do this well"),
        READ_FILE: gettext("Reading a file"),
        EXAMPLE_MANIFESTS: gettext("Reading example manifests"),
        SEARCH_REFERENCES: gettext("Searching Smarter's documentation"),
        READ_REFERENCE: gettext("Reading Smarter's documentation"),
        WRITE_MANIFEST: gettext("Writing a manifest"),
        EDIT_MANIFEST: gettext("Changing a manifest"),
        DELETE_MANIFEST: gettext("Deleting a manifest"),
        REQUEST_SECRET: gettext("Asking for a password or a key"),
        APPLY: gettext("Applying the app to the platform"),
        RUN_COMMAND: gettext("Running a command on your computer"),
        KEEP_VERSION: gettext("Keeping one version of a file"),
        RUN_DATABASE_SCRIPT: gettext("Changing the app's database"),
        DATABASE_STATUS: gettext("Looking at the app's database"),
        START_TEAM: gettext("Starting the team"),
        ANSWER_TEAM: gettext("Answering the team"),
        CANCEL_TEAM: gettext("Stopping the team"),
    }
