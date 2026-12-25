"""
Pydantic models of the Smarter Chat api contract.

They describe the requests and responses of the configuration and prompt apis, and the prompt's
progress events.

These models are the contract's single source of truth:

- version 2 responses are built from them, by :mod:`smarter.apps.backoffice.prompt.contract.builders`,
- version 1 responses, which are built as before for older clients, are validated against them by
  the tests,
- the JSON Schema in ``chat-contract.schema.json`` is generated from them (``manage.py
  export_chat_contract_schema``), and Smarter Chat generates its TypeScript types from that schema,
  and validates its test fixtures against it.

No field is a bare ``list[Any]`` or ``dict[str, Any]``: lists are of named models, and a value
that is stored as arbitrary JSON, e.g. a tool's result, is a :data:`PromptChatApiJson`, which is
exactly JSON. The models of Django ORM rows (:class:`PromptChatApiOrmModel`) and of the session's
history have exactly their fields. The LLMClient, the messages, the meta data and the completion
allow extra fields, which the LLM providers and the Console use, and which Smarter Chat displays as
is. Adding a field is backward compatible. Removing or renaming one that is declared here is not.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Discriminator, Field, JsonValue, Tag
from typing_extensions import deprecated

from .const import CHAT_CONTRACT_V2, PUBLIC_LLMCLIENT_FIELDS, PUBLIC_META_DATA_FIELDS

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.models import PluginMeta, PluginSelectorHistory
    from smarter.apps.backoffice.prompt.models import PromptPluginUsage, PromptToolCall
    from smarter.apps.frontoffice.llmclient.models import (
        LLMClientExtensions,
        LLMClientPlugin,
        LLMClientRequests,
    )

PromptChatApiJson = JsonValue
"""
A value that is stored, and returned, as arbitrary JSON: a string, number, boolean, null, or a.

list or object of them. It is used only where the value has no fixed shape, e.g. a tool's result.
"""

SESSION_KEY_PATTERN = r"^[a-fA-F0-9]{64}$"
"""The format of a chat session's key.

See ``SmarterValidator.VALID_SESSION_KEY``.
"""

PromptChatApiProgressEventType = Literal[
    "llm_request",
    "tool_requested",
    "tool_responded",
    "plugin_called",
    "mcp_tool_called",
    "mcp_tool_responded",
    "mcp_tool_failed",
]
"""The ``type`` of a progress event.

See :class:`smarter.apps.backoffice.prompt.progress.events.PromptProgressEvents`.
"""

PromptChatApiRecordingFormat = Literal["webm", "ogg", "mp4", "m4a", "mp3", "wav"]
"""The formats of a recording that the transcription api reads: those that browsers record in."""

PromptChatApiVote = Literal["like", "dislike", "neutral"]
"""A person's vote on one of the LLM's messages, ``neutral`` for no opinion either way: the choices of ``Feedback.vote``."""

PromptChatApiPluginClass = Literal["static", "api", "skill", "sql", "websearch", "imagesearch", "filelibrary"]
"""A plugin's class: the choices of ``PluginMeta.plugin_class``.

See ``PluginMeta.PLUGIN_CLASSES``.
"""

V1_DEPRECATION = (
    "Version 1 of the Smarter Chat api contract is deprecated: use version 2, the default. "
    "See smarter.apps.backoffice.prompt.contract.const."
)
"""The message of the deprecation warnings of version 1 of the contract."""

LEGACY_KEY_RENAMES = (
    ("llmclient", "chatbot"),
    ("account_number", "accountNumber"),
    ("prompt_history", "chat_history"),
)
"""The key renames of version 1 of the configuration, for the versions of Smarter Chat that expect.

'chatbot' rather than 'llmclient'. Each applies to every key that contains it, at every depth.
"""


@deprecated(V1_DEPRECATION)
def legacy_key_names(value: PromptChatApiJson) -> PromptChatApiJson:
    """
    A value whose dict keys are renamed for version 1.

    See :data:`LEGACY_KEY_RENAMES`.

    :param value: A JSON value: a dict or a list is renamed, anything else is returned as is.
    :type value: PromptChatApiJson
    :returns: The value, with its keys renamed at every depth.
    :rtype: PromptChatApiJson
    """
    if isinstance(value, dict):
        renamed = {}
        for key, item in value.items():
            new_key = key
            if isinstance(key, str):
                for old, new in LEGACY_KEY_RENAMES:
                    new_key = new_key.replace(old, new)
            renamed[new_key] = legacy_key_names(item)
        return renamed
    if isinstance(value, list):
        return [legacy_key_names(item) for item in value]
    return value


class PromptChatApiModel(BaseModel):
    """Base class of the contract's models, which allow extra fields."""

    model_config = ConfigDict(extra="allow")


# ------------------------------------------------------------------------------
# common
# ------------------------------------------------------------------------------


class PromptChatApiTextPart(PromptChatApiModel):
    """A message's text part, in the format of the OpenAI chat completion api."""

    type: Literal["text"]
    text: str


class PromptChatApiImageUrl(PromptChatApiModel):
    """The image of an image part: an http(s) or base64 data url."""

    url: str
    detail: Optional[Literal["auto", "low", "high"]] = None


class PromptChatApiImagePart(PromptChatApiModel):
    """A message's image part."""

    type: Literal["image_url"]
    image_url: PromptChatApiImageUrl


class PromptChatApiInputAudio(PromptChatApiModel):
    """The audio of an audio part: base64 encoded."""

    data: str
    format: Literal["wav", "mp3"]


class PromptChatApiAudioPart(PromptChatApiModel):
    """A message's audio part."""

    type: Literal["input_audio"]
    input_audio: PromptChatApiInputAudio


class PromptChatApiFileRef(PromptChatApiModel):
    """The file of a file part: its base64 data, or the id of an uploaded file."""

    file_data: Optional[str] = None
    file_id: Optional[str] = None
    filename: Optional[str] = None


class PromptChatApiFilePart(PromptChatApiModel):
    """A message's file part."""

    type: Literal["file"]
    file: PromptChatApiFileRef


class PromptChatApiRefusalPart(PromptChatApiModel):
    """An assistant message's refusal part."""

    type: Literal["refusal"]
    refusal: str


PromptChatApiContentPart = Annotated[
    Union[
        PromptChatApiTextPart,
        PromptChatApiImagePart,
        PromptChatApiAudioPart,
        PromptChatApiFilePart,
        PromptChatApiRefusalPart,
    ],
    Field(discriminator="type"),
]
"""A part of a message whose content is a list of parts, by its ``type``."""


class PromptChatApiFunctionCall(PromptChatApiModel):
    """The function that an assistant message calls."""

    name: str
    arguments: str = Field(..., description="The function's arguments, as a JSON string.")


class PromptChatApiToolCall(PromptChatApiModel):
    """A tool call of an assistant message, in the format of the OpenAI chat completion api."""

    id: str
    type: Literal["function"] = "function"
    function: PromptChatApiFunctionCall


class PromptChatApiAttachment(PromptChatApiModel):
    """A file that the person attached to a message, as Smarter Chat shows it."""

    token: str = Field(..., description="The file's token, by which the chat names it.")
    name: Optional[str] = Field(default=None, description="The file's name, e.g. budget.xlsx.")
    kind: Optional[Literal["image", "document"]] = Field(
        default=None,
        description="Whether the LLM sees the file as an image, or reads its text. Null until it is ready.",
    )
    status: Literal["processing", "ready", "failed"] = Field(
        default="ready", description="Whether Smarter has prepared the file for the LLM."
    )
    error: Optional[str] = Field(default=None, description="Why the file can't be read, in words for the person.")
    url: Optional[str] = Field(default=None, description="The link that shows the image, or downloads the document.")
    size: Optional[int] = Field(default=None, description="The file's size, in bytes.")
    width: Optional[int] = Field(default=None, description="An image's width, in pixels.")
    height: Optional[int] = Field(default=None, description="An image's height, in pixels.")
    number: Optional[int] = Field(
        default=None, description="The file's number in the conversation, once it is sent, counting from 1."
    )


class PromptChatApiMessage(PromptChatApiModel):
    """
    A message, in the format of the OpenAI chat completion api.

    Smarter adds two roles, which are only displayed and never sent to an LLM: ``smarter``, a note
    about what the backend did, and ``smarter_error``, a failed prompt's error.
    """

    role: str = Field(..., description="system, assistant, user, tool, smarter or smarter_error.")
    content: Optional[Union[str, list[PromptChatApiContentPart]]] = Field(
        default=None,
        description="The message's text, or its parts. Null for an assistant message that only calls tools.",
    )
    tool_calls: Optional[list[PromptChatApiToolCall]] = Field(
        default=None, description="An assistant message's tool calls."
    )
    tool_call_id: Optional[str] = Field(default=None, description="The tool call that a tool message answers.")
    name: Optional[str] = Field(default=None, description="The name of a tool message's function.")
    smarter_message_id: Optional[str] = Field(
        default=None,
        description="The id that Smarter gave the LLM's message, which the feedback api takes. Other messages have none.",
    )
    smarter_sent_at: Optional[str] = Field(
        default=None,
        description=(
            "When the message was added to the conversation, in ISO 8601, which Smarter Chat displays. Messages that "
            "were saved before Smarter kept it have none."
        ),
    )
    smarter_source: Optional[str] = Field(
        default=None,
        description=(
            "What wrote a smarter note, which Smarter Chat displays in a style of its own: interview, for the notes "
            "of the LLMClient's Interview, or team, for those that say which LLMClient of a run that the conversation "
            "started went to work. The platform's own notes have none."
        ),
    )
    smarter_attachments: Optional[list[PromptChatApiAttachment]] = Field(
        default=None,
        description="The files that the person attached to the message. The content is then only what they wrote.",
    )


class PromptChatApiJournalMetadata(PromptChatApiModel):
    """The journal's record of a request, which every journaled response carries."""

    command: Optional[str] = Field(default=None, description="The journal's command, e.g. prompt.")
    thing: Optional[str] = Field(default=None, description="The journal's thing, e.g. LLMClient.")


class PromptChatApiErrorBody(PromptChatApiModel):
    """The error of a failed request: the same shape for every error of the configuration and prompt apis."""

    errorClass: str = Field(..., description="The name of the error's class, e.g. NotFound or LLMProviderError.")
    description: str = Field(..., description="A human-readable description, which Smarter Chat displays.")
    status: int = Field(..., description="The http status.")


class PromptChatApiErrorResponse(PromptChatApiModel):
    """The body of an error response of the configuration or prompt apis, in both versions of the contract."""

    error: PromptChatApiErrorBody
    api: Optional[str] = None
    metadata: Optional[PromptChatApiJournalMetadata] = None


class PromptChatApiEnvelope(PromptChatApiModel):
    """The fields that every journaled response adds beside ``data``."""

    api: str = Field(..., description='The api version, e.g. "smarter.sh/v1".')
    metadata: PromptChatApiJournalMetadata = Field(
        default_factory=PromptChatApiJournalMetadata, description="The journal's command and thing."
    )


# ------------------------------------------------------------------------------
# the configuration api
# ------------------------------------------------------------------------------


class PromptChatApiStyleSection(PromptChatApiModel):
    """
    A section of the LLMClient's styles: the colors of one of chatscope's components.

    A section has only the settings that its component has, in the manifest's
    ``spec.config.styles``. See :mod:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.styles`.
    """

    background_color: Optional[str] = None
    color: Optional[str] = None
    border_color: Optional[str] = None
    info_color: Optional[str] = None
    link_color: Optional[str] = None
    editor_background_color: Optional[str] = None
    placeholder_color: Optional[str] = None


class PromptChatApiStyles(PromptChatApiModel):
    """
    The look of the LLMClient's chat: its manifest's ``spec.config.styles``, with snake_case keys.

    Smarter Chat applies it as css custom properties. Every setting is optional, and one that is
    left out keeps the chat's default.
    """

    app_logo_url: Optional[str] = None
    app_background_image_url: Optional[str] = None
    app_background_image_size: Optional[Literal["cover", "contain", "auto"]] = None
    assistant_avatar_url: Optional[str] = None
    user_avatar_url: Optional[str] = None
    font_family: Optional[str] = None
    google_font: Optional[str] = None
    font_size: Optional[str] = None
    border_radius: Optional[str] = None
    main_container: Optional[PromptChatApiStyleSection] = None
    conversation_header: Optional[PromptChatApiStyleSection] = None
    message_list: Optional[PromptChatApiStyleSection] = None
    incoming_message: Optional[PromptChatApiStyleSection] = None
    outgoing_message: Optional[PromptChatApiStyleSection] = None
    message_input: Optional[PromptChatApiStyleSection] = None
    buttons: Optional[PromptChatApiStyleSection] = None
    typing_indicator: Optional[PromptChatApiStyleSection] = None


class PromptChatApiFeedbackSettings(PromptChatApiModel):
    """How people say whether they like one of the LLM's messages: the manifest's ``spec.config.feedback``."""

    buttons: bool = Field(default=False, description="Show a like and a dislike button beneath each of them.")
    swipe: bool = Field(default=False, description="Dragging one to the right likes it, and to the left dislikes it.")
    profile: bool = Field(
        default=False,
        description=(
            "The LLMClient keeps something about the visitors who agree to it: a profile of their tastes, from their "
            "likes and dislikes (the manifest's spec.config.profile), or facts that they told it (spec.config.memory). "
            "The chat then offers to forget the visitor."
        ),
    )


class PromptChatApiLLMClientBase(PromptChatApiModel):
    """The LLMClient fields of the configuration that Smarter Chat reads."""

    id: int
    name: str
    version: Optional[str] = None
    deployed: Optional[bool] = None
    provider: Optional[str] = None
    default_model: Optional[str] = None
    default_system_role: Optional[str] = Field(default=None, description="The system prompt of a new chat session.")
    app_name: Optional[str] = None
    app_assistant: Optional[str] = None
    app_welcome_message: Optional[str] = None
    app_example_prompts: Optional[list[str]] = None
    app_placeholder: Optional[str] = None
    app_info_url: Optional[str] = None
    app_file_attachment: Optional[bool] = True
    app_microphone: Optional[bool] = Field(
        default=None,
        description="Whether the chat shows a microphone, whose recordings the transcription api turns into text: "
        "the LLMClient's spec.config.media.transcription.",
    )
    app_attachments: Optional[bool] = Field(
        default=None,
        description="Whether the person can attach files, which the attachment api prepares for the LLM: the "
        "LLMClient's spec.config.media.attachments.",
    )
    total_tools: Optional[int] = Field(
        default=None, description="The number of the LLMClient's extensions, plugins and MCPClients."
    )
    styles: Optional[PromptChatApiStyles] = Field(
        default=None, description="The look of the chat: the manifest's spec.config.styles, with snake_case keys."
    )
    feedback: Optional[PromptChatApiFeedbackSettings] = Field(
        default=None, description="Whether, and how, the chat asks people if they like the LLM's messages."
    )


class PromptChatApiLLMClient(PromptChatApiLLMClientBase):
    """The LLMClient, in version 2 of the configuration."""

    url_llmclient: str = Field(..., description="The url of the LLMClient's prompt api.")


@deprecated(V1_DEPRECATION)
class PromptChatApiChatbotV1(PromptChatApiLLMClientBase):
    """The LLMClient, in version 1 of the configuration, whose keys are renamed: llmclient becomes chatbot."""

    url_chatbot: str = Field(..., description="The url of the LLMClient's prompt api.")


class PromptChatApiOrmModel(BaseModel):
    """
    Base class of the contract's models of Django ORM rows.

    Their fields are exactly the rows' fields, so extra fields are forbidden. Each is built from its
    row by ``from_model()``.
    """

    model_config = ConfigDict(extra="forbid")

    id: int = Field(..., description="The row's primary key.")
    created_at: Optional[datetime] = Field(default=None, description="TimestampedModel.created_at.")
    updated_at: Optional[datetime] = Field(default=None, description="TimestampedModel.updated_at.")


class PromptChatApiPluginMeta(PromptChatApiOrmModel):
    """
    A plugin's metadata: a :class:`smarter.apps.backoffice.llmtool.models.PluginMeta`.

    Its owner is left out: the configuration never includes a user's profile.
    """

    name: str = Field(..., max_length=255, description="MetaDataModel.name, in snake_case.")
    description: Optional[str] = Field(default=None, description="MetaDataModel.description.")
    version: Optional[str] = Field(default=None, max_length=255, description="MetaDataModel.version, e.g. 1.0.0.")
    tags: list[str] = Field(default_factory=list, description="MetaDataModel.tags, by name.")
    annotations: Optional[dict[str, str]] = Field(
        default=None, description="MetaDataModel.annotations: a map of keys to string values, as in Kubernetes."
    )
    plugin_class: PromptChatApiPluginClass = Field(..., description="PluginMeta.plugin_class.")

    @classmethod
    def from_model(cls, plugin_meta: "PluginMeta") -> "PromptChatApiPluginMeta":
        """
        The contract's model of a plugin's metadata.

        :param plugin_meta: The row, whose tags should be prefetched.
        :type plugin_meta: smarter.apps.backoffice.llmtool.models.PluginMeta
        :returns: The model.
        :rtype: PromptChatApiPluginMeta
        """
        return cls(
            id=plugin_meta.pk,
            created_at=plugin_meta.created_at,
            updated_at=plugin_meta.updated_at,
            name=plugin_meta.name,
            description=plugin_meta.description,
            version=plugin_meta.version,
            tags=[tag.name for tag in plugin_meta.tags.all()],
            annotations=plugin_meta.annotations,
            plugin_class=plugin_meta.plugin_class,  # type: ignore[arg-type]
        )


class PromptChatApiLLMClientPlugin(PromptChatApiOrmModel):
    """A plugin of the LLMClient: a :class:`smarter.apps.frontoffice.llmclient.models.LLMClientPlugin`."""

    llmclient: int = Field(..., description="LLMClientPlugin.llmclient: the LLMClient's id.")
    plugin_meta: PromptChatApiPluginMeta = Field(..., description="LLMClientPlugin.plugin_meta.")

    @classmethod
    def from_model(cls, plugin: "LLMClientPlugin") -> "PromptChatApiLLMClientPlugin":
        """
        The contract's model of a plugin of the LLMClient.

        :param plugin: The row, whose ``plugin_meta`` and its tags should be prefetched.
        :type plugin: smarter.apps.frontoffice.llmclient.models.LLMClientPlugin
        :returns: The model.
        :rtype: PromptChatApiLLMClientPlugin
        """
        return cls(
            id=plugin.pk,
            created_at=plugin.created_at,
            updated_at=plugin.updated_at,
            llmclient=plugin.llmclient_id,  # type: ignore[attr-defined]
            plugin_meta=PromptChatApiPluginMeta.from_model(plugin.plugin_meta),
        )


class PromptChatApiLLMClientExtension(PromptChatApiOrmModel):
    """An extension of the LLMClient: a :class:`smarter.apps.frontoffice.llmclient.models.LLMClientExtensions`."""

    llmclient: int = Field(..., description="LLMClientExtensions.llmclient: the LLMClient's id.")
    extension: int = Field(..., description="LLMClientExtensions.extension: the Extension's id.")
    name: str = Field(..., description="The Extension's slug, e.g. weather.")
    version: Optional[str] = Field(default=None, description="The Extension's installed version, e.g. 1.0.0.")
    enabled: bool = Field(..., description="Whether the Extension is enabled, so that its tools are offered.")

    @classmethod
    def from_model(cls, link: "LLMClientExtensions") -> "PromptChatApiLLMClientExtension":
        """
        The contract's model of an extension of the LLMClient.

        :param link: The row, whose ``extension`` and its ``installed_version`` should be fetched with it.
        :type link: smarter.apps.frontoffice.llmclient.models.LLMClientExtensions
        :returns: The model.
        :rtype: PromptChatApiLLMClientExtension
        """
        extension = link.extension
        return cls(
            id=link.pk,
            created_at=link.created_at,
            updated_at=link.updated_at,
            llmclient=link.llmclient_id,  # type: ignore[attr-defined]
            extension=extension.pk,
            name=extension.slug,
            version=extension.installed_version.version if extension.installed_version else None,
            enabled=extension.enabled,
        )


PromptChatApiToolDecisionValue = Literal["allow", "deny"]
"""The user's answer to a tool call that waits for confirmation."""


class PromptChatApiToolDecision(PromptChatApiModel):
    """
    The user's answer to the tool call that a prompt paused for, sent with the session's next prompt.

    The call is :attr:`PromptChatApiPromptResult.confirmation`'s. Whoever can send the session's
    next prompt may answer it.
    """

    toolCallId: str = Field(..., description="The id of the tool call that waits: the confirmation's toolCallId.")
    decision: PromptChatApiToolDecisionValue = Field(
        ..., description="allow runs the call. deny tells the LLM that the user declined it."
    )
    always: bool = Field(
        default=False,
        description="With allow, whether the user agrees to this call for good. Only for a confirmation whose "
        "canAlwaysAllow is true.",
    )


PromptChatApiContentChoiceKind = Literal["pair", "multiple_choice", "rating", "text", "content", "check"]
"""What the LLM or an Interview asks: the choices of ``ContentChoice.kind``.

Only an Interview's steps are ratings, texts and contents.
"""

PromptChatApiContentChoiceStatus = Literal["waiting", "answered", "skipped"]
"""Whether a question waits for the person's answer, has it, or was passed over with another message."""

MAX_CONTENT_CHOICE_OPTIONS = 10
"""The most options that one of the LLM's questions, or an Interview's steps, can have."""

PromptChatApiInterviewStatus = Literal["in_progress", "finished", "timed_out"]
"""Where a run through an Interview is: the choices of ``InterviewSession.status``."""


class PromptChatApiContentChoiceOption(PromptChatApiModel):
    """One of the options of a question that the LLM asks."""

    title: str = Field(..., min_length=1, max_length=200, description="The option's short name.")
    content: str = Field(
        default="",
        max_length=20_000,
        description="One of a pair, in full, in Markdown. Empty for a multiple choice question.",
    )
    price: Optional[float] = Field(
        default=None, ge=0, description="What one of it costs, in currency: an order's item. Null for anything else."
    )
    currency: Optional[str] = Field(
        default=None, description="The ISO 4217 code of the price's currency, e.g. USD. Null without a price."
    )
    max_quantity: Optional[int] = Field(
        default=None,
        ge=1,
        description=(
            "How many of it the person may pick, by picking its number that many times: an order's item. " "Null for 1."
        ),
    )


class PromptChatApiContentChoiceAnswer(PromptChatApiModel):
    """A person's answer to a question that the LLM asked: the value of a ``smarter_content_choice_answer`` key."""

    smarter_message_id: str = Field(
        ..., min_length=1, max_length=64, description="The id of the LLM's message that asked the question."
    )
    picks: list[int] = Field(
        ...,
        max_length=MAX_CONTENT_CHOICE_OPTIONS,
        description="The numbers of the options that the person picked, from 1. For a pair, both are [1, 2], and "
        "neither is an empty list.",
    )
    other: str = Field(
        default="",
        max_length=2_000,
        description="The answer that the person wrote themselves, if the question allows one. The prompt's message "
        "must contain it, because that is where the LLM reads it.",
    )
    no_opinion: bool = Field(
        default=False,
        description="The person has no opinion either way about a pair whose allow_no_opinion is true. Its picks "
        "are then an empty list.",
    )


class PromptChatApiContentChoice(PromptChatApiModel):
    """
    A question that the LLM or an Interview asks: the value of a ``smarter_content_choice`` key.

    A ``pair`` is two things to compare, of which the person picks one, both or neither. A ``multiple_choice`` question
    has 2 to 10 options. An Interview's steps also ask for a ``rating``, whose pick is a number from 1 to ``scale``,
    or a ``text``, whose answer is the person's own (``other``), or show ``content``, which is answered with no
    picks once the person has read it. A checklist's ``check`` picks exactly one of its options (pass, fail and doesn't
    apply), and its ``other`` is the person's note, which a failure requires. The client answers with :class:`PromptChatApiContentChoiceAnswer`, in the
    session's next prompt.
    """

    smarter_message_id: str = Field(
        ..., description="The id of the LLM's message that asked it, which the message has under the same key."
    )
    kind: PromptChatApiContentChoiceKind
    question: str
    options: list[PromptChatApiContentChoiceOption] = Field(..., description="The options, numbered from 1.")
    min_picks: int = Field(..., description="The fewest options that the person may pick.")
    max_picks: int = Field(
        ..., description="The most options that the person may pick. An answer of their own counts as one."
    )
    allow_other: bool = Field(default=False, description="Whether the person may write an answer of their own.")
    allow_no_opinion: bool = Field(
        default=False,
        description="Whether the person may answer a pair that they have no opinion either way, beside one, both or "
        "neither.",
    )
    scale: Optional[int] = Field(default=None, description="The highest number of a rating. Null for anything else.")
    status: PromptChatApiContentChoiceStatus = "waiting"
    answer: Optional[PromptChatApiContentChoiceAnswer] = Field(
        default=None, description="The person's answer, if its status is answered."
    )
    side_by_side: bool = Field(
        default=False,
        description="Whether it is a pair of answers to the person's message, one of which an A/B test's variant "
        "wrote. The chat shows it in place of the message, and the person answers it with the feedback api.",
    )


class PromptChatApiCartLine(PromptChatApiModel):
    """One line of an order's cart: an item, its choices, how many, and what it costs."""

    line_id: int = Field(..., description="The line's id, by which the LLM changes or removes it.")
    item_id: str = Field(..., description="The item's id in the Catalog.")
    name: str = Field(..., description="The item's name.")
    quantity: int = Field(..., description="How many of it.")
    options: list[str] = Field(
        default_factory=list,
        description="The options that it picked, each with its group's name, e.g. 'Size: Large'.",
    )
    removals: list[str] = Field(default_factory=list, description="The ingredients that it leaves off.")
    note: str = Field(default="", description="What the person asked for that no option covers.")
    unit_price: str = Field(..., description="What one costs, with its options: a decimal, e.g. '16.75'.")
    total: str = Field(..., description="The unit price times the quantity: a decimal.")


class PromptChatApiCart(PromptChatApiModel):
    """
    An order's cart, which an Interview's cart step fills from a Catalog, and Smarter prices.

    The chat may show it beside the conversation. Its amounts are decimals written as strings, e.g. '33.50', so that
    they are exact.
    """

    currency: str = Field(..., description="The ISO 4217 code of the prices' currency.")
    lines: list[PromptChatApiCartLine] = Field(default_factory=list, description="The lines, in the order added.")
    subtotal: str = Field(..., description="The sum of the lines' totals: a decimal.")


class PromptChatApiInterviewProgress(PromptChatApiModel):
    """
    How far a person is through the LLMClient's Interview: the value of a ``smarter_interview`` key.

    The chat shows it as a progress bar, and a quiz's time limit and score. The number of steps that remain depends on
    the answers, so ``steps`` is the most that the Interview has.
    """

    name: str = Field(..., description="The Interview's name.")
    mode: Literal["survey", "quiz", "order", "booking", "application", "triage", "attestation", "poll", "checklist"]
    status: PromptChatApiInterviewStatus
    answered: int = Field(..., description="The steps that the person has answered.")
    steps: int = Field(..., description="The steps of the Interview.")
    deadline: Optional[str] = Field(
        default=None, description="When a quiz with a time limit must be finished, in ISO 8601, or null."
    )
    score: Optional[float] = Field(default=None, description="The points that a finished quiz's answers earned.")
    max_score: Optional[float] = Field(default=None, description="The points of the steps that a quiz asked.")
    passed: Optional[bool] = Field(default=None, description="Whether a finished quiz was passed.")
    cart: Optional[PromptChatApiCart] = Field(
        default=None,
        description="An order's cart, once the person reaches its cart step, or null.",
    )


class PromptChatApiExperimentVariant(PromptChatApiModel):
    """
    The variant of the LLMClient's A/B test that answered: the value of a ``smarter_experiment`` key.

    In a split test, it is the variant that answers the session. In a side-by-side test, it is the variant that wrote
    the second answer of the pair that the response shows, if it shows one. The chat doesn't show it. It is in the
    response so that the journal records which settings wrote each answer.
    """

    experiment: str = Field(..., description="The name of the A/B test, the manifest's spec.config.experiment.name.")
    variant: str = Field(..., description="'a', the LLMClient's own settings, or the name of one of the variants.")
    model: Optional[str] = Field(default=None, description="The model that wrote the variant's answer.")
    temperature: Optional[float] = Field(default=None, description="The temperature of the variant's request.")


class PromptChatApiSmarterContentChoice(PromptChatApiModel):
    """One of the questions in the session's history, whose ``smarter_content_choice`` key says what it is."""

    smarter_content_choice: PromptChatApiContentChoice


class PromptChatApiPromptRequest(PromptChatApiModel):
    """The prompt api's request body: the chat thread, with only the roles that LLMs accept."""

    session_key: Optional[str] = None
    messages: list[PromptChatApiMessage]
    confirmation: Optional[PromptChatApiToolDecision] = Field(
        default=None,
        description=(
            "The answer to the tool call that the session's last prompt paused for. A prompt with an answer "
            "continues that prompt, and its messages are ignored. A prompt without one declines every call "
            "that waits."
        ),
    )
    smarter_content_choice_answer: Optional[PromptChatApiContentChoiceAnswer] = Field(
        default=None,
        description=(
            "The answer to the question that the session's last prompt ended with. The last of the messages says the "
            "same in the person's words, e.g. the title of the option that they picked. A prompt without an answer "
            "skips the question."
        ),
    )
    smarter_attachments: Optional[list[str]] = Field(
        default=None,
        description="The tokens of the files that the last of the messages is sent with, once the attachment api says "
        "that they are ready.",
    )


class PromptChatApiLLMClientRequest(PromptChatApiOrmModel):
    """A request to the LLMClient's prompt api: a :class:`smarter.apps.frontoffice.llmclient.models.LLMClientRequests`."""

    llmclient: int = Field(..., description="LLMClientRequests.llmclient: the LLMClient's id.")
    request: Optional[PromptChatApiPromptRequest] = Field(default=None, description="LLMClientRequests.request.")
    session_key: Optional[str] = Field(default=None, description="LLMClientRequests.session_key.")
    is_aggregation: Optional[bool] = Field(default=None, description="LLMClientRequests.is_aggregation.")

    @classmethod
    def from_model(cls, row: "LLMClientRequests") -> "PromptChatApiLLMClientRequest":
        """
        The contract's model of a request to the LLMClient's prompt api.

        :param row: The row.
        :type row: smarter.apps.frontoffice.llmclient.models.LLMClientRequests
        :returns: The model.
        :rtype: PromptChatApiLLMClientRequest
        """
        return cls(
            id=row.pk,
            created_at=row.created_at,
            updated_at=row.updated_at,
            llmclient=row.llmclient_id,  # type: ignore[attr-defined]
            request=row.request,  # type: ignore[arg-type]
            session_key=row.session_key,
            is_aggregation=row.is_aggregation,
        )


@deprecated(V1_DEPRECATION)
class PromptChatApiLLMClientRequestV1(PromptChatApiOrmModel):
    """A request to the LLMClient's prompt api, in version 1, whose ``llmclient`` is renamed ``chatbot``."""

    chatbot: int = Field(..., description="LLMClientRequests.llmclient: the LLMClient's id.")
    request: Optional[PromptChatApiPromptRequest] = None
    session_key: Optional[str] = None
    is_aggregation: Optional[bool] = None


class PromptChatApiPromptToolCall(PromptChatApiOrmModel):
    """A tool call of the chat session: a :class:`smarter.apps.backoffice.prompt.models.PromptToolCall`."""

    prompt: int = Field(..., description="PromptToolCall.prompt: the chat session's id.")
    plugin: Optional[int] = Field(default=None, description="PromptToolCall.plugin: the PluginMeta's id, for a plugin.")
    function_name: Optional[str] = Field(default=None, max_length=255, description="PromptToolCall.function_name.")
    function_args: Optional[str] = Field(default=None, description="PromptToolCall.function_args.")
    message_id: str = Field(
        default="", description="PromptToolCall.message_id: the smarter_message_id of the LLM's message that made it."
    )
    resource_locator: str = Field(
        default="",
        description="PromptToolCall.resource_locator: the record locator of the plugin, MCPClient, Extension or "
        "Vectorsearch that answered it.",
    )
    output: str = Field(default="", description="PromptToolCall.output: what the tool returned.")
    request: Optional[PromptChatApiJson] = Field(default=None, description="PromptToolCall.request: the tool's input.")
    response: Optional[PromptChatApiJson] = Field(
        default=None, description="PromptToolCall.response: the tool's result."
    )

    @classmethod
    def from_model(cls, row: "PromptToolCall") -> "PromptChatApiPromptToolCall":
        """
        The contract's model of a tool call of the chat session.

        :param row: The row.
        :type row: smarter.apps.backoffice.prompt.models.PromptToolCall
        :returns: The model.
        :rtype: PromptChatApiPromptToolCall
        """
        return cls(
            id=row.pk,
            created_at=row.created_at,
            updated_at=row.updated_at,
            prompt=row.prompt_id,  # type: ignore[attr-defined]
            plugin=row.plugin_id,  # type: ignore[attr-defined]
            function_name=row.function_name,
            function_args=row.function_args,
            message_id=row.message_id,
            resource_locator=row.resource_locator,
            output=row.output,
            request=row.request,
            response=row.response,
        )


class PromptChatApiPromptPluginUsage(PromptChatApiOrmModel):
    """A plugin that the chat session used: a :class:`smarter.apps.backoffice.prompt.models.PromptPluginUsage`."""

    prompt: int = Field(..., description="PromptPluginUsage.prompt: the chat session's id.")
    plugin: int = Field(..., description="PromptPluginUsage.plugin: the PluginMeta's id.")
    input_text: Optional[str] = Field(default=None, description="PromptPluginUsage.input_text.")

    @classmethod
    def from_model(cls, row: "PromptPluginUsage") -> "PromptChatApiPromptPluginUsage":
        """
        The contract's model of a plugin that the chat session used.

        :param row: The row.
        :type row: smarter.apps.backoffice.prompt.models.PromptPluginUsage
        :returns: The model.
        :rtype: PromptChatApiPromptPluginUsage
        """
        return cls(
            id=row.pk,
            created_at=row.created_at,
            updated_at=row.updated_at,
            prompt=row.prompt_id,  # type: ignore[attr-defined]
            plugin=row.plugin_id,  # type: ignore[attr-defined]
            input_text=row.input_text,
        )


class PromptChatApiPluginSelection(PromptChatApiOrmModel):
    """A plugin selector's activation: a :class:`smarter.apps.backoffice.llmtool.models.PluginSelectorHistory`."""

    plugin_selector: int = Field(..., description="PluginSelectorHistory.plugin_selector: the PluginSelector's id.")
    search_term: Optional[str] = Field(default=None, max_length=255, description="PluginSelectorHistory.search_term.")
    messages: Optional[list[PromptChatApiMessage]] = Field(default=None, description="PluginSelectorHistory.messages.")
    session_key: Optional[str] = Field(default=None, max_length=255, description="PluginSelectorHistory.session_key.")

    @classmethod
    def from_model(cls, row: "PluginSelectorHistory") -> "PromptChatApiPluginSelection":
        """
        The contract's model of a plugin selector's activation.

        :param row: The row.
        :type row: smarter.apps.backoffice.llmtool.models.PluginSelectorHistory
        :returns: The model.
        :rtype: PromptChatApiPluginSelection
        """
        return cls(
            id=row.pk,
            created_at=row.created_at,
            updated_at=row.updated_at,
            plugin_selector=row.plugin_selector_id,  # type: ignore[attr-defined]
            search_term=row.search_term,
            messages=row.messages,  # type: ignore[arg-type]
            session_key=row.session_key,
        )


class PromptChatApiFeedback(PromptChatApiModel):
    """A person's like or dislike of one of the LLM's messages: the value of a ``smarter_feedback`` key."""

    smarter_message_id: str = Field(
        ..., min_length=1, max_length=64, description="The message's id, which the message has under the same key."
    )
    vote: Optional[PromptChatApiVote] = Field(
        ..., description="like or dislike, or null when the person withdraws their vote."
    )


class PromptChatApiSmarterFeedback(PromptChatApiModel):
    """
    A person's feedback, wherever the api sends or returns it.

    The ``smarter_feedback`` key says what the object is, as ``smarter_plugin`` does in a tool call's meta data, so
    that a reader needn't work it out from the other keys.
    """

    smarter_feedback: PromptChatApiFeedback


class PromptChatApiToolConfirmation(PromptChatApiModel):
    """
    A tool call that waits to be allowed or denied, before it runs.

    The resource that offers a tool says whether its calls wait, e.g. an MCPClient's ``requireConfirmation``,
    ``confirmDestructive`` and ``requireApproval``, and an LLMClient's ``approval.tools`` adds tools of any kind.
    A call that waits for the user is answered by the client with :class:`PromptChatApiToolDecision`, in the
    session's next prompt. A call that waits for an approver is decided by one of the LLMClient's approvers, in the
    web console; meanwhile the client accepts no new message, and its only answer is a deny, which cancels the
    request.
    """

    toolCallId: str = Field(..., description="The id of the LLM's tool call.")
    server: str = Field(
        ..., description="The name of the resource whose tool the LLM called, e.g. its MCPClient's or plugin's."
    )
    tool: str = Field(..., description="The tool's name, as people know it, e.g. as the MCP server names it.")
    arguments: PromptChatApiJson = Field(default=None, description="The arguments that the LLM called it with.")
    waitsFor: Literal["user", "approver"] = Field(
        default="user",
        description="Who allows or denies the call: the person in the chat, or one of the LLMClient's approvers.",
    )
    expiresAt: Optional[datetime] = Field(
        default=None,
        description="When a request for an approver expires, which denies it. Null while it waits for the user.",
    )
    canAlwaysAllow: bool = Field(
        default=False,
        description="Whether the user may allow the call for good, with the decision's always, e.g. a command that App "
        "Builder runs on their computer.",
    )


class PromptChatApiHistoryBase(BaseModel):
    """The chat session's history.

    It has exactly these fields.
    """

    model_config = ConfigDict(extra="forbid")

    chat_history: list[PromptChatApiMessage] = Field(
        default_factory=list, description="The session's messages, which restore the chat thread."
    )
    feedback: list[PromptChatApiSmarterFeedback] = Field(
        default_factory=list,
        description="The person's likes and dislikes of the session's messages, if the LLMClient takes them.",
    )
    content_choices: list[PromptChatApiSmarterContentChoice] = Field(
        default_factory=list,
        description=(
            "The questions with options that the LLM asked in the session, and the steps of the LLMClient's Interview "
            "that it showed, with the person's answers."
        ),
    )
    interview: Optional[PromptChatApiInterviewProgress] = Field(
        default=None,
        description="How far the person is through the LLMClient's Interview, if the session started it.",
    )
    approval: Optional[PromptChatApiToolConfirmation] = Field(
        default=None,
        description=(
            "The tool call that waits for one of the LLMClient's approvers, if one does. The chat accepts no new "
            "message until it is decided, and may cancel it, which denies it."
        ),
    )
    prompt_tool_call_history: Optional[list[PromptChatApiPromptToolCall]] = None
    prompt_plugin_usage_history: Optional[list[PromptChatApiPromptPluginUsage]] = None
    plugin_selector_history: Optional[list[PromptChatApiPluginSelection]] = None


class PromptChatApiHistory(PromptChatApiHistoryBase):
    """The chat session's history, in version 2.

    Only ``chat_history`` is public. ``prompt_tool_call_history`` is in the complete configuration with
    ``?verbose=true``, and the other histories are returned only to the cli.
    """

    llmclient_request_history: Optional[list[PromptChatApiLLMClientRequest]] = None


@deprecated(V1_DEPRECATION)
class PromptChatApiHistoryV1(PromptChatApiHistoryBase):
    """The chat session's history, in version 1."""

    chatbot_request_history: Optional[list[PromptChatApiLLMClientRequestV1]] = None


class PromptChatApiMetaData(PromptChatApiModel):
    """
    The LLMClient's state.

    The complete configuration, with ``?verbose=true``, adds the rest of ``LLMClientHelper.to_json()``.
    """

    ready: Optional[bool] = None
    is_valid: Optional[bool] = None
    is_deployed: Optional[bool] = None
    is_custom_domain: Optional[bool] = Field(default=None, description="True if the request's host is a custom domain.")
    is_authentication_required: Optional[bool] = Field(
        default=None, description="True if the LLMClient requires a Smarter api key, or a logged-in user."
    )


class PromptChatApiListMetaData(PromptChatApiModel):
    """The counts of a list of the LLMClient's plugins or extensions."""

    total_plugins: Optional[int] = None
    plugins_returned: Optional[int] = None
    total_extensions: Optional[int] = None
    extensions_returned: Optional[int] = None


class PromptChatApiPluginList(PromptChatApiModel):
    """The LLMClient's plugins.

    The list itself is returned only in the complete configuration, with ``?verbose=true``.
    """

    meta_data: PromptChatApiListMetaData
    plugins: list[PromptChatApiLLMClientPlugin] = Field(default_factory=list)


class PromptChatApiExtensionList(PromptChatApiModel):
    """The LLMClient's extensions.

    The list itself is returned only in the complete configuration, with ``?verbose=true``.
    """

    meta_data: PromptChatApiListMetaData
    extensions: list[PromptChatApiLLMClientExtension] = Field(default_factory=list)


@deprecated(V1_DEPRECATION)
class PromptChatApiLLMClientPluginV1(PromptChatApiOrmModel):
    """A plugin of the LLMClient, in version 1, whose ``llmclient`` is renamed ``chatbot``."""

    chatbot: int = Field(..., description="LLMClientPlugin.llmclient: the LLMClient's id.")
    plugin_meta: PromptChatApiPluginMeta


@deprecated(V1_DEPRECATION)
class PromptChatApiLLMClientExtensionV1(PromptChatApiOrmModel):
    """An extension of the LLMClient, in version 1, whose ``llmclient`` is renamed ``chatbot``."""

    chatbot: int = Field(..., description="LLMClientExtensions.llmclient: the LLMClient's id.")
    extension: int
    name: str
    version: Optional[str] = None
    enabled: bool


@deprecated(V1_DEPRECATION)
class PromptChatApiPluginListV1(PromptChatApiModel):
    """The LLMClient's plugins, in version 1."""

    meta_data: PromptChatApiListMetaData
    plugins: list[PromptChatApiLLMClientPluginV1] = Field(default_factory=list)


@deprecated(V1_DEPRECATION)
class PromptChatApiExtensionListV1(PromptChatApiModel):
    """The LLMClient's extensions, in version 1."""

    meta_data: PromptChatApiListMetaData
    extensions: list[PromptChatApiLLMClientExtensionV1] = Field(default_factory=list)


class PromptChatApiConfigBase(PromptChatApiModel):
    """The configuration's fields that both versions share."""

    session_key: str = Field(..., pattern=SESSION_KEY_PATTERN, description="The chat session's key.")
    sandbox_mode: bool = Field(..., description="True for a workbench url.")
    debug_mode: bool = Field(..., description="The ENABLE_REACTAPP_DEBUG_MODE waffle switch.")
    meta_data: PromptChatApiMetaData


class PromptChatApiConfig(PromptChatApiConfigBase):
    """
    The configuration, version 2.

    ``PromptConfigView.config()`` builds one, from which every response is derived:
    :meth:`public` for a deployed LLMClient's own host, and :meth:`to_v1` for older clients.
    """

    contract: Literal[2] = CHAT_CONTRACT_V2
    llmclient: PromptChatApiLLMClient
    history: PromptChatApiHistory
    plugins: PromptChatApiPluginList
    extensions: Optional[PromptChatApiExtensionList] = None

    def public(self) -> "PromptChatApiConfig":
        """
        The public configuration.

        A deployed LLMClient's own host returns it to the pages that embed Smarter Chat.

        The LLMClient is reduced to :data:`~.const.PUBLIC_LLMCLIENT_FIELDS`, without e.g. its owner's
        profile, the history to the session's own messages, without the requests that Smarter sent to
        the LLM, the meta data to :data:`~.const.PUBLIC_META_DATA_FIELDS`, and the plugins and extensions
        to their counts.

        :returns: A new configuration.
        :rtype: PromptChatApiConfig
        """
        llmclient = self.llmclient.model_dump(exclude_unset=True)
        meta_data = self.meta_data.model_dump(exclude_unset=True)
        return PromptChatApiConfig(
            contract=CHAT_CONTRACT_V2,
            session_key=self.session_key,
            sandbox_mode=self.sandbox_mode,
            debug_mode=self.debug_mode,
            llmclient=PromptChatApiLLMClient(
                **{key: llmclient[key] for key in PUBLIC_LLMCLIENT_FIELDS if key in llmclient}
            ),
            history=PromptChatApiHistory(
                chat_history=self.history.chat_history,
                feedback=self.history.feedback,
                content_choices=self.history.content_choices,
                interview=self.history.interview,
                approval=self.history.approval,
            ),
            meta_data=PromptChatApiMetaData(
                **{key: meta_data[key] for key in PUBLIC_META_DATA_FIELDS if key in meta_data}
            ),
            plugins=PromptChatApiPluginList(meta_data=self.plugins.meta_data, plugins=[]),
            extensions=(
                PromptChatApiExtensionList(meta_data=self.extensions.meta_data, extensions=[])
                if self.extensions
                else None
            ),
        )

    @deprecated(V1_DEPRECATION)
    def to_v1(self) -> "PromptChatApiConfigV1":
        """
        The same configuration, in version 1 of the contract.

        Its keys are renamed at every depth: see :data:`LEGACY_KEY_RENAMES`.

        :returns: The version 1 configuration.
        :rtype: PromptChatApiConfigV1
        """
        data = self.model_dump(mode="json", exclude_unset=True, exclude={"contract"})
        return PromptChatApiConfigV1.model_validate(legacy_key_names(data))


@deprecated(V1_DEPRECATION)
class PromptChatApiConfigV1(PromptChatApiConfigBase):
    """The configuration, version 1."""

    chatbot: PromptChatApiChatbotV1
    history: PromptChatApiHistoryV1
    plugins: PromptChatApiPluginListV1
    extensions: Optional[PromptChatApiExtensionListV1] = None


class PromptChatApiConfigRequest(PromptChatApiModel):
    """The configuration api's request body."""

    session_key: Optional[str] = Field(
        default=None,
        description=(
            "The chat session's key. Without one, an authenticated user's latest session continues, and anyone else "
            "starts a new one."
        ),
    )
    new_session: bool = Field(
        default=False, description="Start a new session, rather than continue an authenticated user's latest one."
    )


class PromptChatApiConfigResponse(PromptChatApiEnvelope):
    """The configuration api's response, version 2."""

    data: PromptChatApiConfig


@deprecated(V1_DEPRECATION)
class PromptChatApiConfigResponseV1(PromptChatApiEnvelope):
    """The configuration api's response, version 1."""

    data: PromptChatApiConfigV1


# ------------------------------------------------------------------------------
# the prompt api
# ------------------------------------------------------------------------------


class PromptChatApiChoice(PromptChatApiModel):
    """A choice of a chat completion."""

    index: int = 0
    finish_reason: Optional[str] = Field(default=None, description="e.g. stop, length or tool_calls.")
    message: Optional[PromptChatApiMessage] = None


class PromptChatApiTokenDetails(PromptChatApiModel):
    """The breakdown of a completion's tokens."""

    reasoning_tokens: Optional[int] = None
    cached_tokens: Optional[int] = None
    audio_tokens: Optional[int] = None


class PromptChatApiUsage(PromptChatApiModel):
    """A chat completion's token usage."""

    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    prompt_tokens_details: Optional[PromptChatApiTokenDetails] = None
    completion_tokens_details: Optional[PromptChatApiTokenDetails] = None


class PromptChatApiCompletion(BaseModel):
    """
    The LLM's chat completion, in the format of the OpenAI api, with only these fields.

    Smarter's own additions, ``smarter`` and ``metadata``, are not part of it: the messages, plugins and
    tools are in :class:`PromptChatApiPromptResult`, and ``metadata``, which describes the tool calls
    with their plugins' owners, is returned only to the cli.
    """

    model_config = ConfigDict(extra="ignore")

    id: Optional[str] = None
    object: Optional[str] = None
    created: Optional[int] = None
    model: Optional[str] = None
    choices: list[PromptChatApiChoice] = Field(default_factory=list)
    usage: Optional[PromptChatApiUsage] = None
    system_fingerprint: Optional[str] = None
    service_tier: Optional[str] = None


class PromptChatApiProviderRequest(PromptChatApiModel):
    """
    The chat session's conversation, as the request body that Smarter sends to the LLM provider.

    It is a request to an OpenAI-compatible ``v1/chat/completions`` api, without any of Smarter's own
    content: no ``smarter`` or ``smarter_error`` messages, no ``smarter_*`` fields, no api url or key.
    A Provider of Anthropic's api gets a :class:`PromptChatApiAnthropicRequest` instead.
    It can be sent with curl, or pasted into the Prompt Passthrough page. Its messages are the whole
    conversation, including the latest answer, so that a prompt engineer can add the next user
    message. Its model, temperature, token limit and tools are the latest prompt's.

    A prompt's result includes it, as ``smarter_provider_request``, in the web console's workbench only, whose
    Smarter Chat saves it as a JSON file. Fields without a value are left out.
    """

    model: Optional[str] = Field(default=None, description="The LLM's model, e.g. gpt-4o-mini.")
    messages: list[PromptChatApiMessage] = Field(
        default_factory=list, description="The conversation's system, user, assistant and tool messages."
    )
    temperature: Optional[float] = None
    max_completion_tokens: Optional[int] = None
    tools: Optional[list[dict[str, JsonValue]]] = Field(
        default=None, description="The function definitions that the LLM may call, in the OpenAI format."
    )
    tool_choice: Optional[str] = Field(default=None, description="auto, when the request has tools.")
    reasoning_effort: Optional[str] = Field(default=None, description="none, for a model that requires it with tools.")


class PromptChatApiAnthropicMessage(PromptChatApiModel):
    """
    A turn of a conversation, in the format of Anthropic's Messages api.

    The api has no system or tool messages: the system prompt is the request's ``system``, an assistant's tool calls
    are its ``tool_use`` blocks, and the tools' results are ``tool_result`` blocks of the user's turn that follows.
    """

    role: Literal["user", "assistant"] = Field(..., description="Whose turn it is.")
    content: Union[str, list[dict[str, JsonValue]]] = Field(
        ...,
        description="The turn's text, or its blocks: text, image, tool_use and tool_result blocks.",
    )


class PromptChatApiAnthropicRequest(PromptChatApiModel):
    """
    The chat session's conversation, as the body of a request to Anthropic's ``v1/messages`` api.

    It is what Smarter sends a Provider whose ``api`` is ``anthropic-messages`` (ADR-045): the conversation of
    :class:`PromptChatApiProviderRequest`, translated, without any of Smarter's own content. It can be sent with curl,
    with the Provider's api key and the ``anthropic-version`` header. Fields without a value are left out.
    """

    model: Optional[str] = Field(default=None, description="The LLM's model, e.g. claude-opus-5-5.")
    max_tokens: int = Field(..., description="The most tokens that the answer may have, which the api requires.")
    system: Optional[str] = Field(default=None, description="The system prompt.")
    messages: list[PromptChatApiAnthropicMessage] = Field(
        default_factory=list, description="The conversation's turns, the user's and the assistant's in turn."
    )
    tools: Optional[list[dict[str, JsonValue]]] = Field(
        default=None, description="The tools that the LLM may call: a name, a description and an input_schema each."
    )
    tool_choice: Optional[dict[str, JsonValue]] = Field(
        default=None, description='{"type": "auto"}, when the request has tools.'
    )
    output_config: Optional[dict[str, JsonValue]] = Field(
        default=None, description='The effort of the answer, e.g. {"effort": "low"}.'
    )


def provider_request_api(value: object) -> str:
    """
    Return the api of a provider request body: Anthropic's when it has ``max_tokens``, which only that api has.

    It is the discriminator of :data:`PromptChatApiProviderRequestBody`, which receives either a body's JSON or a
    model that was built from it.

    :param value: The body, as a dictionary or a model.
    :returns: ``anthropic-messages`` or ``openai-chat-completions``, the names of a Provider's apis.
    """
    if isinstance(value, PromptChatApiAnthropicRequest):
        return "anthropic-messages"
    if isinstance(value, dict) and "max_tokens" in value:
        return "anthropic-messages"
    return "openai-chat-completions"


PromptChatApiProviderRequestBody = Annotated[
    Union[
        Annotated[PromptChatApiProviderRequest, Tag("openai-chat-completions")],
        Annotated[PromptChatApiAnthropicRequest, Tag("anthropic-messages")],
    ],
    Discriminator(provider_request_api),
]
"""A provider request body, in the api of the Provider: OpenAI's Chat Completions or Anthropic's Messages."""


class PromptChatApiPromptResult(PromptChatApiModel):
    """The result of a prompt, version 2."""

    contract: Literal[2] = CHAT_CONTRACT_V2
    status: int = Field(..., description="The prompt's http status: 200, or the LLM provider's error status.")
    messages: list[PromptChatApiMessage] = Field(
        default_factory=list, description="The messages that the prompt added to the chat thread, in order."
    )
    completion: Optional[PromptChatApiCompletion] = Field(
        default=None,
        description="The LLM's chat completion, in the format of the OpenAI api: its choices and usage.",
    )
    plugins: list[str] = Field(default_factory=list, description="The plugins that Smarter selected.")
    tools: list[str] = Field(default_factory=list, description="The functions that the LLM could call.")
    confirmation: Optional[PromptChatApiToolConfirmation] = Field(
        default=None,
        description=(
            "The tool call that the prompt paused for, until the user allows or denies it. The prompt's "
            "completion is then the LLM's request for tools, and the session's next prompt answers it."
        ),
    )
    smarter_content_choice: Optional[PromptChatApiContentChoice] = Field(
        default=None,
        description=(
            "The question that the LLM asks instead of a reply, if the client lists content-choices in its "
            "X-Smarter-Capabilities header, and the LLMClient's manifest turns such questions on, or the step of the "
            "LLMClient's Interview that waits. The session's next prompt answers it."
        ),
    )
    smarter_interview: Optional[PromptChatApiInterviewProgress] = Field(
        default=None,
        description="How far the person is through the LLMClient's Interview, if it has one and the chat started it.",
    )
    smarter_experiment: Optional[PromptChatApiExperimentVariant] = Field(
        default=None,
        description="The variant of the LLMClient's split A/B test that answered, if the session is part of one.",
    )
    smarter_provider_request: Optional[PromptChatApiProviderRequestBody] = Field(
        default=None,
        description=(
            "The conversation, after this prompt, as the request body that Smarter sends to the LLM provider, in "
            "the Provider's own api: OpenAI's Chat Completions, or Anthropic's Messages. "
            "In the web console's workbench only."
        ),
    )


class PromptChatApiPromptResponse(PromptChatApiEnvelope):
    """
    The prompt api's response, version 2.

    A failed prompt has ``error`` too, and its http status is the LLM provider's. Its ``data.messages``
    include a ``smarter_error`` message, which is also saved in the session's history.
    """

    data: PromptChatApiPromptResult
    error: Optional[PromptChatApiErrorBody] = None


@deprecated(V1_DEPRECATION)
class PromptChatApiLambdaResponseV1(PromptChatApiModel):
    """A prompt's result, version 1: an AWS Lambda style response, whose body is a JSON string."""

    isBase64Encoded: bool = False
    statusCode: int
    headers: dict[str, str] = Field(default_factory=dict)
    body: str = Field(..., description="A PromptChatApiCompletionV1, or a PromptChatApiFailureV1, as a JSON string.")


@deprecated(V1_DEPRECATION)
class PromptChatApiSmarterCompletionV1(PromptChatApiModel):
    """Smarter's additions to a completion, version 1."""

    messages: list[PromptChatApiMessage] = Field(default_factory=list)
    plugins: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)


@deprecated(V1_DEPRECATION)
class PromptChatApiCompletionV1(PromptChatApiModel):
    """The parsed body of a successful prompt, version 1: a chat completion, with Smarter's additions."""

    smarter: PromptChatApiSmarterCompletionV1


@deprecated(V1_DEPRECATION)
class PromptChatApiProviderErrorV1(PromptChatApiModel):
    """The LLM provider's error, version 1."""

    status: int
    message: str


@deprecated(V1_DEPRECATION)
class PromptChatApiFailureV1(PromptChatApiModel):
    """The parsed body of a failed prompt, version 1."""

    error: PromptChatApiProviderErrorV1
    response: PromptChatApiCompletionV1


@deprecated(V1_DEPRECATION)
class PromptChatApiPromptResponseV1(PromptChatApiEnvelope):
    """The prompt api's response, version 1."""

    data: PromptChatApiLambdaResponseV1


# ------------------------------------------------------------------------------
# the feedback api
# ------------------------------------------------------------------------------


class PromptChatApiFeedbackRequest(PromptChatApiSmarterFeedback):
    """The feedback api's request body: a person's vote on one of the LLM's messages, which replaces their last."""

    session_key: Optional[str] = Field(
        default=None, description="The chat session's key, unless the session_key query parameter has it."
    )


class PromptChatApiPickRequest(PromptChatApiModel):
    """
    The feedback api's request body for a side-by-side pair: the person's pick of one of its two answers, both, or.

    neither, which is final.
    """

    smarter_content_choice_answer: PromptChatApiContentChoiceAnswer = Field(
        ..., description="The pick, whose smarter_message_id is that of the message that shows the pair."
    )
    session_key: Optional[str] = Field(
        default=None, description="The chat session's key, unless the session_key query parameter has it."
    )


class PromptChatApiForgetRequest(PromptChatApiModel):
    """
    The feedback api's request body that asks the LLMClient to forget the visitor.

    It deletes the visitor's profile, and the facts that the LLMClient remembers about them.

    The visitor is the one whom the request's ``X-Smarter-Visitor`` header, or its user's token, names. Their chat
    sessions and votes stay, and no longer name them.
    """

    smarter_forget_me: Literal[True] = Field(..., description="Always true.")
    session_key: Optional[str] = Field(
        default=None, description="The chat session's key, unless the session_key query parameter has it."
    )


class PromptChatApiSmarterForgotten(PromptChatApiModel):
    """The answer to a request to forget the visitor."""

    smarter_forgotten: bool = Field(
        ..., description="True if the LLMClient had a profile of the visitor, which it deleted."
    )


class PromptChatApiRecording(PromptChatApiModel):
    """A recording of what a person said into the chat's microphone."""

    format: PromptChatApiRecordingFormat = Field(..., description="The recording's format, e.g. webm.")
    data: str = Field(..., description="The recording, base64-encoded: at most about three minutes.")


class PromptChatApiTranscriptionRequest(PromptChatApiModel):
    """The transcription api's request body: a recording, to turn into text."""

    smarter_transcription: PromptChatApiRecording
    session_key: Optional[str] = Field(
        default=None, description="The chat session's key, unless the session_key query parameter has it."
    )


class PromptChatApiTranscript(PromptChatApiModel):
    """What a recording says, which the chat puts in the message box for the person to read and change."""

    text: str = Field(..., description="The text.")


class PromptChatApiSmarterTranscript(PromptChatApiModel):
    """The transcription api's data."""

    smarter_transcription: PromptChatApiTranscript


class PromptChatApiTranscriptionResponse(PromptChatApiEnvelope):
    """The transcription api's response: the recording's text."""

    data: PromptChatApiSmarterTranscript


class PromptChatApiAttachmentRequest(PromptChatApiModel):
    """
    The attachment api's request body, once a file is uploaded: which files are ready, or which one to delete.

    The upload itself is a form (``multipart/form-data``), whose ``file`` is the file.
    """

    session_key: Optional[str] = Field(
        default=None, description="The chat session's key, unless the session_key query parameter has it."
    )
    smarter_attachments: list[str] = Field(
        default_factory=list, max_length=50, description="The tokens of the files that the chat asks about."
    )
    smarter_remove_attachment: Optional[str] = Field(
        default=None, description="The token of a file to delete, which the person removed before they sent it."
    )


class PromptChatApiSmarterAttachments(PromptChatApiModel):
    """The attachment api's data."""

    smarter_attachments: list[PromptChatApiAttachment]


class PromptChatApiAttachmentResponse(PromptChatApiEnvelope):
    """The attachment api's response: the uploaded file, or the files that the chat asked about."""

    data: PromptChatApiSmarterAttachments


class PromptChatApiFeedbackResponse(PromptChatApiEnvelope):
    """
    The feedback api's response.

    It is the vote, as it was saved, the side-by-side pair, with the person's pick, or whether the visitor's profile
    was deleted.
    """

    data: Union[PromptChatApiSmarterFeedback, PromptChatApiSmarterContentChoice, PromptChatApiSmarterForgotten]


# ------------------------------------------------------------------------------
# the prompt's Server-Sent Events
# ------------------------------------------------------------------------------


class PromptChatApiProgressEvent(PromptChatApiModel):
    """The data of a ``progress`` event: a step of a running prompt."""

    type: PromptChatApiProgressEventType
    message: str = Field(..., description="A short sentence, which Smarter Chat displays as is.")


class PromptChatApiProgressResult(PromptChatApiModel):
    """The data of the final ``result`` event."""

    status: int = Field(..., description="The prompt's http status.")
    response: Union[PromptChatApiPromptResponse, PromptChatApiPromptResponseV1, PromptChatApiErrorResponse] = Field(
        ..., description="Exactly the JSON of a non-streaming response."
    )


CONTRACT_MODELS: tuple[type[BaseModel], ...] = (
    PromptChatApiMessage,
    PromptChatApiErrorBody,
    PromptChatApiErrorResponse,
    PromptChatApiConfigRequest,
    PromptChatApiConfigResponse,
    PromptChatApiConfigResponseV1,
    PromptChatApiPromptRequest,
    PromptChatApiPromptResponse,
    PromptChatApiPromptResponseV1,
    PromptChatApiCompletionV1,
    PromptChatApiFailureV1,
    PromptChatApiProgressEvent,
    PromptChatApiProgressResult,
    PromptChatApiFeedbackRequest,
    PromptChatApiPickRequest,
    PromptChatApiForgetRequest,
    PromptChatApiFeedbackResponse,
    PromptChatApiTranscriptionRequest,
    PromptChatApiTranscriptionResponse,
    PromptChatApiAttachmentRequest,
    PromptChatApiAttachmentResponse,
)
"""The models whose JSON Schema is exported.

Their dependencies are exported with them.
"""

__all__ = [
    "CONTRACT_MODELS",
    "LEGACY_KEY_RENAMES",
    "legacy_key_names",
    "PromptChatApiAttachment",
    "PromptChatApiAttachmentRequest",
    "PromptChatApiAttachmentResponse",
    "PromptChatApiSmarterAttachments",
    "PromptChatApiEnvelope",
    "PromptChatApiChatbotV1",
    "PromptChatApiConfig",
    "PromptChatApiConfigRequest",
    "PromptChatApiConfigResponse",
    "PromptChatApiConfigResponseV1",
    "PromptChatApiConfigV1",
    "PromptChatApiContentChoice",
    "PromptChatApiContentChoiceAnswer",
    "PromptChatApiContentChoiceOption",
    "PromptChatApiSmarterContentChoice",
    "PromptChatApiExperimentVariant",
    "PromptChatApiCart",
    "PromptChatApiCartLine",
    "PromptChatApiInterviewProgress",
    "PromptChatApiInterviewStatus",
    "PromptChatApiErrorBody",
    "PromptChatApiErrorResponse",
    "PromptChatApiFeedback",
    "PromptChatApiFeedbackRequest",
    "PromptChatApiFeedbackResponse",
    "PromptChatApiPickRequest",
    "PromptChatApiForgetRequest",
    "PromptChatApiSmarterForgotten",
    "PromptChatApiRecording",
    "PromptChatApiRecordingFormat",
    "PromptChatApiSmarterTranscript",
    "PromptChatApiTranscript",
    "PromptChatApiTranscriptionRequest",
    "PromptChatApiTranscriptionResponse",
    "PromptChatApiFeedbackSettings",
    "PromptChatApiSmarterFeedback",
    "PromptChatApiHistory",
    "PromptChatApiHistoryV1",
    "PromptChatApiMessage",
    "PromptChatApiMetaData",
    "PromptChatApiExtensionList",
    "PromptChatApiLambdaResponseV1",
    "PromptChatApiLLMClient",
    "PromptChatApiLLMClientExtension",
    "PromptChatApiLLMClientPlugin",
    "PromptChatApiOrmModel",
    "PromptChatApiPluginClass",
    "PromptChatApiPluginList",
    "PromptChatApiPluginMeta",
    "PromptChatApiLLMClientPluginV1",
    "PromptChatApiLLMClientExtensionV1",
    "PromptChatApiPluginListV1",
    "PromptChatApiExtensionListV1",
    "PromptChatApiProgressEvent",
    "PromptChatApiProgressEventType",
    "PromptChatApiProgressResult",
    "PromptChatApiProviderRequest",
    "PromptChatApiProviderRequestBody",
    "PromptChatApiAnthropicMessage",
    "PromptChatApiAnthropicRequest",
    "provider_request_api",
    "PromptChatApiCompletionV1",
    "PromptChatApiFailureV1",
    "PromptChatApiProviderErrorV1",
    "PromptChatApiPromptRequest",
    "PromptChatApiPromptResponse",
    "PromptChatApiPromptResponseV1",
    "PromptChatApiPromptResult",
    "PromptChatApiToolConfirmation",
    "PromptChatApiToolDecision",
    "PromptChatApiToolDecisionValue",
    "PromptChatApiListMetaData",
    "PromptChatApiSmarterCompletionV1",
    "PromptChatApiStyles",
    "PromptChatApiStyleSection",
    "PromptChatApiAudioPart",
    "PromptChatApiChoice",
    "PromptChatApiCompletion",
    "PromptChatApiContentPart",
    "PromptChatApiFilePart",
    "PromptChatApiFileRef",
    "PromptChatApiFunctionCall",
    "PromptChatApiImagePart",
    "PromptChatApiImageUrl",
    "PromptChatApiInputAudio",
    "PromptChatApiJournalMetadata",
    "PromptChatApiJson",
    "PromptChatApiLLMClientRequest",
    "PromptChatApiLLMClientRequestV1",
    "PromptChatApiPluginSelection",
    "PromptChatApiPromptPluginUsage",
    "PromptChatApiPromptToolCall",
    "PromptChatApiRefusalPart",
    "PromptChatApiTextPart",
    "PromptChatApiTokenDetails",
    "PromptChatApiToolCall",
    "PromptChatApiUsage",
]
