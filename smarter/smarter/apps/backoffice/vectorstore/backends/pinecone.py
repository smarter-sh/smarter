"""
The Pinecone backend, for vectorstores that `Pinecone <https://www.pinecone.io/>`__, a managed service, hosts.

A vectorstore is one serverless Pinecone index. Its API key is the Secret of the vectorstore's ApiConnection. The app
embeds the chunks, and sends each operation, one of
:data:`~smarter.apps.backoffice.vectorstore.execution.PINECONE_OPERATIONS`, through the tool runner, which calls
Pinecone from the tool worker (ADR-038).

Each chunk's text is in its metadata's ``text``, where LangChain's PineconeVectorStore stores it, so that indexes that
it wrote stay searchable. Snapshots are Pinecone backups, which Pinecone keeps, and which require a paid Pinecone plan.
"""

from typing import Any, Optional

from langchain_core.embeddings import Embeddings

from smarter.apps.backoffice.vectorstore.execution import (
    PINECONE,
    pinecone_error,
    run_vectorstore_operation,
)
from smarter.apps.backoffice.vectorstore.execution import (
    PINECONE_DONT_WAIT as DONT_WAIT,
)
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.common.conf import smarter_settings
from smarter.lib.typing import SmarterDictType

from .base import (
    SearchResult,
    SmarterVectorstoreBackend,
    SnapshotInfo,
    VectorStoreBackendCredentialsError,
    VectorStoreBackendError,
    json_dict,
    json_dicts,
    json_int,
    mmr_fetch_k,
    result_of,
    select_mmr,
)

RESTORE_TIMEOUT_SECONDS = 600.0
"""The timeout, in seconds, of restoring a backup: Pinecone deletes the index, then creates it again."""


BACKUP_FAILED = "initializationfailed"
"""The status, in lowercase, of a backup that Pinecone could not create."""


class PineconeBackend(SmarterVectorstoreBackend):
    """
    The operations of a vectorstore that is a Pinecone index.

    :param vectorstore: The vectorstore.
    :param embeddings: Its embeddings model. Required for :meth:`upsert` and :meth:`search`.
    :param client: A Pinecone client, e.g. a mock in tests, on which the operations run in this process. By default
        there is none, and each operation goes through the tool runner, with the API key of the vectorstore's
        ApiConnection.
    """

    def __init__(
        self,
        vectorstore: VectorstoreMeta,
        embeddings: Optional[Embeddings] = None,
        client: Any = None,
    ):
        super().__init__(vectorstore, embeddings)
        self._client = client

    def api_key(self) -> str:
        """
        Return the API key of the vectorstore's ApiConnection, or that of the backend's own Secret, if it has one.

        The app reads the Secret, because the tool worker, which uses the key, can't reach Smarter's database.

        :returns: The API key.
        :raises VectorStoreBackendCredentialsError: If the backend's Secret has no value, or the vectorstore has no
            ApiConnection with an API key.
        """
        own_api_key = self.auth_secret_api_key()
        if own_api_key:
            return own_api_key
        connection = self.vectorstore.connection
        api_key = None
        if connection and connection.api_key:
            api_key = connection.api_key.get_secret()
        if not api_key:
            raise VectorStoreBackendCredentialsError(
                f"Vectorstore {self.vectorstore.name} has no ApiConnection with a Pinecone API key."
            )
        return api_key

    def operation(self, name: str, params: Optional[SmarterDictType] = None, timeout: float = 30.0):
        """
        Run one of the index's operations: through the tool runner, or in this process on an injected client.

        :param name: The operation, a key of :data:`~smarter.apps.backoffice.vectorstore.execution.PINECONE_OPERATIONS`,
            e.g. ``exists``.
        :param params: Its parameters, as JSON.
        :param timeout: The seconds that it may take.
        :returns: Its result.
        :raises VectorStoreBackendError: If it fails. The subclass says whether Pinecone refused the api key, refused
            the request, or couldn't be reached.
        """
        if self._client is not None:
            return run_vectorstore_operation(
                PINECONE, name, params, index_name=self.index_name, client=self._client, timeout=timeout
            )
        return run_vectorstore_operation(
            PINECONE, name, params, index_name=self.index_name, api_key=self.api_key(), timeout=timeout
        )

    def deletion_protection(self) -> str:
        """
        Return the value of Pinecone's deletion protection for the index.

        :returns: ``enabled`` if the vectorstore has deletion protection, otherwise ``disabled``.
        """
        return "enabled" if self.vectorstore.deletion_protection else "disabled"

    # --- lifecycle --------------------------------------------------------------
    def check_credentials(self) -> str:
        """
        Check that Pinecone accepts the api key, by asking whether the index exists.

        :returns: What was found, for a person.
        :raises VectorStoreBackendCredentialsError: If Pinecone refuses the api key.
        :raises VectorStoreBackendConnectionError: If Pinecone can't be reached.
        """
        self.exists()
        return "Pinecone accepted the api key."

    def index_ready(self) -> tuple[bool, str]:
        """
        Return whether the index, which must exist, is ready, and why not.

        Pinecone takes a minute or two to initialize a new index.

        :returns: Whether it is ready, and a message for a person, empty if it is.
        """
        if self.operation("index_ready"):
            return True, ""
        return False, "Pinecone is initializing the index."

    def exists(self) -> bool:
        """
        Return whether the Pinecone index exists.

        :returns: True if it exists.
        :raises VectorStoreBackendCredentialsError: If Pinecone refuses the api key.
        :raises VectorStoreBackendConnectionError: If Pinecone can't be reached.
        """
        return bool(self.operation("exists"))

    def create(self) -> None:
        """
        Create a serverless Pinecone index, in the cloud and region of the manifest's ``spec.pinecone``.

        The index is tagged with the platform's name and the vectorstore's id, and has deletion protection if the
        vectorstore has. The method returns at once, rather than hold a worker while Pinecone initializes the index,
        which takes a minute or two. :meth:`index_ready` reports when it is done.

        :raises VectorStoreBackendError: If Pinecone does not create it, as :func:`pinecone_error` classifies the error.
        """
        spec = self.vectorstore.spec or {}
        config = spec.get("pinecone") or {}
        params: SmarterDictType = {
            "cloud": config.get("cloud", "aws"),
            "region": config.get("region", "us-east-1"),
            "dimension": self.vectorstore.dimension,
            "metric": self.vectorstore.metric,
            "deletion_protection": self.deletion_protection(),
            "tags": {"created_by": smarter_settings.platform_name, "vectorstore": str(self.vectorstore.pk)},
        }
        self.operation("create", params)

    def drop(self) -> None:
        """Delete the Pinecone index, if it exists, and its data.

        It returns at once, while Pinecone deletes the index.
        """
        self.operation("drop")

    def stats(self) -> SmarterDictType:
        """
        Return the statistics that Pinecone reports about the index.

        :returns: Its ``vector_count``, ``dimension`` and ``index_fullness``.
        """
        stats = json_dict(self.operation("stats"))
        return stats

    # --- data -------------------------------------------------------------------
    def upsert(self, ids: list[str], texts: list[str], metadatas: list[SmarterDictType], batch_size: int = 64) -> None:
        """
        Embed chunks, and insert them in batches, replacing those with the same ids.

        Each chunk's text is stored in its metadata's ``text``.

        :param ids: The chunks' ids.
        :param texts: The chunks' texts.
        :param metadatas: The chunks' metadata.
        :param batch_size: The number of chunks to embed and write at a time.
        """
        for start in range(0, len(texts), batch_size):
            end = start + batch_size
            batch_texts = texts[start:end]
            vectors = self.embeddings.embed_documents(batch_texts)
            params: SmarterDictType = {
                "ids": ids[start:end],
                "vectors": vectors,
                "texts": batch_texts,
                "metadatas": metadatas[start:end],
            }
            self.operation("upsert", params)

    def delete(self, ids: list[str]) -> None:
        """
        Delete chunks by id, ignoring the ids that do not exist.

        :param ids: The chunks' ids. An empty list does nothing.
        """
        if ids:
            self.operation("delete", {"ids": ids})

    def search(  # pylint: disable=too-many-positional-arguments,too-many-arguments
        self,
        query: str,
        k: int = 4,
        search_type: str = "similarity",
        score_threshold: Optional[float] = None,
        fetch_k: Optional[int] = None,
        lambda_mult: Optional[float] = None,
        metadata_filter: Optional[SmarterDictType] = None,
    ) -> list[SearchResult]:
        """
        Embed a query, and find the chunks that are closest to it in meaning.

        The scores are Pinecone's own, for the index's metric. MMR re-ranks ``fetch_k`` matches for diversity, and its
        results have no score.

        :param query: The query's text.
        :param k: The maximum number of results.
        :param search_type: ``similarity``, ``similarity_score_threshold`` or ``mmr``.
        :param score_threshold: The lowest score of a result, for ``similarity_score_threshold``. A result without a
            score is then left out.
        :param fetch_k: The number of matches that ``mmr`` re-ranks. By default, four times ``k``, and at least 20.
        :param lambda_mult: The balance of ``mmr``, from 0, the most diverse, to 1, the most relevant. By default 0.5.
        :param metadata_filter: A Pinecone metadata filter.
        :returns: The results, best first.
        """
        vector = self.embeddings.embed_query(query)
        params: SmarterDictType = {"vector": vector, "filter": metadata_filter}
        if search_type == "mmr":
            params.update({"limit": mmr_fetch_k(k, fetch_k), "with_vectors": True})
            matches = json_dicts(self.operation("query", params))
            return select_mmr(vector, matches, k, lambda_mult)
        params["limit"] = k
        threshold: Optional[float] = None
        if search_type == "similarity_score_threshold":
            threshold = score_threshold
        results: list[SearchResult] = []
        for match in json_dicts(self.operation("query", params)):
            result = result_of(match, score=match.get("score"))
            if threshold is not None:
                if result.score is None:
                    continue
                if result.score < threshold:
                    continue
            results.append(result)
        return results

    # --- dumps ------------------------------------------------------------------
    def create_snapshot(self, name: str) -> SnapshotInfo:
        """
        Create a Pinecone backup of the index.

        :param name: The backup's name.
        :returns: The backup's id and size, and whether it is ready.
        :raises VectorStoreBackendError: If Pinecone does not create it.
        """
        params: SmarterDictType = {"name": name, "description": f"{smarter_settings.platform_name} backup"}
        try:
            backup = self.operation("create_snapshot", params)
        except VectorStoreBackendError as e:
            raise VectorStoreBackendError(f"Pinecone did not back up {self.index_name}: {e}") from e
        data = json_dict(backup)
        return SnapshotInfo(
            name=str(data.get("name") or name),
            size_bytes=json_int(data.get("size_bytes")),
            ready=str(data.get("status", "Ready")).lower() == "ready",
        )

    def snapshot_info(self, name: str) -> Optional[SnapshotInfo]:
        """
        Return what Pinecone now reports about a backup, which it creates in the background.

        :param name: The backup's id.
        :returns: The backup, or None if Pinecone doesn't have it.
        :raises VectorStoreBackendError: If Pinecone can't be reached, or refuses the api key.
        """
        data = json_dict(self.operation("describe_snapshot", {"name": name}))
        if not data:
            return None
        status = str(data.get("status")).lower()
        info = SnapshotInfo(
            name=name,
            size_bytes=json_int(data.get("size_bytes")),
            ready=status == "ready",
            failed=status == BACKUP_FAILED,
        )
        return info

    def delete_snapshot(self, name: str) -> None:
        """
        Delete a Pinecone backup.

        :param name: The backup's id.
        """
        self.operation("delete_snapshot", {"name": name})

    def restore_snapshot(self, name: str) -> None:
        """
        Replace the index with a new one, created from a backup.

        Pinecone requires that the index is deleted first, so the operation waits until it is.

        :param name: The backup's id.
        """
        params: SmarterDictType = {"name": name, "deletion_protection": self.deletion_protection()}
        self.operation("restore_snapshot", params, timeout=RESTORE_TIMEOUT_SECONDS)


__all__ = ["DONT_WAIT", "PineconeBackend", "pinecone_error"]
