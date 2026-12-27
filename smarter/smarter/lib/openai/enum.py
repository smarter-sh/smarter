"""
Constants of OpenAI's chat completions api: message keys and roles, tool definitions and reasoning efforts.

:class:`OpenAIMessageKeys` defines the keys and roles of chat messages, including the ones that Smarter adds. Code
refers to them through this class and never as string literals (ADR-031).

:class:`OpenAIToolCall` defines the keys and values of a tool definition, such as:

.. code-block:: python

    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get the current weather in a city.",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "required": ["city"],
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
    Return the role that a message type of the openai package declares in its ``Literal`` annotation.

    :param message_type: The ``TypedDict`` of the message, e.g. ``ChatCompletionUserMessageParam``.
    :param role_key: The key of the role.
    :returns: The role, e.g. ``user``.
    """
    hints = get_type_hints(message_type)
    (role,) = get_args(hints[role_key])
    return role


# pylint: disable=too-few-public-methods
class OpenAIMessageKeys:
    """
    The keys and roles of chat messages, both OpenAI's and Smarter's.

    The OpenAI roles are read from the type annotations of the openai package, and Smarter's own roles from
    :mod:`smarter_types.messages`, which the Smarter Python SDK also uses. A role that a new version of the openai
    package removes therefore causes an error on import. To type checkers, each OpenAI role is a ``ChatCompletionRole``,
    not a specific literal, so build messages with the functions of :mod:`smarter.lib.openai.messages`.

    The keys are defined as string literals, because type checkers accept ``message[key]`` only if ``key`` is a
    ``Final`` string with a known value. On import, the module verifies that each key exists in the corresponding
    message type of the openai package.
    """

    # the keys of an OpenAI message.
    MESSAGE_ROLE_KEY: Final = "role"
    MESSAGE_CONTENT_KEY: Final = "content"
    MESSAGE_NAME_KEY: Final = "name"
    TOOL_CALL_ID: Final = "tool_call_id"
    TOOL_CALLS_KEY: Final = "tool_calls"
    REFUSAL_KEY: Final = "refusal"
    TOOL_CALL_ID_KEY: Final = "id"
    """
    The key of a tool call's id in the ``tool_calls`` of an assistant message.

    The ``tool_call_id`` of the corresponding tool message has the same value.
    """

    # the roles of the OpenAI protocol.
    DEVELOPER_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionDeveloperMessageParam, MESSAGE_ROLE_KEY)
    SYSTEM_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionSystemMessageParam, MESSAGE_ROLE_KEY)
    USER_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionUserMessageParam, MESSAGE_ROLE_KEY)
    ASSISTANT_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionAssistantMessageParam, MESSAGE_ROLE_KEY)
    TOOL_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionToolMessageParam, MESSAGE_ROLE_KEY)
    FUNCTION_MESSAGE_KEY: Final[ChatCompletionRole] = _role_of(ChatCompletionFunctionMessageParam, MESSAGE_ROLE_KEY)
    """
    The role of a function message.

    OpenAI has deprecated it in favor of tool messages, and Smarter doesn't send it.
    """

    # Smarter's own roles, which Smarter Chat displays, and which are never sent to an LLM. They are read
    # from smarter_types, which declares each one as the Literal of its message type's role.
    SMARTER_MESSAGE_KEY: Final = SMARTER_NOTE_ROLE
    """The role of a note about the processing of a prompt, which Smarter Chat displays in sandbox mode."""
    SMARTER_ERROR_KEY: Final = SMARTER_ERROR_ROLE
    """The role of a message that reports the error of a failed prompt."""

    # Smarter's own keys, which are never sent to an LLM.
    SMARTER_IS_NEW_KEY: Final = "smarter_is_new"
    """Whether the message was added to the thread by the current prompt."""
    SMARTER_MESSAGE_ID_KEY: Final = "smarter_message_id"
    """The id of an assistant message, to which feedback on the message refers."""
    SMARTER_SENT_AT_KEY: Final = "smarter_sent_at"
    """The time at which the message was added to the thread, in ISO 8601 format."""
    SMARTER_USAGE_KEY: Final = "smarter_usage"
    """
    The token usage of the completion that produced an assistant message with tool calls.

    It is used to charge for a tool call that is executed in a later request, after a person has approved it.
    """
    SMARTER_SOURCE_KEY: Final = SMARTER_SOURCE_KEY
    """The source of a note, e.g. ``interview``, which determines how Smarter Chat displays it."""
    SMARTER_CONTEXT_KEY: Final = "smarter_context"
    """
    The size of the request that produced an assistant message, in characters and in prompt tokens.

    The harness uses it to estimate the number of characters per token in the conversation.
    """
    SMARTER_COMPACTION_KEY: Final = "smarter_compaction"
    """
    The compaction record of a note that announces a compaction.

    The record contains the summary that replaces the older messages of a long conversation in requests to the provider.
    See :mod:`smarter.apps.backoffice.harness.base.compaction`.
    """

    SMARTER_ATTACHMENTS_KEY: Final = "smarter_attachments"
    """
    The files attached to a user message, for display in Smarter Chat.

    The text that is sent to the LLM is part of the message's content. See
    :mod:`smarter.apps.backoffice.llmtool.attachments`.
    """

    all_openai_roles: Final = frozenset(get_args(ChatCompletionRole))
    """The roles defined by the openai package's ``ChatCompletionRole``."""

    smarter_roles: Final = SMARTER_ROLES
    """The roles that Smarter adds, whose messages are never sent to an LLM."""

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
    """The roles that a client may use in the messages of a request."""

    all_roles: Final = all_openai_roles | smarter_roles
    """All roles that can occur in the thread of a conversation."""


_OPENAI_ROLE_CONSTANTS = (
    OpenAIMessageKeys.DEVELOPER_MESSAGE_KEY,
    OpenAIMessageKeys.SYSTEM_MESSAGE_KEY,
    OpenAIMessageKeys.USER_MESSAGE_KEY,
    OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY,
    OpenAIMessageKeys.TOOL_MESSAGE_KEY,
    OpenAIMessageKeys.FUNCTION_MESSAGE_KEY,
)
"""The OpenAI roles that :class:`OpenAIMessageKeys` defines, which a unit test compares with ``ChatCompletionRole``."""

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
The values of the ``reasoning_effort`` parameter of the chat completions api, in ascending order.

The supported values depend on the model. Models without reasoning reject the parameter. See
:mod:`smarter.lib.openai.model_quirks`.
"""

OPENAI_REASONING_EFFORTS: tuple[str, ...] = get_args(OpenAIReasoningEffort)
"""The values of :data:`OpenAIReasoningEffort`, in ascending order."""


class OpenAIToolCall(SmarterEnumAbstract):
    """The keys and values of a tool definition."""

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
        Return the values of all members except ``DEFAULT``.

        :returns: The values.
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
    """The types of tools that OpenAI defines."""

    FUNCTION = "function"
    CODE_INTERPRETER = "code_interpreter"
    RETRIEVAL = "retrieval"
