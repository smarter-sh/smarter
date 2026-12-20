"""Internal keys used in the prompt provider."""

SMARTER_SYSTEM_KEY_PREFIX = "smarter_"


class _InternalKeys:
    """Internal dict keys used in the prompt provider."""

    REQUEST_KEY = "request"
    RESPONSE_KEY = "response"
    TOOLS_KEY = "tools"
    CONFIRMATION_KEY = "confirmation"
    MESSAGES_KEY = "messages"
    PLUGINS_KEY = "plugins"
    MODEL_KEY = "model"
    API_URL = "api_url"
    API_KEY = "api_key"
    TEMPERATURE_KEY = "temperature"
    MAX_COMPLETION_TOKENS_KEY = "max_completion_tokens"
    TOOL_CHOICE = "tool_choice"
    REASONING_EFFORT_KEY = "reasoning_effort"

    SMARTER_PLUGIN_KEY = SMARTER_SYSTEM_KEY_PREFIX + "plugin"
    SMARTER_MCPCLIENT_KEY = SMARTER_SYSTEM_KEY_PREFIX + "mcpclient"
    SMARTER_EXTENSION_KEY = SMARTER_SYSTEM_KEY_PREFIX + "extension"
    SMARTER_VECTORSEARCH_KEY = SMARTER_SYSTEM_KEY_PREFIX + "vectorsearch"
    SMARTER_FEEDBACK_KEY = SMARTER_SYSTEM_KEY_PREFIX + "feedback"
    """A person's like or dislike of one of the LLM's messages, in the Smarter Chat api."""
    SMARTER_RESPONSE_KEY = "smarter"
    """A chat completion's Smarter section: the conversation's new messages, plugins and tools."""


__all__ = ["_InternalKeys"]
