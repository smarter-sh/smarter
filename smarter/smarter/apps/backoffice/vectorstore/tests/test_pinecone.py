"""Test the Pinecone backend, with a mock Pinecone client: :mod:`smarter.apps.backoffice.vectorstore.backends.pinecone`."""

from unittest.mock import MagicMock, patch

from langchain_core.vectorstores.utils import maximal_marginal_relevance
from pinecone.exceptions import (
    ForbiddenException,
    PineconeApiException,
    UnauthorizedException,
)

from smarter.apps.backoffice.vectorstore.backends import (
    PineconeBackend,
    VectorStoreBackendConnectionError,
    VectorStoreBackendCredentialsError,
    VectorStoreBackendError,
    VectorStoreBackendRejectedError,
    get_backend,
)
from smarter.apps.backoffice.vectorstore.backends.base import select_mmr
from smarter.apps.backoffice.vectorstore.backends.pinecone import (
    DONT_WAIT,
    pinecone_error,
)
from smarter.lib.typing import SmarterDictType

from .base_classes import VectorstoreTestBase


class TestPineconeBackend(VectorstoreTestBase):
    """Test the Pinecone backend's calls of the Pinecone API."""

    def backend(self, **spec_overrides) -> tuple[PineconeBackend, MagicMock]:
        spec = {
            "backend": "pinecone",
            "hosting": "managed",
            "selfHosted": None,
            "pinecone": {"cloud": "gcp", "region": "europe-west4"},
        }
        spec.update(spec_overrides)
        vectorstore = self.new_vectorstore("test_pinecone", **spec)
        vectorstore.index_name = vectorstore.default_index_name()
        client = MagicMock()
        return PineconeBackend(vectorstore, client=client), client

    def test_get_backend(self):
        backend, _ = self.backend()
        self.assertIsInstance(get_backend(backend.vectorstore), PineconeBackend)

    def test_create(self):
        """Test that the index is serverless, in the spec's cloud and region, with its dimension, metric and protection."""
        backend, client = self.backend()
        backend.vectorstore.deletion_protection = True
        backend.create()
        kwargs = client.create_index.call_args.kwargs
        self.assertEqual(kwargs["name"], backend.index_name)
        self.assertEqual((kwargs["spec"].cloud, kwargs["spec"].region), ("gcp", "europe-west4"))
        self.assertEqual((kwargs["dimension"], kwargs["metric"]), (32, "cosine"))
        self.assertEqual(kwargs["deletion_protection"], "enabled")
        self.assertEqual(kwargs["timeout"], DONT_WAIT, "it never waits for Pinecone to initialize the index")
        client.create_index.side_effect = PineconeApiException("dimension must be positive", 400)
        with self.assertRaises(VectorStoreBackendRejectedError):
            backend.create()

    def test_lifecycle(self):
        backend, client = self.backend()
        client.has_index.return_value = True
        self.assertEqual(backend.check_credentials(), "Pinecone accepted the api key.")
        self.assertEqual(backend.infrastructure_ready(), (True, ""), "Pinecone runs the infrastructure")
        self.assertEqual(backend.infrastructure_conditions(), [])
        client.describe_index.return_value.status = {"ready": False}
        self.assertEqual(backend.index_ready(), (False, "Pinecone is initializing the index."))
        client.describe_index.return_value.status = {"ready": True}
        self.assertTrue(backend.index_ready()[0])
        client.describe_index.side_effect = UnauthorizedException("Invalid API key")
        with self.assertRaises(VectorStoreBackendCredentialsError):
            backend.index_ready()
        client.Index.return_value.describe_index_stats.return_value = {"total_vector_count": 7, "dimension": 32}
        self.assertEqual(backend.stats()["vector_count"], 7)
        backend.delete(["a", "b"])
        client.Index.return_value.delete.assert_called_once_with(ids=["a", "b"])
        backend.drop()
        client.delete_index.assert_called_once_with(backend.index_name, timeout=DONT_WAIT)
        client.has_index.side_effect = RuntimeError("connection reset")
        with self.assertRaises(VectorStoreBackendConnectionError):
            backend.exists()
        client.has_index.side_effect = UnauthorizedException("Invalid API key")
        with self.assertRaisesRegex(VectorStoreBackendCredentialsError, "Pinecone refused the api key"):
            backend.check_credentials()

    def test_errors(self):
        """Test that Pinecone's errors are classified by whether retrying could help."""
        cases = (
            (UnauthorizedException("Invalid API key"), VectorStoreBackendCredentialsError),
            (ForbiddenException("Quota exceeded"), VectorStoreBackendRejectedError),
            (PineconeApiException("Unprocessable", 422), VectorStoreBackendRejectedError),
            (PineconeApiException("Not found", 404), VectorStoreBackendConnectionError),
            (PineconeApiException("Unavailable", 503), VectorStoreBackendConnectionError),
            (TimeoutError("timed out"), VectorStoreBackendConnectionError),
        )
        for error, expected in cases:
            with self.subTest(error=error):
                self.assertIs(type(pinecone_error("create the index", error)), expected)

    def test_backups(self):
        """Test that snapshots are Pinecone backups, and that restoring replaces the index."""
        backend, client = self.backend()
        client.create_backup.return_value.to_dict.return_value = {
            "backup_id": "bk-1",
            "status": "Ready",
            "size_bytes": 99,
        }
        info = backend.create_snapshot("nightly")
        self.assertEqual((info.name, info.size_bytes, info.ready), ("bk-1", 99, True))
        backend.delete_snapshot("bk-1")
        client.delete_backup.assert_called_once_with(backup_id="bk-1")
        client.has_index.return_value = True
        backend.restore_snapshot("bk-1")
        client.delete_index.assert_called_once_with(backend.index_name)  # waits: the backup needs the name
        self.assertEqual(client.create_index_from_backup.call_args.kwargs["backup_id"], "bk-1")
        client.create_backup.side_effect = RuntimeError("Backups require a paid plan")
        with self.assertRaisesRegex(VectorStoreBackendError, "paid plan"):
            backend.create_snapshot("nightly")

    def test_upsert(self):
        """Test that chunks are embedded and upserted in batches, with their text in the metadata."""
        backend, client = self.backend()
        embeddings = backend._embeddings = MagicMock()  # pylint: disable=protected-access
        embeddings.embed_documents.side_effect = lambda texts: [[float(len(text))] for text in texts]
        backend.upsert(["c1", "c2", "c3"], ["a", "bb", "ccc"], [{"team": "a"}, {}, {"team": "c"}], batch_size=2)
        upsert = client.Index.return_value.upsert
        self.assertEqual(upsert.call_count, 2)
        self.assertEqual(
            upsert.call_args_list[0].kwargs["vectors"],
            [
                {"id": "c1", "values": [1.0], "metadata": {"team": "a", "text": "a"}},
                {"id": "c2", "values": [2.0], "metadata": {"text": "bb"}},
            ],
        )
        self.assertEqual(
            upsert.call_args_list[1].kwargs["vectors"],
            [{"id": "c3", "values": [3.0], "metadata": {"team": "c", "text": "ccc"}}],
        )

    def test_search(self):
        """Test that searches query the index with the query's embedding, the metadata filter, and the score.

        threshold, and that vectors without text are skipped.
        """
        backend, client = self.backend()
        embeddings = backend._embeddings = MagicMock()  # pylint: disable=protected-access
        embeddings.embed_query.return_value = [1.0, 0.0]
        query = client.Index.return_value.query
        # A response object with to_dict(), like Pinecone's QueryResponse. The model's import path
        # changes between pinecone releases, so the test doesn't import it.
        query.return_value = MagicMock()
        query.return_value.to_dict.return_value = {
            "matches": [
                {"id": "c1", "score": 0.9, "metadata": {"text": "one", "team": "a"}},
                {"id": "c2", "score": 0.2, "metadata": {"text": "two", "team": "a"}},
                {"id": "x", "score": 0.8, "metadata": {"team": "a"}},
            ],
            "namespace": "",
        }
        results = backend.search("q", k=3, metadata_filter={"team": "a"})
        self.assertEqual([(r.id, r.text, r.score) for r in results], [("c1", "one", 0.9), ("c2", "two", 0.2)])
        self.assertEqual(results[0].metadata, {"team": "a"})
        query.assert_called_with(
            vector=[1.0, 0.0], top_k=3, include_values=False, include_metadata=True, filter={"team": "a"}
        )
        results = backend.search("q", search_type="similarity_score_threshold", score_threshold=0.5)
        self.assertEqual([r.score for r in results], [0.9])

    def test_search_mmr(self):
        """Test that MMR fetches fetch_k matches with their values, and prefers diverse ones."""
        backend, client = self.backend()
        embeddings = backend._embeddings = MagicMock()  # pylint: disable=protected-access
        embeddings.embed_query.return_value = [1.0, 0.0]
        query = client.Index.return_value.query
        query.return_value = {
            "matches": [
                {"id": "c1", "score": 0.99, "values": [1.0, 0.0], "metadata": {"text": "one"}},
                {"id": "c2", "score": 0.98, "values": [0.99, 0.01], "metadata": {"text": "near duplicate"}},
                {"id": "c3", "score": 0.7, "values": [0.7, 0.7], "metadata": {"text": "different"}},
            ]
        }
        results = backend.search("q", k=2, search_type="mmr", fetch_k=3, lambda_mult=0.3)
        self.assertEqual([r.id for r in results], ["c1", "c3"])
        self.assertEqual([r.score for r in results], [None, None])
        self.assertEqual(query.call_args.kwargs["top_k"], 3)
        self.assertTrue(query.call_args.kwargs["include_values"])
        query.return_value = {"matches": []}
        self.assertEqual(backend.search("q", search_type="mmr"), [])
        self.assertEqual(query.call_args.kwargs["top_k"], 20)

    def test_requires_api_key(self):
        """Test that a Pinecone vectorstore without an ApiConnection API key cannot connect."""
        vectorstore = self.new_vectorstore(
            "test_pinecone_no_key", backend="pinecone", hosting="managed", selfHosted=None
        )
        vectorstore.connection = None
        with self.assertRaises(VectorStoreBackendCredentialsError):
            PineconeBackend(vectorstore).api_key()
        with self.assertRaises(VectorStoreBackendCredentialsError):
            PineconeBackend(vectorstore).exists()

    def test_auth_secret(self):
        """A backend's own Secret replaces the ApiConnection's API key, and one without a value is refused."""
        vectorstore = self.new_vectorstore(
            "test_pinecone_auth_secret", backend="pinecone", hosting="managed", selfHosted=None
        )
        backend = PineconeBackend(vectorstore)
        self.assertEqual(backend.api_key(), "test-api-key")
        secret = MagicMock()
        secret.get_secret.return_value = "read-only-key"
        backend.auth_secret = secret
        self.assertEqual(backend.api_key(), "read-only-key")
        secret.get_secret.return_value = None
        with self.assertRaisesRegex(VectorStoreBackendCredentialsError, "has no value"):
            backend.api_key()

    def test_backup_in_progress(self):
        """A backup that Pinecone is creating becomes ready, or failed, and an unknown one is None."""
        backend, client = self.backend()
        backup = client.describe_backup.return_value
        backup.backup_id = "bk-1"
        backup.size_bytes = 99
        for status, expected in (
            ("Initializing", (False, False)),
            ("Ready", (True, False)),
            ("InitializationFailed", (False, True)),
        ):
            with self.subTest(status=status):
                backup.status = status
                info = backend.snapshot_info("bk-1")
                assert info is not None
                self.assertEqual((info.ready, info.failed), expected)
        client.describe_backup.assert_called_with(backup_id="bk-1")
        client.describe_backup.side_effect = PineconeApiException("Not found", 404)
        self.assertIsNone(backend.snapshot_info("bk-1"))
        client.describe_backup.side_effect = PineconeApiException("Unavailable", 503)
        with self.assertRaises(VectorStoreBackendConnectionError):
            backend.snapshot_info("bk-1")

    def test_mmr_without_relevance(self):
        """A lambda_mult of 0 is the most diverse selection, and not the default."""
        matches: list[SmarterDictType] = [
            {"id": "best", "text": "a", "vector": [1.0, 0.0]},
            {"id": "near", "text": "b", "vector": [0.9, 0.1]},
            {"id": "far", "text": "c", "vector": [-1.0, 0.0]},
        ]
        with patch(
            "langchain_core.vectorstores.utils.maximal_marginal_relevance", wraps=maximal_marginal_relevance
        ) as mmr:
            diverse = select_mmr([1.0, 0.0], matches, 2, 0)
            self.assertEqual(mmr.call_args.kwargs["lambda_mult"], 0)
            select_mmr([1.0, 0.0], matches, 2, None)
            self.assertEqual(mmr.call_args.kwargs["lambda_mult"], 0.5)
        self.assertEqual([result.id for result in diverse], ["best", "far"])
