"""
OpenAI's models that Smarter knows: the chat models and the embedding models.

:data:`VALID_CHAT_COMPLETION_MODELS` lists OpenAI's chat models that aren't deprecated, which a plugin manifest's
``spec.prompt.model`` is validated against, and which the model capability table
(:mod:`smarter.lib.openai.model_capabilities`) describes. :data:`VALID_EMBEDDING_MODELS` lists its embedding models.
Both lists are reviewed by hand against OpenAI's models and deprecations, and each says when it was last reviewed.
"""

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
"""
OpenAI's chat models: those that its v1/chat/completions endpoint accepts, and that are not deprecated.

A plugin manifest's ``spec.prompt.model`` must be one of them. A model's alias, e.g. ``gpt-5`` or ``o3``, is removed
when all of its dated snapshots are deprecated. Models that only the Responses API serves, such as ``gpt-5.5-pro``, are
not chat models, nor are the audio, image, realtime, moderation and embedding models.

The list was last reviewed on 2026-10-04, against https://api.openai.com/v1/models and
https://developers.openai.com/api/docs/deprecations.
"""

VALID_EMBEDDING_MODELS = [
    "text-embedding-3-large",
    "text-embedding-3-small",
    "text-embedding-ada-002",
]
"""OpenAI's embedding models that are not deprecated, last reviewed on 2026-10-04."""
