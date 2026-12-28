"""
The names of the keys of the dictionaries that a prompt passes around inside Smarter.

The harness keeps a prompt's requests and responses, and the journal records them, as dictionaries:
:class:`_InternalKeys` names their keys, e.g. ``request``, ``messages``, ``tools``, ``model``, and the keys of Smarter's
own fields, which start with ``smarter_``, e.g. which plugin, MCP client, Extension or Vectorsearch a tool belongs
to. One name for each key keeps every reader and writer of these dictionaries in step.
"""

SMARTER_SYSTEM_KEY_PREFIX = "smarter_"
"""How the name of each of Smarter's own fields starts, which keeps it apart from a field of the LLM provider's api."""


class _InternalKeys:
    """
    The keys of the dictionaries that hold a prompt's requests, responses and tool calls inside Smarter.

    The first group names the fields of a request as the harness records it. The second, which starts with
    :data:`SMARTER_SYSTEM_KEY_PREFIX`, names the fields that Smarter adds: what a tool belongs to, and the parts of the
    Smarter Chat api that OpenAI's format has no place for.
    """

    REQUEST_KEY = "request"
    """The request that was sent to the LLM provider."""

    RESPONSE_KEY = "response"
    """The LLM provider's response."""

    TOOLS_KEY = "tools"
    """The tools that a request offers the LLM."""

    CONFIRMATION_KEY = "confirmation"
    """A tool call that waits for a person's confirmation, or the person's answer to it."""

    MESSAGES_KEY = "messages"
    """The messages of a request."""

    PLUGINS_KEY = "plugins"
    """The plugins of a prompt."""

    MODEL_KEY = "model"
    """The name of the model."""

    API_URL = "api_url"
    """The base url of the LLM provider's api."""

    API_KEY = "api_key"
    """The LLM provider's API key, which is masked before it is recorded."""

    TEMPERATURE_KEY = "temperature"
    """The sampling temperature."""

    MAX_COMPLETION_TOKENS_KEY = "max_completion_tokens"
    """The most tokens that the answer may have."""

    TOOL_CHOICE = "tool_choice"
    """Whether the LLM may, must or must not call a tool."""

    REASONING_EFFORT_KEY = "reasoning_effort"
    """How much a reasoning model reasons before it answers."""

    RESPONSE_FORMAT_KEY = "response_format"
    """The format that the answer must have, e.g. a JSON Schema."""

    SMARTER_PLUGIN_KEY = SMARTER_SYSTEM_KEY_PREFIX + "plugin"
    """The plugin that a tool belongs to."""

    SMARTER_MCPCLIENT_KEY = SMARTER_SYSTEM_KEY_PREFIX + "mcpclient"
    """The MCPClient that a tool belongs to."""

    SMARTER_EXTENSION_KEY = SMARTER_SYSTEM_KEY_PREFIX + "extension"
    """The Extension that a tool belongs to."""

    SMARTER_VECTORSEARCH_KEY = SMARTER_SYSTEM_KEY_PREFIX + "vectorsearch"
    """The Vectorsearch that a tool belongs to."""

    SMARTER_FEEDBACK_KEY = SMARTER_SYSTEM_KEY_PREFIX + "feedback"
    """A person's like or dislike of one of the LLM's messages, in the Smarter Chat api."""
    SMARTER_CONTENT_CHOICE_KEY = SMARTER_SYSTEM_KEY_PREFIX + "content_choice"
    """A question of the LLM's that has options to pick from, in the Smarter Chat api."""
    SMARTER_INTERVIEW_KEY = SMARTER_SYSTEM_KEY_PREFIX + "interview"
    """How far a person is through the LLMClient's Interview, in the Smarter Chat api."""
    SMARTER_EXPERIMENT_KEY = SMARTER_SYSTEM_KEY_PREFIX + "experiment"
    """The variant of the LLMClient's A/B test that answered, in the Smarter Chat api."""
    SMARTER_PROVIDER_REQUEST_KEY = SMARTER_SYSTEM_KEY_PREFIX + "provider_request"
    """The conversation as the request body that Smarter sends to the LLM provider, in the workbench only."""
    SMARTER_CONTENT_CHOICE_ANSWER_KEY = SMARTER_SYSTEM_KEY_PREFIX + "content_choice_answer"
    """A person's answer to a question of the LLM's that has options, in the Smarter Chat api."""
    SMARTER_ATTACHMENTS_KEY = SMARTER_SYSTEM_KEY_PREFIX + "attachments"
    """The files that a person attaches to a message, in the Smarter Chat api."""
    SMARTER_REMOVE_ATTACHMENT_KEY = SMARTER_SYSTEM_KEY_PREFIX + "remove_attachment"
    """A file that a person removes from a message before they send it."""
    SMARTER_FORGET_ME_KEY = SMARTER_SYSTEM_KEY_PREFIX + "forget_me"
    """A visitor's request that the LLMClient delete their profile, in the Smarter Chat api."""
    SMARTER_RESPONSE_KEY = "smarter"
    """A chat completion's Smarter section: the conversation's new messages, plugins and tools."""


__all__ = ["_InternalKeys"]
