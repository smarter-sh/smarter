"""
The ``semantic`` strategy, which triggers when a text means about the same as a reference text.

It compares the embedding of the text with those of the Guardrail's ``referenceTexts``, by cosine similarity, and
triggers when the best similarity reaches the Guardrail's ``threshold``. The reference texts' embeddings are cached, so
that each prompt embeds only its own text.
"""

from smarter.apps.backoffice.guardrail.manifest.models.guardrail.const import (
    DEFAULT_EMBEDDING_MODEL,
)
from smarter.apps.backoffice.guardrail.services.exceptions import (
    GuardrailConfigError,
    GuardrailProviderError,
)
from smarter.apps.backoffice.provider.services.semantic import (
    SemanticError,
    SemanticMatch,
    best_match,
    embed_exactly,
    reference_embeddings,
)

from .base import BaseGuardrailStrategy, StrategyContext, StrategyMatch
from .clients import GuardrailClient, get_client


def most_similar_reference(client: GuardrailClient, model: str, text: str, references: list[str]) -> SemanticMatch:
    """
    Return the reference text whose embedding is most similar to a text's.

    :param client: The client of the Guardrail's LLM provider, which embeds the texts.
    :param model: The embedding model.
    :param text: The text.
    :param references: The reference texts, whose embeddings are cached.
    :returns: The most similar one, and its similarity.
    :raises SemanticError: If the embeddings call returns the wrong number of vectors.
    """

    def embed(texts: list[str], model: str) -> list[list[float]]:
        """
        Embed texts with the Guardrail's client.

        :param texts: The texts.
        :param model: The embedding model.
        :returns: One vector per text.
        """
        return client.embed(texts, model=model)

    reference_vectors = reference_embeddings(embed, client.provider_locator, model, references)
    [vector] = embed_exactly(embed, model, [text])
    return best_match(vector, reference_vectors, references)


class SemanticStrategy(BaseGuardrailStrategy):
    """Match a text segment by its embedding's similarity to reference texts."""

    def evaluate(self, *, segment, guardrail, context: StrategyContext) -> StrategyMatch:
        """
        Compare the segment's embedding with each reference text's embedding.

        Calls the Guardrail's LLM provider to embed the segment; reference embeddings are cached.

        :param segment: The text segment.
        :param guardrail: The Guardrail, which supplies the strategy's configuration.
        :param context: Ambient evaluation context. Unused.
        :returns: A match triggered when the best cosine similarity reaches the Guardrail's threshold.
        :raises GuardrailConfigError: when the Guardrail has no ``referenceTexts``.
        :raises GuardrailProviderError: when the embeddings call fails, or returns the wrong number of vectors.
        """
        references: list[str] = list(guardrail.settings.get("referenceTexts") or [])
        if not references:
            raise GuardrailConfigError(
                f"Guardrail '{guardrail.name}' uses strategy semantic but has no referenceTexts."
            )
        model = guardrail.settings.get("model") or DEFAULT_EMBEDDING_MODEL
        try:
            match = most_similar_reference(get_client(guardrail), model, segment.text, references)
        except SemanticError as e:
            raise GuardrailProviderError(e.message) from e
        threshold = self.threshold(guardrail)
        return StrategyMatch(
            triggered=match.score >= threshold,
            confidence=match.score,
            rationale=f"The most similar reference text, with similarity {match.score:.3f} (threshold {threshold:.3f}): {match.reference[:120]}",
        )


__all__ = ["SemanticStrategy", "most_similar_reference"]
