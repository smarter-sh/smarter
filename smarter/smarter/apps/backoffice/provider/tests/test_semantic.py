"""
Test :mod:`smarter.apps.backoffice.provider.services.semantic`, which compares texts by their embeddings.

The OpenAI SDK's client is replaced, so nothing calls an LLM provider.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import openai

from smarter.apps.backoffice.provider.services import semantic
from smarter.lib.unittest.base_classes import SmarterTestBase

MODEL = "test-embedding-model"
LOCATOR = "provider-test-semantic"


def fake_provider(api_key: str = "sk-test") -> MagicMock:
    """A Provider with an API key, or with none if it is empty."""
    provider = MagicMock(record_locator=LOCATOR, base_url="")
    provider.name = "test_provider"
    provider.api_key.get_secret.return_value = api_key
    return provider


class TestSemantic(SmarterTestBase):
    """Test the similarity, the cache of the reference texts' embeddings, and the embeddings call."""

    def test_cosine_similarity(self):
        """Parallel vectors are 1, perpendicular ones 0, and one without magnitude is similar to nothing."""
        self.assertAlmostEqual(semantic.cosine_similarity([1, 0], [2, 0]), 1.0)
        self.assertAlmostEqual(semantic.cosine_similarity([1, 0], [0, 1]), 0.0)
        self.assertEqual(semantic.cosine_similarity([0, 0], [1, 0]), 0.0)
        with self.assertRaisesRegex(semantic.SemanticError, "different dimensions"):
            semantic.cosine_similarity([1, 0], [1, 0, 0])

    def test_best_match(self):
        """The most similar reference text matches, and the first of equals."""
        match = semantic.best_match([1.0, 0.0], [[0.0, 1.0], [1.0, 0.0], [2.0, 0.0]], ["a", "b", "c"])
        self.assertEqual((match.score, match.reference), (1.0, "b"))
        with self.assertRaises(semantic.SemanticError):
            semantic.best_match([1.0, 0.0], [], [])

    def test_embed_exactly(self):
        """A response with the wrong number of vectors raises."""
        self.assertEqual(semantic.embed_exactly(lambda texts, model: [[1.0]], MODEL, ["a"]), [[1.0]])
        with self.assertRaisesRegex(semantic.SemanticError, "wrong number"):
            semantic.embed_exactly(lambda texts, model: [], MODEL, ["a"])

    def test_reference_embeddings_are_cached_by_source(self):
        """The same texts are embedded once for each Provider, so that none reads another's vectors."""
        references = [f"a reference text of {self.hash_suffix}"]
        first = MagicMock(return_value=[[1.0, 0.0]])
        second = MagicMock(return_value=[[0.0, 1.0]])
        for _ in range(2):
            self.assertEqual(semantic.reference_embeddings(first, "provider-a", MODEL, references), [[1.0, 0.0]])
            self.assertEqual(semantic.reference_embeddings(second, "provider-b", MODEL, references), [[0.0, 1.0]])
        first.assert_called_once_with(references, MODEL)
        second.assert_called_once_with(references, MODEL)

    def test_a_bad_response_is_not_cached(self):
        """A response with the wrong number of vectors raises, and the next call asks again."""
        references = [f"another reference text of {self.hash_suffix}"]
        embed = MagicMock(side_effect=[[], [[1.0]]])
        with self.assertRaises(semantic.SemanticError):
            semantic.reference_embeddings(embed, LOCATOR, MODEL, references)
        self.assertEqual(semantic.reference_embeddings(embed, LOCATOR, MODEL, references), [[1.0]])

    def test_provider_embedder(self):
        """It returns the vectors in the order of the texts, and adds up its calls' tokens."""
        data = [SimpleNamespace(index=1, embedding=[0.0, 1.0]), SimpleNamespace(index=0, embedding=[1.0, 0.0])]
        usage = SimpleNamespace(prompt_tokens=7, total_tokens=7)
        with patch.object(semantic.openai, "OpenAI") as client_class:
            create = client_class.return_value.embeddings.create
            create.side_effect = [SimpleNamespace(data=data, usage=usage)] * 2 + [SimpleNamespace(data=data)]
            embedder = semantic.ProviderEmbedder(fake_provider())
            for _ in range(3):
                self.assertEqual(embedder.embed(["a", "b"], MODEL), [[1.0, 0.0], [0.0, 1.0]])
        # the third response reports no usage.
        self.assertEqual((embedder.prompt_tokens, embedder.total_tokens), (14, 14))
        self.assertEqual((embedder.provider_name, embedder.locator), ("test_provider", LOCATOR))

    def test_provider_embedder_failure(self):
        """A failed call raises an error that doesn't quote the provider's message."""
        with patch.object(semantic.openai, "OpenAI") as client_class:
            client_class.return_value.embeddings.create.side_effect = openai.OpenAIError("a quoted prompt")
            embedder = semantic.ProviderEmbedder(fake_provider())
            with self.assertRaises(semantic.SemanticError) as raised:
                embedder.embed(["a"], MODEL)
        self.assertNotIn("a quoted prompt", str(raised.exception))

    def test_provider_embedder_for_user(self):
        """A Provider that the user can't read, or that has no API key, is refused."""
        with patch.object(semantic, "get_cached_active_provider_for_user", return_value=None):
            with self.assertRaisesRegex(semantic.SemanticError, "was not found"):
                semantic.ProviderEmbedder.for_user("openai", "someone")
        with patch.object(semantic, "get_cached_active_provider_for_user", return_value=fake_provider("")):
            with self.assertRaisesRegex(semantic.SemanticError, "has no API key"):
                semantic.ProviderEmbedder.for_user("openai", "someone")
        with patch.object(semantic, "get_cached_active_provider_for_user", return_value=fake_provider()):
            self.assertEqual(semantic.ProviderEmbedder.for_user("openai", "someone").locator, LOCATOR)
