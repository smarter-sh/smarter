"""
The Qdrant backend, for vectorstores that `Qdrant <https://qdrant.tech/>`__ holds, self-hosted or in Qdrant Cloud.

A vectorstore is one Qdrant collection, with one dense vector per chunk. The chunk's text is in the payload's
``page_content``, and its metadata in ``metadata``, where LangChain's QdrantVectorStore stores them, so that collections
that it wrote stay readable.

The app embeds the chunks, and runs each operation, one of
:data:`~smarter.apps.backoffice.vectorstore.execution.QDRANT_OPERATIONS`. For a self-hosted server, which Smarter runs
in the cluster, the operation runs in this process. For Qdrant Cloud, at its ApiConnection's url, it goes through the
tool runner to the tool worker (ADR-038).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from langchain_core.embeddings import Embeddings

from smarter.apps.backoffice.vectorstore.deployment import FALSE, SERVER, TRUE, VOLUME
from smarter.apps.backoffice.vectorstore.execution import (
    QDRANT,
    QDRANT_TIMEOUT,
    qdrant_filter,
    run_vectorstore_operation,
)
from smarter.apps.backoffice.vectorstore.kubernetes import (
    SNAPSHOTS_PATH,
    QdrantKubernetes,
    QdrantObservation,
)
from smarter.apps.backoffice.vectorstore.manifest.models.vectorstore.status import (
    SAMVectorstoreCondition,
)
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from qdrant_client import QdrantClient

from .base import (
    SearchResult,
    SmarterVectorstoreBackend,
    SnapshotInfo,
    VectorStoreBackendConnectionError,
    VectorStoreBackendError,
    json_dict,
    json_dicts,
    json_int,
    mmr_fetch_k,
    result_of,
    select_mmr,
)

RESTORE_TIMEOUT_SECONDS = 600.0
"""The timeout, in seconds, of taking a snapshot, and of recovering the collection from one."""


def condition_of(condition_type, observation: QdrantObservation) -> SAMVectorstoreCondition:
    """
    Convert an observation of a self-hosted server's volume or pod to a condition of the deploy.

    :param condition_type: ``Volume`` or ``Server``.
    :param observation: What Kubernetes reported.
    :returns: The condition, which is met if the observation is ready.
    """
    status = TRUE if observation.ready else FALSE
    condition = SAMVectorstoreCondition(
        type=condition_type, status=status, reason=observation.reason, message=observation.message
    )
    return condition


class QdrantBackend(SmarterVectorstoreBackend):
    """
    The operations of a vectorstore that is a Qdrant collection.

    :param vectorstore: The vectorstore.
    :param embeddings: Its embeddings model. Required for :meth:`upsert` and :meth:`search`.
    :param client: A QdrantClient, e.g. an in-memory one in tests, on which the operations run in this process. By
        default, a self-hosted server's client is created when it is first used, and Qdrant Cloud's operations go
        through the tool runner.
    :param kubernetes: The Kubernetes resources of a self-hosted server. Created when first used, by default.
    """

    def __init__(
        self,
        vectorstore: VectorstoreMeta,
        embeddings: Embeddings | None = None,
        client: QdrantClient | None = None,
        kubernetes: QdrantKubernetes | None = None,
    ):
        super().__init__(vectorstore, embeddings)
        self._client = client
        self._hosted_client: QdrantClient | None = None
        self._kubernetes = kubernetes

    @property
    def kubernetes(self) -> QdrantKubernetes:
        """The Kubernetes resources of the self-hosted Qdrant server, created when it is first used."""
        if self._kubernetes is None:
            self._kubernetes = QdrantKubernetes(self.vectorstore)
        return self._kubernetes

    @property
    def client(self) -> QdrantClient:
        """
        The client of a self-hosted Qdrant server, created when it is first used, or the one that was injected.

        It connects to the server's endpoint inside the cluster, with the api key that Smarter generated, or that of the
        backend's own Secret, if it has one. A Qdrant Cloud
        collection has no client here, because its operations go through the tool runner. See :meth:`operation`.

        :raises VectorStoreBackendError: For a Qdrant Cloud vectorstore without an injected client.
        """
        if self._client is not None:
            return self._client
        if self._hosted_client is None:
            self._hosted_client = self.new_client(QDRANT_TIMEOUT)
        return self._hosted_client

    def new_client(self, timeout: int) -> QdrantClient:
        """
        Create a client of a self-hosted Qdrant server.

        :param timeout: The seconds that each of its requests may take.
        :returns: The client.
        :raises VectorStoreBackendError: For a Qdrant Cloud vectorstore.
        """
        if not self.vectorstore.is_self_hosted:
            raise VectorStoreBackendError(
                f"Vectorstore {self.vectorstore.name} is Qdrant Cloud, which the tool runner reaches, not the app."
            )
        api_key = self.auth_secret_api_key()
        secret = self.vectorstore.api_key_secret
        if api_key is None and secret:
            api_key = secret.get_secret()
        from qdrant_client import (
            QdrantClient,  # pylint: disable=import-outside-toplevel
        )

        return QdrantClient(url=self.kubernetes.endpoint, api_key=api_key, timeout=timeout)

    def managed_url_and_api_key(self) -> tuple[str, str]:
        """
        Return the url and the api key of a Qdrant Cloud vectorstore's ApiConnection.

        If the backend has a Secret of its own, its api key replaces the ApiConnection's.

        The app reads them, because the tool worker, which uses them, can't reach Smarter's database.

        :returns: The url, and the api key, which is empty if the ApiConnection has none.
        :raises VectorStoreBackendConnectionError: If the vectorstore has no ApiConnection with a url.
        :raises VectorStoreBackendCredentialsError: If the backend's Secret has no value.
        """
        connection = self.vectorstore.connection
        if connection is None or not connection.base_url:
            raise VectorStoreBackendConnectionError(f"Vectorstore {self.vectorstore.name} has no ApiConnection URL.")
        api_key = self.auth_secret_api_key() or ""
        if not api_key and connection.api_key:
            api_key = connection.api_key.get_secret() or ""
        return connection.base_url, api_key

    def operation(self, name: str, params: SmarterDictType | None = None, timeout: float = QDRANT_TIMEOUT):
        """
        Run one of the collection's operations.

        It runs in this process on a self-hosted server or an injected client, and through the tool runner for Qdrant
        Cloud.

        :param name: The operation, a key of :data:`~smarter.apps.backoffice.vectorstore.execution.QDRANT_OPERATIONS`,
            e.g. ``exists``.
        :param params: Its parameters, as JSON.
        :param timeout: The seconds that it may take. One that is longer than usual, e.g. a snapshot's, gets a client of
            its own.
        :returns: Its result.
        :raises VectorStoreBackendError: If it fails. The subclass says whether Qdrant refused the api key, refused the
            request, or couldn't be reached.
        """
        if self._client is not None or self.vectorstore.is_self_hosted:
            client = self.client
            if self._client is None and timeout > QDRANT_TIMEOUT:
                client = self.new_client(int(timeout))
            return run_vectorstore_operation(
                QDRANT, name, params, index_name=self.index_name, client=client, timeout=timeout
            )
        url, api_key = self.managed_url_and_api_key()
        return run_vectorstore_operation(
            QDRANT, name, params, index_name=self.index_name, url=url, api_key=api_key, timeout=timeout
        )

    # --- lifecycle --------------------------------------------------------------
    def check_credentials(self) -> str:
        """
        Check that Qdrant accepts the vectorstore's api key.

        Only Qdrant Cloud is asked. Smarter generates a self-hosted server's api key, and the server doesn't exist yet.

        :returns: What was found, for a person.
        :raises VectorStoreBackendCredentialsError: If Qdrant Cloud refuses the api key.
        :raises VectorStoreBackendConnectionError: If Qdrant Cloud can't be reached.
        """
        if self.vectorstore.is_self_hosted:
            return "Smarter generated the server's api key."
        self.exists()
        return "Qdrant accepted the api key."

    def provision(self) -> None:
        """
        Create or update the Kubernetes resources of a self-hosted Qdrant server, without waiting for it to start.

        Qdrant Cloud needs none, so nothing is done for it.

        :raises VectorStoreBackendError: If a self-hosted vectorstore has no API key Secret.
        :raises smarter.apps.backoffice.vectorstore.kubernetes.VectorstoreKubernetesError: If the cluster is not
            available, or rejects them.
        """
        if self.vectorstore.is_self_hosted:
            secret = self.vectorstore.api_key_secret
            if secret is None:
                raise VectorStoreBackendError(f"Vectorstore {self.vectorstore.name} has no API key Secret.")
            self.kubernetes.apply(secret.get_secret() or "")

    def infrastructure_conditions(self) -> list[SAMVectorstoreCondition]:
        """
        Return the conditions of a self-hosted Qdrant server: its volume's, then its pod's.

        :returns: The ``Volume`` and ``Server`` conditions, or an empty list for Qdrant Cloud.
        """
        if not self.vectorstore.is_self_hosted:
            return []
        volume = condition_of(VOLUME, self.kubernetes.observe_volume())
        server = condition_of(SERVER, self.kubernetes.observe())
        return [volume, server]

    def stop(self) -> None:
        """Stop a self-hosted Qdrant server, keeping its volume and data."""
        if self.vectorstore.is_self_hosted:
            self.kubernetes.stop()

    def exists(self) -> bool:
        """
        Return whether the Qdrant collection exists.

        :returns: True if it exists.
        :raises VectorStoreBackendCredentialsError: If Qdrant refuses the api key.
        :raises VectorStoreBackendConnectionError: If Qdrant can't be reached.
        """
        return bool(self.operation("exists"))

    def create(self) -> None:
        """Create the Qdrant collection, with a payload index on each chunk's document id."""
        self.operation("create", {"dimension": self.vectorstore.dimension, "metric": self.vectorstore.metric})

    def drop(self) -> None:
        """Delete the Qdrant collection, if it exists, and its data."""
        self.operation("drop")

    def destroy(self) -> None:
        """
        Delete the Qdrant Cloud collection, or, if self-hosted, the server and its volume.

        A self-hosted collection's data is on the volume, and is deleted with it.
        """
        if self.vectorstore.is_self_hosted:
            # the collection goes with the server's volume.
            self.kubernetes.destroy()
            return
        self.drop()

    def stats(self) -> SmarterDictType:
        """
        Return the statistics that Qdrant reports about the collection.

        :returns: Its exact ``vector_count``, ``status``, ``segments_count`` and ``indexed_vectors_count``.
        """
        stats = json_dict(self.operation("stats"))
        return stats

    # --- data -------------------------------------------------------------------
    def upsert(self, ids: list[str], texts: list[str], metadatas: list[SmarterDictType], batch_size: int = 64) -> None:
        """
        Embed chunks, and insert them in batches, replacing those with the same ids.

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

    def delete_document(self, document_id: int) -> None:
        """
        Delete every chunk of a document, found by the document's id in the chunks' metadata.

        It needs no list of the chunks' ids, unlike :meth:`delete`.

        :param document_id: The document's primary key.
        """
        self.operation("delete_document", {"document_id": document_id})

    def search(  # pylint: disable=too-many-positional-arguments,too-many-arguments
        self,
        query: str,
        k: int = 4,
        search_type: str = "similarity",
        score_threshold: float | None = None,
        fetch_k: int | None = None,
        lambda_mult: float | None = None,
        metadata_filter: SmarterDictType | None = None,
    ) -> list[SearchResult]:
        """
        Embed a query, and find the chunks that are closest to it in meaning.

        :param query: The query's text.
        :param k: The maximum number of results.
        :param search_type: ``similarity``, ``similarity_score_threshold`` or ``mmr`` (maximal marginal relevance).
        :param score_threshold: The lowest score of a result, for ``similarity_score_threshold``.
        :param fetch_k: The number of candidates that ``mmr`` re-ranks. By default, four times ``k``, and at least 20.
        :param lambda_mult: The balance of ``mmr``, from 0, the most diverse, to 1, the most relevant. By default 0.5.
        :param metadata_filter: The metadata values that every result must have, e.g. ``{"source": "faq"}``.
        :returns: The results, best first. Those of ``mmr`` have no score.
        """
        vector = self.embeddings.embed_query(query)
        params: SmarterDictType = {"vector": vector, "filter": metadata_filter}
        if search_type == "mmr":
            params.update({"limit": mmr_fetch_k(k, fetch_k), "with_vectors": True})
            matches = json_dicts(self.operation("query", params))
            return select_mmr(vector, matches, k, lambda_mult)
        params["limit"] = k
        if search_type == "similarity_score_threshold":
            params["score_threshold"] = score_threshold
        matches = json_dicts(self.operation("query", params))
        results = [result_of(match, score=match.get("score")) for match in matches]
        return results

    # --- dumps ------------------------------------------------------------------
    def create_snapshot(self, name: str) -> SnapshotInfo:
        """
        Take a snapshot of the collection, and wait for it.

        :param name: Not used. Qdrant names the snapshot.
        :returns: The snapshot's name and size.
        :raises VectorStoreBackendError: If Qdrant does not create it.
        """
        description = json_dict(self.operation("create_snapshot", timeout=RESTORE_TIMEOUT_SECONDS))
        if not description.get("name"):
            raise VectorStoreBackendError(f"Qdrant did not create a snapshot of {self.index_name}.")
        return SnapshotInfo(name=str(description["name"]), size_bytes=json_int(description.get("size_bytes")))

    def delete_snapshot(self, name: str) -> None:
        """
        Delete a snapshot of the collection, and wait for it.

        :param name: The snapshot's name.
        """
        self.operation("delete_snapshot", {"name": name})

    def restore_snapshot(self, name: str) -> None:
        """
        Recover the collection from a snapshot on the self-hosted server's volume, and wait for it.

        :param name: The snapshot's name.
        :raises VectorStoreBackendError: For Qdrant Cloud, whose snapshots are restored in its console.
        """
        if not self.vectorstore.is_self_hosted:
            raise VectorStoreBackendError(
                "Restoring a Qdrant Cloud snapshot is done in the Qdrant Cloud console, where its snapshots are kept."
            )
        location = f"file://{SNAPSHOTS_PATH}/{self.index_name}/{name}"
        self.operation("restore_snapshot", {"location": location}, timeout=RESTORE_TIMEOUT_SECONDS)

    def logs(self, tail: int = 200) -> str | None:
        """
        Return the self-hosted Qdrant server's recent logs.

        :param tail: The number of lines of each pod.
        :returns: The logs, or None for Qdrant Cloud, or if they can't be read.
        """
        return self.kubernetes.logs(tail) if self.vectorstore.is_self_hosted else None


__all__ = ["QdrantBackend", "qdrant_filter"]
