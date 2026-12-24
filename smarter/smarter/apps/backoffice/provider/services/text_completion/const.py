"""
Constants of OpenAI's api: the object types and endpoints that Smarter's validators accept, and OpenAI's models.

:class:`OpenAIObjectTypes` and :class:`OpenAIEndPoint` are the values that
:mod:`smarter.apps.backoffice.provider.services.text_completion.validators` accepts for an object type and an
endpoint: chat completions only, since ``openai`` 1.0 serves the rest through its own clients.
:data:`VALID_CHAT_COMPLETION_MODELS` lists OpenAI's chat models that aren't deprecated, which a plugin manifest's
``spec.prompt.model`` is validated against, and which the model capability table
(:mod:`smarter.lib.openai.model_capabilities`) describes. :data:`VALID_EMBEDDING_MODELS` lists its embedding models.
Both lists are reviewed by hand against OpenAI's models and deprecations, as the comments above them say.
"""


# pylint: disable=too-few-public-methods
class OpenAIObjectTypes:
    """The object types of OpenAI's api that Smarter accepts: the chat completion only."""

    ChatCompletion = "prompt.completion"

    # removed in openai>=1.0.0 - see the README at https://github.com/openai/openai-python for the API.
    # -------------------------------------------------------------------------
    # Embedding = "embedding"
    # Audio = "audio"
    # Image = "image"
    # Models = "models"
    # Moderation = "moderation"
    all_object_types = [ChatCompletion]


# pylint: disable=too-few-public-methods
class OpenAIEndPoint:
    """The endpoints of OpenAI's api that Smarter accepts, relative to a Provider's base url: chat completions only."""

    ChatCompletion = "prompt/completions"

    # removed in openai>=1.0.0 - see the README at https://github.com/openai/openai-python for the API.
    # -------------------------------------------------------------------------
    # Moderation = openai.Moderation.__name__  # type: ignore[assignment]
    # Image = openai.Image.__name__  # type: ignore[assignment]
    # Audio = openai.Audio.__name__  # type: ignore[assignment]
    # Models = openai.Model.__name__  # type: ignore[assignment]
    all_endpoints = [ChatCompletion]


# OpenAI's chat models: the models that its v1/chat/completions endpoint accepts, and that are not
# deprecated. Plugin manifests' spec.prompt.model is validated against this list. Reviewed 2026-10-04
# against https://api.openai.com/v1/models, and https://developers.openai.com/api/docs/deprecations.
# A model alias is removed when all of its dated snapshots are deprecated, e.g. gpt-5 and o3. Models
# that only the Responses API serves, such as gpt-5.5-pro, and audio, image, realtime, moderation and
# embedding models, are not chat models.
VALID_CHAT_COMPLETION_MODELS = [
    "chat-latest",
    "gpt-4.1",
    "gpt-4.1-2025-04-14",
    "gpt-4.1-mini",
    "gpt-4.1-mini-2025-04-14",
    "gpt-4o",
    "gpt-4o-2024-08-06",
    "gpt-4o-2024-11-20",
    "gpt-4o-mini",
    "gpt-4o-mini-2024-07-18",
    "gpt-5-search-api",
    "gpt-5-search-api-2025-10-14",
    "gpt-5.2",
    "gpt-5.2-2025-12-11",
    "gpt-5.4",
    "gpt-5.4-2026-03-05",
    "gpt-5.4-mini",
    "gpt-5.4-mini-2026-03-17",
    "gpt-5.5",
    "gpt-5.5-2026-04-23",
    "gpt-5.6-luna",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-6-astra",
    "gpt-6-luna",
    "gpt-6-sol",
    "gpt-6.1-sol",
]

# OpenAI's embedding models that are not deprecated. Reviewed 2026-10-04, as above.
VALID_EMBEDDING_MODELS = [
    "text-embedding-3-large",
    "text-embedding-3-small",
    "text-embedding-ada-002",
]
