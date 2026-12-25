"""
Pydantic models of the Smarter Journal api contract.

They describe the envelope that :class:`smarter.apps.core.journal.http.SmarterJournaledJsonResponse`
adds to every journaled response, the error body of
:class:`smarter.apps.core.journal.http.SmarterJournaledJsonErrorResponse`, and a journal entry, a
:class:`smarter.apps.core.journal.models.SAMJournal` row.

These models are the contract's single source of truth:

- the journaled responses are built from them, by :mod:`smarter.apps.core.journal.http`,
- the JSON Schema in ``journal-contract.schema.json`` is generated from them (``manage.py
  export_journal_contract_schema``), for the clients that read journaled responses, such as the
  ``smarter`` cli.

The envelope and the error body allow extra fields, because each view adds its own data beside
them. The model of a journal entry (:class:`SAMJournalApiOrmModel`) has exactly the row's fields.
Adding a field is backward compatible. Removing or renaming one that is declared here is not.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from pydantic.alias_generators import to_camel

from smarter.apps.core.platform.pagination import ListViewPagination
from smarter.common.api import SmarterApiVersions
from smarter.lib.typing import SmarterDictType

from .const import JOURNAL_KEY_PATTERN

if TYPE_CHECKING:
    from smarter.apps.core.journal.models import SAMJournal


SAMJournalApiJson = JsonValue
"""A value that is stored, and returned, as arbitrary JSON, e.g. a journal entry's request and response documents."""

SAMJournalApiThing = Literal[
    "Account",
    "ApiConnection",
    "ApiPlugin",
    "SmarterAuthToken",
    "Budget",
    "Catalog",
    "CustomDomain",
    "Database",
    "FileLibraryPlugin",
    "FileStore",
    "Guardrail",
    "ImageSearchPlugin",
    "Interview",
    "LLMClient",
    "MCPClient",
    "Orchestrator",
    "Prompt",
    "ChatConfig",
    "Proxy",
    "Provider",
    "Secret",
    "SkillPlugin",
    "SqlConnection",
    "SqlPlugin",
    "Plugin",
    "User",
    "Vectorsearch",
    "Vectorstore",
    "WebsearchPlugin",
]
"""A journal entry's ``thing``: the choices of ``SAMJournal.thing``.

See :meth:`smarter.apps.core.journal.enum.SmarterJournalThings.choices`.
"""

SAMJournalApiCommand = Literal[
    "apply",
    "prompt",
    "chat_config",
    "delete",
    "deploy",
    "describe",
    "get",
    "journal",
    "logs",
    "example_manifest",
    "status",
    "json_schema",
    "version",
    "undeploy",
    "validate",
    "whoami",
    "resources",
    "documents",
    "passthrough",
    "approve",
    "reject",
    "feedback",
]
"""A journal entry's ``command``: the choices of ``SAMJournal.command``.

See :meth:`smarter.apps.core.journal.enum.SmarterJournalCliCommands.choices`.
"""


class SAMJournalApiModel(BaseModel):
    """Base class of the contract's models of responses, which allow extra fields."""

    model_config = ConfigDict(extra="allow")


# ------------------------------------------------------------------------------
# journaled responses
# ------------------------------------------------------------------------------


class SAMJournalApiMetadata(SAMJournalApiModel):
    """
    The ``metadata`` of a journaled response: its command and thing, and, when the journal is enabled, the key of its journal entry.

    ``command`` and ``thing`` are the strings of the values that the view passed, which may be
    ``"None"`` when it passed none, so they are not limited to the journal's choices.
    """

    command: str = Field(..., description="The journal's command, e.g. apply.")
    thing: str = Field(..., description="The journal's thing, e.g. Guardrail.")
    key: Optional[str] = Field(
        default=None,
        pattern=JOURNAL_KEY_PATTERN,
        description="The key of the response's journal entry. Absent while the journal is disabled, or if the entry could not be saved.",
    )


class SAMJournalApiEnvelope(SAMJournalApiModel):
    """The fields that every journaled response adds beside the view's own data."""

    api: str = Field(default=SmarterApiVersions.V1, description='The api version, e.g. "smarter.sh/v1".')
    metadata: SAMJournalApiMetadata = Field(..., description="The journal's command and thing, and its entry's key.")

    @classmethod
    def build(cls, command: object, thing: object) -> "SAMJournalApiEnvelope":
        """
        The envelope of a response, without a journal key.

        :param command: The command that the view passed, e.g. a ``SmarterJournalCliCommands``, a string, or None.
        :param thing: The thing that the view passed, e.g. a ``SmarterJournalThings``, a string, or None.
        :returns: The envelope.
        """
        return cls(metadata=SAMJournalApiMetadata(command=str(command), thing=str(thing)))

    def dump(self) -> dict[str, JsonValue]:
        """
        The envelope as the JSON keys that a journaled response adds: ``api`` and ``metadata``.

        The metadata's ``key`` is left out until the journal entry is saved.

        :returns: The envelope's keys.
        """
        return self.model_dump(mode="json", exclude_none=True)


class SAMJournalApiErrorBody(SAMJournalApiModel):
    """
    The ``error`` of a journaled error response: the same shape for every error of the cli and the other journaled apis.

    The field names are the values of :class:`smarter.apps.core.journal.enum.SmarterJournalApiResponseErrorKeys`.
    """

    errorClass: str = Field(..., description="The name of the exception's class, e.g. SAMBrokerNotFoundError.")
    stacktrace: Optional[str] = Field(
        None, description="The stack trace. Left out of the responses that a browser may receive."
    )
    description: Optional[str] = Field(None, description="A human-readable description of the error.")
    status: int = Field(..., description="The http status.")
    args: SAMJournalApiJson = Field(..., description="The exception's arguments, or the request's url.")
    cause: str = Field(..., description="The exception's cause, e.g. 'ValueError: ...', or 'Python Exception'.")
    context: str = Field(..., description="The exception's context, or the response's thing and command.")
    thing: str = Field(..., description="The journal's thing, e.g. Guardrail.")
    command: str = Field(..., description="The journal's command, e.g. describe.")


class SAMJournalApiErrorResponse(SAMJournalApiModel):
    """
    The body of a journaled error response.

    :class:`SAMJournalApiEnvelope`'s ``api`` and ``metadata`` are added beside ``error``.
    """

    error: SAMJournalApiErrorBody

    def dump(self, include_stack_trace: bool = True) -> dict[str, JsonValue]:
        """
        The error response's JSON.

        :param include_stack_trace: Whether the error includes its ``stacktrace``.
        :returns: The response's ``error`` key.
        """
        exclude = None if include_stack_trace else {"error": {"stacktrace"}}
        return self.model_dump(mode="json", exclude=exclude)

    def with_note(self, note: Optional[str]) -> "SAMJournalApiErrorResponse":
        """
        A copy of the error response whose description starts with a note for the client.

        The note is meant for the person who reads the response, e.g. where to report a bug, and is
        left out of the log, where it adds nothing and where Grafana Alloy redacts its email address
        as personal data.

        :param note: The note, or None for an unchanged copy.
        :returns: The copy.
        """
        if not note:
            return self.model_copy(deep=True)
        description = note
        if self.error.description:
            description = f"{note} {self.error.description}"
        error = self.error.model_copy(update={"description": description})
        return self.model_copy(update={"error": error})


class SAMJournalApiResponse(SAMJournalApiEnvelope):
    """A journaled response: the envelope, beside the view's own data, e.g. ``data`` or ``error``."""

    error: Optional[SAMJournalApiErrorBody] = Field(None, description="The error of an error response.")


# ------------------------------------------------------------------------------
# journal entries
# ------------------------------------------------------------------------------


class SAMJournalApiOrmModel(BaseModel):
    """
    A journal entry: a :class:`smarter.apps.core.journal.models.SAMJournal` row.

    Its fields are exactly the row's fields, so extra fields are forbidden. It is built from the row by
    :meth:`from_model`.
    """

    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., pattern=JOURNAL_KEY_PATTERN, description="SAMJournal.key, the entry's primary key.")
    created_at: Optional[datetime] = Field(None, description="SAMJournal.created_at.")
    user: Optional[int] = Field(None, description="SAMJournal.user: the user's id, or null for an anonymous request.")
    thing: SAMJournalApiThing = Field(..., description="SAMJournal.thing.")
    command: SAMJournalApiCommand = Field(..., description="SAMJournal.command.")
    request: SAMJournalApiJson = Field(..., description="SAMJournal.request: the serialized http request.")
    response: SAMJournalApiJson = Field(..., description="SAMJournal.response: the response's JSON body.")
    status_code: int = Field(..., ge=0, le=65535, description="SAMJournal.status_code: the http status.")
    resource_locator: str = Field(
        default="",
        max_length=255,
        description="SAMJournal.resource_locator: the record locator of the resource that the request was sent to.",
    )
    api_key_locator: str = Field(
        default="",
        max_length=255,
        description="SAMJournal.api_key_locator: the record locator of the Smarter API key that authenticated it.",
    )
    duration_ms: Optional[int] = Field(
        default=None, ge=0, description="SAMJournal.duration_ms: how long the request took, or null if it isn't known."
    )

    @classmethod
    def from_model(cls, journal: "SAMJournal") -> "SAMJournalApiOrmModel":
        """
        The model of a journal entry.

        :param journal: The journal entry.
        :returns: Its model.
        """
        # model_validate(), not cls(...): a row's thing and command are strs, which Pydantic validates
        # against the Literals of their choices.
        fields: SmarterDictType = {
            "key": journal.key,
            "created_at": journal.created_at,
            "user": journal.user_id,
            "thing": journal.thing,
            "command": journal.command,
            "request": journal.request,
            "response": journal.response,
            "status_code": journal.status_code,
            "resource_locator": journal.resource_locator,
            "api_key_locator": journal.api_key_locator,
            "duration_ms": journal.duration_ms,
        }
        model = cls.model_validate(fields)
        return model


# ------------------------------------------------------------------------------
# the journal's REST api
# ------------------------------------------------------------------------------


class SAMJournalApiEntrySummary(BaseModel):
    """
    A journal entry, as the journal's list returns it: without its request and response documents.

    It is the output of :class:`smarter.apps.core.journal.serializers.SAMJournalMiniSerializer`, in
    camelCase. Unlike :class:`SAMJournalApiOrmModel`, its ``user`` is the username.
    """

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )

    key: str = Field(..., pattern=JOURNAL_KEY_PATTERN, description="SAMJournal.key, the entry's primary key.")
    created_at: Optional[datetime] = Field(None, description="SAMJournal.created_at.")
    user: Optional[str] = Field(None, description="The username of the caller, or null for an anonymous request.")
    thing: SAMJournalApiThing = Field(..., description="SAMJournal.thing.")
    command: SAMJournalApiCommand = Field(..., description="SAMJournal.command.")
    status_code: int = Field(..., ge=0, le=65535, description="SAMJournal.status_code: the http status.")

    @classmethod
    def summary_fields(cls, journal: "SAMJournal") -> SmarterDictType:
        """
        Return the fields of a journal entry that both of the REST api's models have.

        :param journal: The journal entry, whose ``user`` should be fetched with it.
        :returns: The fields, by name.
        """
        username = None
        user = journal.user
        if user is not None:
            username = user.username
        return {
            "key": journal.key,
            "created_at": journal.created_at,
            "user": username,
            "thing": journal.thing,
            "command": journal.command,
            "status_code": journal.status_code,
        }

    @classmethod
    def from_model(cls, journal: "SAMJournal") -> "SAMJournalApiEntrySummary":
        """
        The REST api's summary of a journal entry.

        :param journal: The journal entry, whose ``user`` should be fetched with it.
        :returns: Its model.
        """
        return cls(**cls.summary_fields(journal))


class SAMJournalApiEntry(SAMJournalApiEntrySummary):
    """
    A journal entry, as the journal's REST api returns it by its key: with its request and response documents.

    It is the output of :class:`smarter.apps.core.journal.serializers.SAMJournalSerializer`, in camelCase.
    The request document holds the request's url, an allowlist of its headers, and its body, with its
    credentials redacted: never the caller's cookies or api key. See
    :class:`~smarter.lib.django.http.serializers.HttpAnonymousRequestSerializer`.
    """

    request: SAMJournalApiJson = Field(..., description="SAMJournal.request: the serialized http request.")
    response: SAMJournalApiJson = Field(..., description="SAMJournal.response: the response's JSON body.")

    @classmethod
    def from_model(cls, journal: "SAMJournal") -> "SAMJournalApiEntry":
        """
        The REST api's model of a journal entry.

        :param journal: The journal entry, whose ``user`` should be fetched with it.
        :returns: Its model.
        """
        return cls(**cls.summary_fields(journal), request=journal.request, response=journal.response)


class SAMJournalApiPage(BaseModel):
    """One page of the journal's entries, newest first unless sorted, and a description of the page."""

    model_config = ConfigDict(extra="forbid")

    objects: list[SAMJournalApiEntrySummary] = Field(..., description="The page's entries.")
    pagination: ListViewPagination = Field(..., description="The page, and the list's search and order.")


JOURNAL_API_MODELS: tuple[type[BaseModel], ...] = (SAMJournalApiEntry, SAMJournalApiPage)
"""The models whose JSON Schemas the Smarter api's OpenAPI document includes."""


CONTRACT_MODELS: tuple[type[BaseModel], ...] = (
    SAMJournalApiEnvelope,
    SAMJournalApiErrorResponse,
    SAMJournalApiResponse,
    SAMJournalApiOrmModel,
)
"""The models whose JSON Schema is exported.

Their dependencies are exported with them.
"""

__all__ = [
    "CONTRACT_MODELS",
    "JOURNAL_API_MODELS",
    "SAMJournalApiCommand",
    "SAMJournalApiEntry",
    "SAMJournalApiEntrySummary",
    "SAMJournalApiEnvelope",
    "SAMJournalApiErrorBody",
    "SAMJournalApiErrorResponse",
    "SAMJournalApiJson",
    "SAMJournalApiMetadata",
    "SAMJournalApiModel",
    "SAMJournalApiOrmModel",
    "SAMJournalApiPage",
    "SAMJournalApiResponse",
    "SAMJournalApiThing",
]
