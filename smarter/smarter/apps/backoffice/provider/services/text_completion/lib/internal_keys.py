"""
The names of the keys of the dictionaries that a prompt passes around inside Smarter.

The harness keeps a prompt's requests and responses, and the journal records them, as dictionaries:
:class:`_InternalKeys` names their keys, e.g. ``request``, ``messages``, ``tools``, ``model``, and the keys of Smarter's
own fields, which start with ``smarter_``, e.g. which plugin, MCP client, Extension or Vectorsearch a tool belongs
to. One name for each key keeps every reader and writer of these dictionaries in step.
"""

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
    RESPONSE_FORMAT_KEY = "response_format"

    SMARTER_PLUGIN_KEY = SMARTER_SYSTEM_KEY_PREFIX + "plugin"
    SMARTER_MCPCLIENT_KEY = SMARTER_SYSTEM_KEY_PREFIX + "mcpclient"
    SMARTER_EXTENSION_KEY = SMARTER_SYSTEM_KEY_PREFIX + "extension"
    SMARTER_VECTORSEARCH_KEY = SMARTER_SYSTEM_KEY_PREFIX + "vectorsearch"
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
    """A person's answer to one of them."""
    SMARTER_ATTACHMENTS_KEY = SMARTER_SYSTEM_KEY_PREFIX + "attachments"
    """The files that a person attaches to a message, in the Smarter Chat api."""
    SMARTER_REMOVE_ATTACHMENT_KEY = SMARTER_SYSTEM_KEY_PREFIX + "remove_attachment"
    """A file that a person removes from a message before they send it."""
    SMARTER_FORGET_ME_KEY = SMARTER_SYSTEM_KEY_PREFIX + "forget_me"
    """A visitor's request that the LLMClient delete their profile, in the Smarter Chat api."""
    SMARTER_RESPONSE_KEY = "smarter"
    """A chat completion's Smarter section: the conversation's new messages, plugins and tools."""


__all__ = ["_InternalKeys"]
