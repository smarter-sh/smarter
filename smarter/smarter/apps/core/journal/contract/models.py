"""
The JSON of a journaled response and of a journal entry, as Pydantic models.

A program that calls Smarter has to know three things about any response: whether it succeeded, what went wrong if it
didn't, and which record to quote when someone asks for help. Every journaled response has them in the same place,
whichever command or kind of resource it is about. These models define that place.

**What it provides**

- **Every response**: :class:`SAMJournalApiEnvelope` is the ``api`` and ``metadata`` that Smarter adds to the view's own
  data, and :class:`SAMJournalApiMetadata` names the command, the thing and the journal entry's key.
- **A response that failed**: :class:`SAMJournalApiErrorResponse` and its :class:`SAMJournalApiErrorBody`.
- **Either of them**, for a client that validates what it receives: :class:`SAMJournalApiResponse`.
- **The journal's REST API**: :class:`SAMJournalApiPage` is a page of :class:`SAMJournalApiEntrySummary`, and
  :class:`SAMJournalApiEntry` is one entry with its documents.
- **A stored entry**: :class:`SAMJournalApiOrmModel` has the fields of a
  :class:`~smarter.apps.core.journal.models.SAMJournal` row.

**How it works**

:mod:`smarter.apps.core.journal.http` builds each response with the models, and
:mod:`smarter.apps.core.journal.api.v1.views` each answer of the REST API. Two schemas are generated from them:
``journal-contract.schema.json``, from :data:`CONTRACT_MODELS`, and the API's OpenAPI document, which includes
:data:`JOURNAL_API_MODELS`.

**Rules**

- Adding a field is compatible. Removing or renaming one breaks existing clients.
- The models of responses allow extra fields, because each view adds its own data beside them. The models of entries
  forbid them.
- The things and the commands that Smarter records today are written out as ``Literal`` types. A test fails if they differ
  from the enumerations of :mod:`smarter.apps.core.journal.enum`. A stored entry may have another text, e.g. the former
  name of a kind, because entries are never changed.
- The docstrings of the classes are published in the schemas, so they are written for the developers of clients.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Literal, Optional, Union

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
    "AuthToken",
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
    "LLMHost",
    "LLMHostCompute",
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
    "StaticPlugin",
    "User",
    "Vectorsearch",
    "Vectorstore",
    "WebsearchPlugin",
]
"""The things that Smarter records in a journal entry today.

They are the members of :class:`smarter.apps.core.journal.enum.SmarterJournalThings`.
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
"""The commands that Smarter records in a journal entry today.

They are the members of :class:`smarter.apps.core.journal.enum.SmarterJournalCliCommands`.
"""

SAMJournalApiEntryThing = Union[SAMJournalApiThing, str]
"""The ``thing`` of a stored journal entry: one of today's, or any other text.

An entry is never changed, so it can have the name of a kind that has since been renamed. It is blank for a command that
concerns no kind of resource, e.g. ``smarter version``. The journal must return such an entry too.
"""

SAMJournalApiEntryCommand = Union[SAMJournalApiCommand, str]
"""The ``command`` of a stored journal entry: one of today's, or any other text.

It is blank for a response that names no command. See :data:`SAMJournalApiEntryThing`.
"""


class SAMJournalApiModel(BaseModel):
    """
    The common behavior of the models of a response: a field that the model doesn't define is accepted and kept.

    A journaled response contains the fields of the contract, and beside them whatever the command itself returns, such
    as the manifest of a resource. A client that validates a response with one of these models therefore finds every
    field of the response in the result, and continues to work when a later version of Smarter adds one.
    """

    model_config = ConfigDict(extra="allow")


# ------------------------------------------------------------------------------
# journaled responses
# ------------------------------------------------------------------------------


class SAMJournalApiMetadata(SAMJournalApiModel):
    """
    What a journaled response is about, and where its record is: the ``metadata`` of the response.

    For example, the response to ``smarter describe guardrail no_medical_advice`` contains::

        {"command": "describe", "thing": "Guardrail", "key": "4f1c...e9a2"}

    Keep the ``key``. An administrator can find the exact request and response with it, at ``/api/v1/journal/<key>/``.
    The record is saved shortly after the response is sent, so it may take a moment to appear.

    **Fields**

    - ``command``: what was done, e.g. ``apply`` or ``prompt``.
    - ``thing``: the kind of resource, e.g. ``Guardrail``.
    - ``key``: 64 hexadecimal characters. It is absent while the platform's journal is off, or if the request could not
      be recorded.

    ``command`` and ``thing`` can be the text ``None``, for a response that concerns no command or no kind of resource,
    such as that of ``smarter version``.
    """

    command: str = Field(..., description="The journal's command, e.g. apply.")
    thing: str = Field(..., description="The journal's thing, e.g. Guardrail.")
    key: Optional[str] = Field(
        default=None,
        pattern=JOURNAL_KEY_PATTERN,
        description="The key of the response's journal entry. Absent while the journal is disabled, or if the entry could not be saved.",
    )


class SAMJournalApiEnvelope(SAMJournalApiModel):
    """
    The two fields that Smarter adds to a journaled response: the version of the API, and what the response is about.

    The rest of the response depends on the command. For example, the response to ``smarter describe`` has the
    resource's manifest in ``data``, beside::

        {"api": "smarter.sh/v1", "metadata": {"command": "describe", "thing": "Guardrail", "key": "4f1c...e9a2"}}

    A client can read these two fields without knowing which command was sent. A response whose body is a JSON list has
    neither, because a list can't contain them.

    **Fields**

    - ``api``: the version of the API, e.g. ``smarter.sh/v1``.
    - ``metadata``: the command, the kind of resource, and the key of the record in the Smarter Journal.
    """

    api: str = Field(default=SmarterApiVersions.V1, description='The api version, e.g. "smarter.sh/v1".')
    metadata: SAMJournalApiMetadata = Field(..., description="The journal's command and thing, and its entry's key.")

    @classmethod
    def build(cls, command: object, thing: object) -> "SAMJournalApiEnvelope":
        """
        Create the envelope of a response that has no journal key yet.

        :param command: The command that the view passed: a ``SmarterJournalCliCommands``, a string, or None, which
            becomes ``"None"``.
        :param thing: The thing that the view passed: a ``SmarterJournalThings``, a string, or None, which becomes
            ``"None"``.
        :returns: The envelope.
        """
        return cls(metadata=SAMJournalApiMetadata(command=str(command), thing=str(thing)))

    def dump(self) -> dict[str, JsonValue]:
        """
        Return the envelope as the keys that are added to a response: ``api`` and ``metadata``.

        :returns: The keys and their values, as JSON. The metadata has no ``key`` while it is None.
        """
        return self.model_dump(mode="json", exclude_none=True)


class SAMJournalApiErrorBody(SAMJournalApiModel):
    """
    Why a request failed: the ``error`` of a journaled response.

    Every error of the command-line API, and of the other APIs that are journaled, has this form, so one function of a
    client can display all of them. Show ``description`` to the user, and decide with ``status`` whether to send the
    request again.

    **Fields**

    - ``errorClass``: the type of the error, e.g. ``SAMBrokerNotFoundError``.
    - ``description``: an explanation for a person, or null.
    - ``status``: the HTTP status of the response, e.g. 404.
    - ``args``: what the error was about, normally the URL of the request, e.g.
      ``url=https://example.com/api/v1/cli/apply/``.
    - ``cause``: the error that led to this one, with its type, or ``Python Exception`` if there was none.
    - ``context``, ``thing`` and ``command``: what the request was for. ``context`` combines the other two in one text,
      e.g. ``thing=Guardrail, command=describe``.
    - ``stacktrace``: where in Smarter's code the error happened, which helps when reporting a bug. It is absent from
      the responses that a web browser may receive.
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
    The body of a journaled response to a request that failed.

    A client recognizes a failure by the ``error`` key, or by the HTTP status of the response, which is the same as
    ``error.status``. The response also has the ``api`` and ``metadata`` of every journaled response
    (``SAMJournalApiEnvelope``). An administrator can find the failed request with ``metadata.key``.

    **Fields**

    - ``error``: what went wrong.
    """

    error: SAMJournalApiErrorBody

    def dump(self, include_stack_trace: bool = True) -> dict[str, JsonValue]:
        """
        Return the error response as JSON.

        :param include_stack_trace: Whether the error includes its ``stacktrace``.
        :returns: The ``error`` key and its value.
        """
        exclude = None if include_stack_trace else {"error": {"stacktrace"}}
        return self.model_dump(mode="json", exclude=exclude)

    def with_note(self, note: Optional[str]) -> "SAMJournalApiErrorResponse":
        """
        Return a copy of the error response, whose description begins with a note for the client.

        The note is for the person who reads the response, e.g. where to report a bug. The original remains unchanged,
        because it is logged, and the note is useless in the log: Grafana Alloy would redact its email address as
        personal data.

        :param note: The note, or None for a copy without one.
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
    """
    Any journaled response, whether the request succeeded or failed.

    Validate a response with it if you don't know yet how the request ended. Then check ``error``: it is null or absent
    if the request succeeded. The command's own result, such as ``data`` or ``message``, is among the additional fields.

    **Fields**

    - ``api`` and ``metadata``: the version of the API, and what the response is about.
    - ``error``: the reason for a failure, or null.
    """

    error: Optional[SAMJournalApiErrorBody] = Field(None, description="The error of an error response.")


# ------------------------------------------------------------------------------
# journal entries
# ------------------------------------------------------------------------------


class SAMJournalApiOrmModel(BaseModel):
    """
    One record of the Smarter Journal exactly as the platform stores it, with snake_case names.

    The Smarter Journal is the platform's audit log. Each record is one request to the API: who sent it, what it asked
    for, what the platform answered, and how long that took. The journal's REST API returns ``SAMJournalApiEntry``
    instead, whose names are in camelCase, and whose ``user`` is a username rather than an id.

    **Fields**

    - ``key``: the record's id, which the client received in the ``metadata`` of the response.
    - ``created_at``: when the response was made.
    - ``user``: the id of the user who made the request, or null for an anonymous request.
    - ``command`` and ``thing``: the verb and the noun of the request, e.g. ``apply`` and ``Guardrail``.
    - ``request`` and ``response``: the request with its credentials redacted, and the JSON body of the response.
    - ``status_code``: the HTTP status of the response.
    - ``resource_locator``: identifies the resource to which the request was sent, e.g. ``llmclient-rc2x``, or empty.
    - ``api_key_locator``: identifies the Smarter API key that authenticated the request. It is empty for a user who was
      signed in to the web console.
    - ``duration_ms``: how long the request took, in milliseconds, or null if it isn't known.
    """

    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., pattern=JOURNAL_KEY_PATTERN, description="SAMJournal.key, the entry's primary key.")
    created_at: Optional[datetime] = Field(None, description="SAMJournal.created_at.")
    user: Optional[int] = Field(None, description="SAMJournal.user: the user's id, or null for an anonymous request.")
    thing: SAMJournalApiEntryThing = Field(
        ..., description="SAMJournal.thing. Blank if the request concerned no kind of resource."
    )
    command: SAMJournalApiEntryCommand = Field(
        ..., description="SAMJournal.command. Blank if the response named no command."
    )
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
        Create the model from a row of the journal.

        :param journal: The journal entry.
        :returns: The model.
        :raises pydantic.ValidationError: If a value of the entry is not valid, e.g. its key.
        """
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
    One line of the journal's list: who made a request, when, what it was, and how it ended.

    ``GET /api/v1/journal/`` returns a page of these. They omit the request and the response, which can be large. To
    read them, request the entry by its ``key``, at ``/api/v1/journal/<key>/``, which returns a ``SAMJournalApiEntry``.

    **Fields**, whose names are in camelCase in the JSON:

    - ``key``: the entry's id.
    - ``createdAt``: when the response was made.
    - ``user``: the username of the person who made the request, or whose API key did. It is null for an anonymous
      request.
    - ``command`` and ``thing``: the verb and the noun of the request, e.g. ``apply`` and ``Guardrail``.
    - ``statusCode``: the HTTP status of the response. 400 or more means that the request failed.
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
    thing: SAMJournalApiEntryThing = Field(
        ..., description="SAMJournal.thing. Blank if the request concerned no kind of resource."
    )
    command: SAMJournalApiEntryCommand = Field(
        ..., description="SAMJournal.command. Blank if the response named no command."
    )
    status_code: int = Field(..., ge=0, le=65535, description="SAMJournal.status_code: the http status.")

    @classmethod
    def summary_fields(cls, journal: "SAMJournal") -> SmarterDictType:
        """
        Return the fields that a summary and a complete entry have in common.

        :param journal: The journal entry. Fetch its ``user`` in the same query, to avoid another one.
        :returns: The fields, by their snake_case names.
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
        Create the summary of a journal entry.

        :param journal: The journal entry. Fetch its ``user`` in the same query, to avoid another one.
        :returns: The summary.
        :raises pydantic.ValidationError: If a value of the entry is not valid, e.g. its key.
        """
        return cls(**cls.summary_fields(journal))


class SAMJournalApiEntry(SAMJournalApiEntrySummary):
    """
    The complete record of one request: who made it, exactly what was sent, and exactly what was answered.

    ``GET /api/v1/journal/<key>/`` returns it, to superusers only. It has the fields of ``SAMJournalApiEntrySummary``,
    and the two documents:

    - ``request``: the HTTP request, with its URL, its method, some of its headers and its body. Passwords, tokens and
      other credentials in the body are replaced with asterisks, and the headers never include the caller's cookies or
      API key. A body that is larger than 1 MB is replaced with its size.
    - ``response``: the JSON body of the response.

    The documents contain what people wrote, and what an LLM answered. Handle them as private data.
    """

    request: SAMJournalApiJson = Field(..., description="SAMJournal.request: the serialized http request.")
    response: SAMJournalApiJson = Field(..., description="SAMJournal.response: the response's JSON body.")

    @classmethod
    def from_model(cls, journal: "SAMJournal") -> "SAMJournalApiEntry":
        """
        Create the complete record of a journal entry, with its documents.

        :param journal: The journal entry. Fetch its ``user`` in the same query, to avoid another one.
        :returns: The record.
        :raises pydantic.ValidationError: If a value of the entry is not valid, e.g. its key.
        """
        return cls(**cls.summary_fields(journal), request=journal.request, response=journal.response)


class SAMJournalApiPage(BaseModel):
    """
    One page of the journal's list of requests, and what a client needs to request the others.

    ``GET /api/v1/journal/`` returns it. Without parameters, it is the first page, with the 25 newest entries.

    **Fields**

    - ``objects``: the entries of the page, without their documents. The newest is first, unless the request chose
      another order.
    - ``pagination``: the number of the page, the number of pages and entries in total, the search and the order that
      were applied, and the columns by which the list can be sorted.
    """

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
    "SAMJournalApiEntryCommand",
    "SAMJournalApiEntrySummary",
    "SAMJournalApiEntryThing",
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
