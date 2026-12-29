"""
Compare texts by meaning: the similarity of their embeddings.

A ``semantic`` Guardrail compares a message with its reference texts, and a ``semantic_router`` Orchestrator compares
an objective with each LLMClient's example prompts. Both embed the text with an LLM provider's embedding model,
and take the cosine similarity with each reference text's embedding. The reference texts change only with their
manifest, so their embeddings are cached, and each request embeds only its own text.

.. code-block:: python

    embedder = ProviderEmbedder.for_user(DEFAULT_EMBEDDING_PROVIDER, "someone")
    references = ["How do I get a refund?", "Why was I charged twice?"]
    vectors = reference_embeddings(embedder.embed, embedder.locator, DEFAULT_EMBEDDING_MODEL, references)
    [vector] = embedder.embed(["My invoice is wrong."], DEFAULT_EMBEDDING_MODEL)
    match = best_match(vector, vectors, references)
    match.score, match.reference
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Optional

import openai
from cache_results import cache_results
from openai.types.create_embedding_response import Usage

from smarter.apps.backoffice.provider.egress import provider_http_client
from smarter.apps.backoffice.provider.models import (
    Provider,
    get_cached_active_provider_for_user,
)
from smarter.common.exceptions import SmarterException

REFERENCE_CACHE_TTL = 60 * 60 * 24 * 7
"""Seconds to cache the embeddings of reference texts."""

EMBEDDING_TIMEOUT = 15.0
"""Seconds to wait for an LLM provider's embeddings."""

EmbedFunction = Callable[[list[str], str], list[list[float]]]
"""A function that embeds texts with a model, and returns one vector per text, in order."""


class SemanticError(SmarterException):
    """Texts that could not be embedded, or compared."""


@dataclass
class SemanticMatch:
    """
    The reference text that is most similar to a text.

    :ivar score: Their cosine similarity, from -1 to 1.
    :ivar reference: The reference text.
    """

    score: float
    reference: str


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """
    Return the cosine similarity of two vectors, or 0.0 if either has no magnitude.

    :param a: A vector.
    :param b: Another vector.
    :returns: The similarity, from -1 to 1.
    :raises SemanticError: If the vectors have different lengths.
    """
    if len(a) != len(b):
        raise SemanticError("The embeddings of a text and a reference text have different dimensions.")
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def reference_embeddings(embed: EmbedFunction, source: str, model: str, references: list[str]) -> list[list[float]]:
    """
    Return the embeddings of reference texts, in order, from the cache when it holds them.

    They are cached for :data:`REFERENCE_CACHE_TTL` seconds, by the source, the model and the texts. The source is
    part of the key because a model's name doesn't identify it: anyone may create a Provider whose model has the
    name of another's, and its vectors must never be another Provider's.

    :param embed: Embeds the texts when the cache doesn't hold them.
    :param source: The record locator of the Provider that embeds them.
    :param model: The embedding model.
    :param references: The reference texts.
    :returns: One embedding per reference text.
    :raises SemanticError: If ``embed`` returns the wrong number of vectors.
    """

    @cache_results(timeout=REFERENCE_CACHE_TTL)
    def get_cached_reference_embeddings(
        source: str, model: str, references: list[str]  # pylint: disable=unused-argument
    ) -> list[list[float]]:
        """
        Embed the reference texts.

        The vectors are cached.

        :param source: The record locator of the Provider, which is part of the cache key.
        :param model: The embedding model.
        :param references: The reference texts.
        :returns: One vector per text.
        :raises SemanticError: If ``embed`` returns the wrong number of vectors, which isn't cached.
        """
        # raises rather than returns, so that a bad response is never cached.
        return embed_exactly(embed, model, references)

    return get_cached_reference_embeddings(source, model, references)


def embed_exactly(embed: EmbedFunction, model: str, texts: list[str]) -> list[list[float]]:
    """
    Embed texts, and check that there is one vector for each.

    :param embed: Embeds the texts.
    :param model: The embedding model.
    :param texts: The texts.
    :returns: One embedding per text.
    :raises SemanticError: If there isn't.
    """
    vectors = embed(texts, model)
    if len(vectors) != len(texts):
        raise SemanticError("The embeddings call returned the wrong number of vectors.")
    return vectors


def best_match(vector: list[float], reference_vectors: list[list[float]], references: list[str]) -> SemanticMatch:
    """
    Return the reference text that is most similar to a text, the first one if several are.

    :param vector: The text's embedding.
    :param reference_vectors: The reference texts' embeddings.
    :param references: The reference texts, in the same order.
    :returns: The match.
    :raises SemanticError: If there are no reference texts, or their embeddings have other dimensions.
    """
    best: Optional[SemanticMatch] = None
    for reference_vector, reference in zip(reference_vectors, references):
        score = cosine_similarity(vector, reference_vector)
        if best is None or score > best.score:
            best = SemanticMatch(score=score, reference=reference)
    if best is None:
        raise SemanticError("There are no reference texts to compare with.")
    return best


def create_embeddings(client: openai.OpenAI, model: str, texts: list[str]) -> tuple[list[list[float]], Optional[Usage]]:
    """
    Embed texts with an OpenAI-compatible API's embeddings endpoint.

    :param client: The API's client.
    :param model: The embedding model.
    :param texts: The texts.
    :returns: One vector per text, in the order of ``texts``, and the call's usage, or None if it reports none.
    :raises openai.OpenAIError: If the call fails.
    """
    response = client.embeddings.create(model=model, input=texts)
    items_in_order = sorted(response.data, key=lambda item: item.index)
    vectors = [list(item.embedding) for item in items_in_order]
    usage = getattr(response, "usage", None)
    return vectors, usage


class ProviderEmbedder:
    """
    Embeds texts with a Provider's OpenAI-compatible API, and counts the tokens of its calls.

    :param provider: The Provider.
    :raises SemanticError: If it has no API key.
    """

    def __init__(self, provider: Provider):
        api_key = provider.api_key.get_secret() if provider.api_key else None
        if not api_key:
            raise SemanticError(f"The LLM provider '{provider.name}' has no API key.")
        self.provider_name: str = provider.name
        self.locator: str = provider.record_locator
        self.prompt_tokens = 0
        self.total_tokens = 0
        # a custom Provider's host is called through the tool worker (ADR-038): see smarter.apps.backoffice.provider.egress.
        self._client = openai.OpenAI(
            api_key=api_key,
            base_url=provider.base_url or None,
            timeout=EMBEDDING_TIMEOUT,
            max_retries=1,
            http_client=provider_http_client(),
        )

    @classmethod
    def for_user(cls, provider_name: str, username: str) -> "ProviderEmbedder":
        """
        Return an embedder for a Provider, as a user may read it.

        :param provider_name: The Provider's name.
        :param username: The user's username.
        :returns: The embedder.
        :raises SemanticError: If there is no such active Provider that the user may read, or it has no API key.
        """
        provider = get_cached_active_provider_for_user(provider_name, username)
        if provider is None:
            raise SemanticError(f"The LLM provider '{provider_name}' was not found.")
        return cls(provider)

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        """
        Embed texts, and add the call's tokens to this embedder's.

        :param texts: The texts.
        :param model: The embedding model.
        :returns: One vector per text, in order.
        :raises SemanticError: If the call fails.
        """
        try:
            vectors, usage = create_embeddings(self._client, model, texts)
        except openai.OpenAIError as e:
            # the provider's message may quote the request, so only the kind of the error is named.
            raise SemanticError(f"The embeddings call failed: {type(e).__name__}.") from e
        if usage is not None:
            self.prompt_tokens += usage.prompt_tokens
            self.total_tokens += usage.total_tokens
        return vectors


__all__ = [
    "EmbedFunction",
    "ProviderEmbedder",
    "SemanticError",
    "SemanticMatch",
    "best_match",
    "cosine_similarity",
    "create_embeddings",
    "embed_exactly",
    "reference_embeddings",
]
