"""Constants for the OpenAI provider."""


# pylint: disable=too-few-public-methods
class OpenAIObjectTypes:
    """V1 API Object Types (replace OpeanAIEndPoint)."""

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
    """
    A class representing an endpoint for the OpenAI API.

    Attributes:
        api_key (str): The API key to use for authentication.
        endpoint (str): The URL of the OpenAI API endpoint.
    """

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
