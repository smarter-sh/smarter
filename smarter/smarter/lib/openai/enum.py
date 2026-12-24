"""
Enumerations of the keys and values of OpenAI's chat messages, with Smarter's additions to them, of its function.

calling tool definitions, and of its reasoning efforts.

Smarter names a message's keys and roles by :class:`OpenAIMessageKeys`, everywhere, never by their strings: the
OpenAI protocol's own, and the ones that Smarter adds to a conversation's thread, in one place. See ADR-031.

A tool definition looks like this, e.g. as a plugin builds it:

.. code-block:: python

    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get the current weather in a city.",
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": [],
            },
        },
    }
"""

from typing import Final, Literal, get_args, get_type_hints

from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionDeveloperMessageParam,
    ChatCompletionFunctionMessageParam,
    ChatCompletionMessageToolCallParam,
    ChatCompletionRole,
    ChatCompletionSystemMessageParam,
    ChatCompletionToolMessageParam,
    ChatCompletionUserMessageParam,
)
from smarter_types.messages import (
    SMARTER_ERROR_ROLE,
    SMARTER_NOTE_ROLE,
    SMARTER_ROLES,
    SMARTER_SOURCE_KEY,
)

from smarter.common.enum import SmarterEnumAbstract


def _role_of(message_type: type, role_key: str) -> ChatCompletionRole:
    """
    Return the role of one of the openai package's message types, as its own ``Literal`` declares it.

    :param message_type: The message's TypedDict, e.g. ``ChatCompletionUserMessageParam``.
    :param role_key: The key of a message's role.
    :returns: The role, e.g. ``user``.
    """
    hints = get_type_hints(message_type)
    (role,) = get_args(hints[role_key])
    return role


# pylint: disable=too-few-public-methods
class OpenAIMessageKeys:
    """
    The keys and roles of a chat message: the OpenAI protocol's, and Smarter's additions to it.

    Every message of a conversation's thread is an OpenAI message, or one of Smarter's own, and code
    names its keys and roles by these constants, never by their strings.

    The OpenAI roles are read from the openai package's own message types (e.g. the ``Literal`` of
    ``ChatCompletionUserMessageParam``'s ``role``), and :attr:`all_openai_roles` from its
    ``ChatCompletionRole``, so a role that openai renames or drops fails on import, not in a request.
    Type checkers see each of them as any ``ChatCompletionRole``, so an openai message is built only by
    the builders of :mod:`smarter.lib.openai.messages`, which know which one it is. Smarter's own roles
    are read the same way, from the message types of :mod:`smarter_types.messages`, which the platform
    shares with the Smarter Python SDK.

    The keys are the field names of openai's TypedDicts, which no type of the package holds as a
    value, and type checkers accept ``message[key]`` only for a ``Final`` string that they can read.
    So they are spelled here, once, and the module checks on import that each one is still a field of
    its openai type.
    """

    # the keys of an OpenAI message.
    MESSAGE_ROLE_KEY: Final = "role"
    MESSAGE_CONTENT_KEY: Final = "content"
    MESSAGE_NAME_KEY: Final = "name"
    TOOL_CALL_ID: Final = "tool_call_id"
    TOOL_CALLS_KEY: Final = "tool_calls"
    REFUSAL_KEY: Final = "refusal"
    TOOL_CALL_ID_KEY: Final = "id"
    """The id of a tool call, in an assistant message's ``tool_calls``, which a tool message's ``tool_call_id`` names."""

    # the roles of the OpenAI protocol.
    DEVELOPER_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionDeveloperMessageParam, MESSAGE_ROLE_KEY)
    SYSTEM_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionSystemMessageParam, MESSAGE_ROLE_KEY)
    USER_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionUserMessageParam, MESSAGE_ROLE_KEY)
    ASSISTANT_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionAssistantMessageParam, MESSAGE_ROLE_KEY)
    TOOL_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionToolMessageParam, MESSAGE_ROLE_KEY)
    FUNCTION_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionFunctionMessageParam, MESSAGE_ROLE_KEY)
    """Deprecated by OpenAI, in favor of tool messages.

    Smarter never sends one.
    """

    # Smarter's own roles, which Smarter Chat displays, and which are never sent to an LLM. They are read
    # from smarter_types, which declares each one as the Literal of its message type's role.
    SMARTER_MESSAGE_KEY: Final = SMARTER_NOTE_ROLE
    """A note about what the backend did, which Smarter Chat displays in sandbox mode."""
    SMARTER_ERROR_KEY: Final = SMARTER_ERROR_ROLE
    """A failed prompt's error, which Smarter Chat displays."""

    # Smarter's own keys, which are never sent to an LLM.
    SMARTER_IS_NEW_KEY: Final = "smarter_is_new"
    """Whether the current prompt added the message to the thread."""
    SMARTER_MESSAGE_ID_KEY: Final = "smarter_message_id"
    """The id of an assistant message, which a person's like or dislike of it names."""
    SMARTER_SENT_AT_KEY: Final = "smarter_sent_at"
    """When the message was added to the thread, in ISO 8601, which Smarter Chat displays."""
    SMARTER_USAGE_KEY: Final = "smarter_usage"
    """The token counts of the model call that wrote an assistant message that calls tools, with which a tool call.

    that waited for the person, and ran in a later request, is charged.
    """
    SMARTER_SOURCE_KEY: Final = SMARTER_SOURCE_KEY
    """What wrote a note, e.g. ``interview``, which Smarter Chat displays in a style of its own."""
    SMARTER_CONTEXT_KEY: Final = "smarter_context"
    """The size of the request that wrote an assistant message.

    It holds the request's characters, and the prompt tokens that the provider counted for them, from which the
    harness learns how many characters a token of the conversation holds.
    """
    SMARTER_COMPACTION_KEY: Final = "smarter_compaction"
    """The record of a compaction, on the note that announces it.

    It says what the requests send in place of the older messages of a long conversation. See
    :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction`.
    """

    SMARTER_ATTACHMENTS_KEY: Final = "smarter_attachments"
    """The files that a person attached to their message, which Smarter Chat displays.

    The message's content holds what the LLM reads of them. See :mod:`smarter.apps.backoffice.llmtool.attachments`.
    """

    all_openai_roles: Final = frozenset(get_args(ChatCompletionRole))
    """Every role of the OpenAI protocol, as the openai package defines them in ``ChatCompletionRole``."""

    smarter_roles: Final = SMARTER_ROLES
    """Smarter's own roles, which are never sent to an LLM."""

    client_roles: Final = frozenset(
        (
            SYSTEM_MESSAGE_KEY,
            USER_MESSAGE_KEY,
            ASSISTANT_MESSAGE_KEY,
            TOOL_MESSAGE_KEY,
            SMARTER_MESSAGE_KEY,
            SMARTER_ERROR_KEY,
        )
    )
    """The roles that a client may send in a thread: the OpenAI roles that Smarter supports, and Smarter's own."""

    all_roles: Final = all_openai_roles | smarter_roles
    """Every role of a conversation's thread: the OpenAI protocol's, and Smarter's."""


_OPENAI_ROLE_CONSTANTS = (
    OpenAIMessageKeys.DEVELOPER_MESSAGE_KEY,
    OpenAIMessageKeys.SYSTEM_MESSAGE_KEY,
    OpenAIMessageKeys.USER_MESSAGE_KEY,
    OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY,
    OpenAIMessageKeys.TOOL_MESSAGE_KEY,
    OpenAIMessageKeys.FUNCTION_MESSAGE_KEY,
)
"""The OpenAI roles that have a constant, which a test compares with ``ChatCompletionRole``."""

_OPENAI_KEY_CONSTANTS = (
    (OpenAIMessageKeys.MESSAGE_ROLE_KEY, ChatCompletionUserMessageParam),
    (OpenAIMessageKeys.MESSAGE_CONTENT_KEY, ChatCompletionUserMessageParam),
    (OpenAIMessageKeys.MESSAGE_NAME_KEY, ChatCompletionUserMessageParam),
    (OpenAIMessageKeys.TOOL_CALL_ID, ChatCompletionToolMessageParam),
    (OpenAIMessageKeys.TOOL_CALLS_KEY, ChatCompletionAssistantMessageParam),
    (OpenAIMessageKeys.REFUSAL_KEY, ChatCompletionAssistantMessageParam),
    (OpenAIMessageKeys.TOOL_CALL_ID_KEY, ChatCompletionMessageToolCallParam),
)
for _key, _message_type in _OPENAI_KEY_CONSTANTS:
    _fields = _message_type.__required_keys__ | _message_type.__optional_keys__
    if _key not in _fields:
        raise ImportError(f"openai's {_message_type.__name__} no longer has the key {_key!r}")


OpenAIReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh"]
"""
The values of the chat completions api's ``reasoning_effort``, from the least reasoning to the most.

Each reasoning model supports some of them: e.g. gpt-6-luna supports 'none' to 'xhigh' but not
'minimal', and gpt-6.1-sol doesn't support 'none'. Models that don't reason, such as gpt-4o, reject
the parameter altogether. See :mod:`smarter.lib.openai.model_quirks`.
"""

OPENAI_REASONING_EFFORTS: tuple[str, ...] = get_args(OpenAIReasoningEffort)
"""The values of :data:`OpenAIReasoningEffort`, in order."""


class OpenAIToolCall(SmarterEnumAbstract):
    """Enum for OpenAI function calling types."""

    TYPE = "type"
    FUNCTION = "function"
    NAME = "name"
    DESCRIPTION = "description"
    DEFAULT = "default"
    PARAMETERS = "parameters"
    OBJECT = "object"
    PROPERTIES = "properties"
    REQUIRED = "required"

    @classmethod
    def all(cls) -> list[str]:
        """
        Return the values of the members that a tool definition uses: every member except ``DEFAULT``.

        :returns: The values, as :meth:`SmarterEnumAbstract.all` returns them.
        """
        members = [
            cls.TYPE,
            cls.FUNCTION,
            cls.NAME,
            cls.DESCRIPTION,
            cls.PARAMETERS,
            cls.OBJECT,
            cls.PROPERTIES,
            cls.REQUIRED,
        ]
        return [member.value for member in members]


class OpenAIToolTypes(SmarterEnumAbstract):
    """Enum for OpenAI tool types."""

    FUNCTION = "function"
    CODE_INTERPRETER = "code_interpreter"
    RETRIEVAL = "retrieval"
