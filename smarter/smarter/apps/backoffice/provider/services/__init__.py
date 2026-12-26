"""
The services that send a Provider's models their work: chat completions and embeddings.

- :mod:`.text_completion`: chat completions: the apis that the providers speak, and a conversation's types;
- :mod:`.embedding`: the embedding service of a Provider's model, and :func:`~.embedding.get_embedding_service`;
- :mod:`.semantic`: the guardrails' embeddings of short texts.

Import from those modules; this package exports nothing of its own.
"""
