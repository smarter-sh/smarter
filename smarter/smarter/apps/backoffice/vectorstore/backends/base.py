"""
The interface that every vector database backend implements, and the helpers that the backends share.

:class:`SmarterVectorstoreBackend` is the abstract base class of
:class:`~smarter.apps.backoffice.vectorstore.backends.qdrant.QdrantBackend` and
:class:`~smarter.apps.backoffice.vectorstore.backends.pinecone.PineconeBackend`. A backend runs the operations of one
vectorstore's database: it creates and deletes the index, writes and searches the chunks, and takes and restores
snapshots. :class:`~smarter.apps.backoffice.vectorstore.service.VectorstoreService` decides when each operation runs,
and records the vectorstore's status.

The module also has the exceptions that classify a database's errors by whether retrying could help, and the functions
that read the operations' JSON results and re-rank matches for diversity (MMR).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from langchain_core.embeddings import Embeddings
from pydantic import JsonValue

from smarter.apps.backoffice.vectorstore.deployment import TRUE
from smarter.apps.backoffice.vectorstore.manifest.models.vectorstore.status import (
    SAMVectorstoreCondition,
)
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterException
from smarter.lib.typing import SmarterDictType

SEARCH_TYPES = ("similarity", "similarity_score_threshold", "mmr")
"""The supported search types, which are similarity, similarity with a minimum score, and maximal marginal relevance."""


class VectorStoreBackendError(SmarterException):
    """An operation of a vector database failed.

    The subclasses say whether retrying could help.
    """


class VectorStoreBackendConnectionError(VectorStoreBackendError):
    """The vector database could not be reached, or failed, and retrying may succeed."""


class VectorStoreBackendRejectedError(VectorStoreBackendError):
    """
    The vector database refused a request, and would refuse it again, e.g. an invalid dimension or a full quota.

    A deploy that meets it fails at once, rather than retrying.
    """


class VectorStoreBackendCredentialsError(VectorStoreBackendRejectedError):
    """The vector database refused the api key, or there is none to send."""


@dataclass
class SearchResult:
    """
    A chunk that a search found.

    :ivar id: The chunk's id in the database.
    :ivar text: The chunk's text.
    :ivar metadata: The metadata stored with the chunk, e.g. its document's name and page.
    :ivar score: The database's score for the index's metric, or None for an MMR search.
    """

    id: Optional[str]
    text: str
    metadata: SmarterDictType = field(default_factory=dict)
    score: Optional[float] = None


@dataclass
class SnapshotInfo:
    """
    What a backend reports about a snapshot that it took: a Qdrant snapshot, or a Pinecone backup.

    :ivar name: The snapshot's name, or the backup's id, in the database.
    :ivar size_bytes: Its size, or None if the database does not report one.
    :ivar ready: Whether it can be restored now.
    :ivar failed: Whether the database gave up on it, so that it will never be ready.
    """

    name: str
    size_bytes: Optional[int] = None
    ready: bool = True
    failed: bool = False


DEFAULT_MMR_LAMBDA = 0.5
"""MMR's balance of relevance, 1, and diversity, 0, unless a search names its own."""


def mmr_fetch_k(k: int, fetch_k: Optional[int]) -> int:
    """
    Return the number of candidates that an MMR search re-ranks.

    :param k: The number of results to return.
    :param fetch_k: The number that the search asks for, or None for the default.
    :returns: ``fetch_k``, or, by default, four times ``k``, and at least 20.
    """
    if fetch_k:
        return fetch_k
    return max(20, k * 4)


def json_dict(value: JsonValue) -> SmarterDictType:
    """
    Return an operation's result as a dict, if it is a JSON object.

    :param value: The operation's result.
    :returns: A copy of the object, or an empty dict for any other type.
    """
    if isinstance(value, dict):
        return dict(value)
    return {}


def json_dicts(value: JsonValue) -> list[SmarterDictType]:
    """
    Return the JSON objects of an operation's result, if it is a list, e.g. a query's matches.

    :param value: The operation's result.
    :returns: A copy of each object in the list, without the items of other types, or an empty list if it is not a list.
    """
    if not isinstance(value, list):
        return []
    retval: list[SmarterDictType] = []
    for item in value:
        if isinstance(item, dict):
            retval.append(dict(item))
    return retval


def json_int(value: JsonValue) -> Optional[int]:
    """
    Return an operation's result as an integer, if it is one, e.g. a snapshot's size.

    :param value: The operation's result.
    :returns: The integer, or None for any other type, including a boolean.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def result_of(match: SmarterDictType, score: Optional[float]) -> SearchResult:
    """
    Convert a database's match to a search result.

    :param match: The match, with its id, text and metadata, as a query operation of
        :mod:`smarter.apps.backoffice.vectorstore.execution` returns it.
    :param score: The match's score, or None, e.g. for the results of MMR.
    :returns: The search result.
    """
    match_id = match.get("id")
    result = SearchResult(
        id=str(match_id) if match_id else None,
        text=str(match.get("text") or ""),
        metadata=dict(match.get("metadata") or {}),
        score=score,
    )
    return result


def select_mmr(
    query_vector: list[float], matches: list[SmarterDictType], k: int, lambda_mult: Optional[float]
) -> list[SearchResult]:
    """
    Re-rank matches by maximal marginal relevance (MMR), which balances relevance and diversity.

    The re-ranking runs here, not in the database.

    :param query_vector: The query's embedding.
    :param matches: The candidates, each with its ``vector``.
    :param k: The maximum number of results.
    :param lambda_mult: The balance, from 0, the most diverse, to 1, the most relevant. None is
        :data:`DEFAULT_MMR_LAMBDA`.
    :returns: The results, without scores.
    """
    # pylint: disable=import-outside-toplevel
    import numpy as np
    from langchain_core.vectorstores.utils import maximal_marginal_relevance

    if not matches:
        return []
    query_vectors = np.array([query_vector], dtype=np.float32)
    match_vectors = [match["vector"] for match in matches]
    if lambda_mult is None:
        lambda_mult = DEFAULT_MMR_LAMBDA
    selected = maximal_marginal_relevance(query_vectors, match_vectors, k=k, lambda_mult=lambda_mult)
    results = [result_of(matches[i], score=None) for i in selected]
    return results


class SmarterVectorstoreBackend(ABC):
    """
    The abstract base class of the vector database backends.

    A subclass implements the abstract methods. The others have defaults for a managed service, whose infrastructure
    Smarter doesn't run, and a backend that can be self-hosted overrides them.

    :param vectorstore: The vectorstore.
    :param embeddings: Its embeddings model. Required for :meth:`upsert` and :meth:`search`.
    """

    def __init__(self, vectorstore: VectorstoreMeta, embeddings: Optional[Embeddings] = None):
        self.vectorstore = vectorstore
        self._embeddings = embeddings
        self.auth_secret: Optional[Secret] = None
        """The Secret whose api key is used instead of the vectorstore's own, e.g. a Vectorsearch's, or None."""

    def __repr__(self) -> str:
        """Return the backend's class name and its vectorstore's name, for debugging."""
        return f"<{self.__class__.__name__} vectorstore={self.vectorstore.name}>"

    @property
    def embeddings(self) -> Embeddings:
        """
        The embeddings model, which turns texts into vectors.

        :raises VectorStoreBackendError: If the backend was created without one.
        """
        if self._embeddings is None:
            raise VectorStoreBackendError(f"Vectorstore {self.vectorstore.name} has no embeddings model.")
        return self._embeddings

    @property
    def index_name(self) -> str:
        """The name of the index or collection: the vectorstore's ``index_name``, or its default."""
        return self.vectorstore.index_name or self.vectorstore.default_index_name()

    def auth_secret_api_key(self) -> Optional[str]:
        """
        Return the api key of :attr:`auth_secret`, which takes precedence over the vectorstore's own.

        A Secret without a value is an error, rather than a reason to use the vectorstore's key, which may have more
        privileges than the search is meant to have.

        :returns: The api key, or None if no Secret is set, and the vectorstore's own key applies.
        :raises VectorStoreBackendCredentialsError: If the Secret has no value.
        """
        if self.auth_secret is None:
            return None
        api_key = self.auth_secret.get_secret()
        if not api_key:
            raise VectorStoreBackendCredentialsError(f"Secret {self.auth_secret.name} has no value.")
        return api_key

    # --- lifecycle --------------------------------------------------------------
    def check_credentials(self) -> str:
        """
        Check, quickly, that the database accepts the vectorstore's credentials.

        By default it asks whether the index exists, which a managed service answers only with a valid api key.

        :returns: What was found, for a person.
        :raises VectorStoreBackendCredentialsError: If the database refuses them.
        :raises VectorStoreBackendConnectionError: If the database can't be reached, which may pass.
        """
        self.exists()
        return "The database accepted the api key."

    def provision(self) -> None:
        """
        Create the database's infrastructure, if Smarter runs it, without waiting for it to be ready.

        By default there is none, and nothing is done.
        """

    def infrastructure_conditions(self) -> list[SAMVectorstoreCondition]:
        """
        Return the conditions of the infrastructure that Smarter runs, e.g. a self-hosted server's volume and pod.

        A managed service has none.

        :returns: One condition per part of the infrastructure, in the order that they become ready.
        """
        return []

    def infrastructure_ready(self) -> tuple[bool, str]:
        """
        Return whether the infrastructure that Smarter runs is ready, and why not.

        :returns: True and an empty string if every condition of :meth:`infrastructure_conditions` is met, as for a
            managed service, which has none. Otherwise False, and the message of the first condition that isn't.
        """
        for condition in self.infrastructure_conditions():
            if condition.status != TRUE:
                return False, condition.message
        return True, ""

    def index_ready(self) -> tuple[bool, str]:
        """
        Return whether the index or collection is ready to use, and why not.

        The index must exist. By default it is ready as soon as it does. Pinecone, which takes a minute or two to
        initialize a new index, overrides this.

        :returns: Whether it is ready, and a message for a person, empty if it is.
        """
        return True, ""

    def stop(self) -> None:
        """Stop the infrastructure that Smarter runs, keeping its data."""

    @abstractmethod
    def exists(self) -> bool:
        """
        Return whether the index or collection exists.

        :returns: True if it exists.
        """

    @abstractmethod
    def create(self) -> None:
        """Create the index or collection."""

    @abstractmethod
    def drop(self) -> None:
        """Delete the index or collection, and its data."""

    def destroy(self) -> None:
        """Delete the index or collection, and any infrastructure that Smarter runs."""
        self.drop()

    @abstractmethod
    def stats(self) -> SmarterDictType:
        """
        Return the database's statistics.

        :returns: The statistics. ``vector_count`` is always among them, and the others depend on the backend.
        """

    # --- data -------------------------------------------------------------------
    @abstractmethod
    def upsert(self, ids: list[str], texts: list[str], metadatas: list[SmarterDictType], batch_size: int = 64) -> None:
        """
        Embed chunks, and insert them, replacing those with the same ids.

        :param ids: The chunks' ids.
        :param texts: The chunks' texts.
        :param metadatas: The chunks' metadata.
        :param batch_size: The number of chunks to embed and write at a time.
        """

    @abstractmethod
    def delete(self, ids: list[str]) -> None:
        """
        Delete chunks by id, ignoring the ids that do not exist.

        :param ids: The chunks' ids.
        """

    @abstractmethod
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
        Find the chunks that are closest in meaning to a query.

        :param query: The query's text.
        :param k: The maximum number of results.
        :param search_type: One of :data:`SEARCH_TYPES`: ``similarity``, ``similarity_score_threshold`` or ``mmr``.
        :param score_threshold: The lowest score of a result, for ``similarity_score_threshold``.
        :param fetch_k: The number of candidates that ``mmr`` re-ranks. See :func:`mmr_fetch_k` for the default.
        :param lambda_mult: The balance of ``mmr``, from 0, the most diverse, to 1, the most relevant. By default
            :data:`DEFAULT_MMR_LAMBDA`.
        :param metadata_filter: The metadata values that every result must have, e.g. ``{"source": "faq"}``.
        :returns: The results, best first.
        """

    # --- dumps ------------------------------------------------------------------
    @abstractmethod
    def create_snapshot(self, name: str) -> SnapshotInfo:
        """
        Take a snapshot, or backup, of the index or collection.

        :param name: The name to give it. Qdrant ignores it, and names its own snapshots.
        :returns: The snapshot's name or id in the database, its size, and whether it is ready.
        """

    def snapshot_info(self, name: str) -> Optional[SnapshotInfo]:
        """
        Return what the database now reports about a snapshot that it was still creating.

        By default the backend can't tell, because it waits for each snapshot, as Qdrant's does.

        :param name: The snapshot's name, or the backup's id.
        :returns: The snapshot, or None if the database doesn't know it, or can't tell.
        """
        return None

    @abstractmethod
    def delete_snapshot(self, name: str) -> None:
        """
        Delete a snapshot, or backup, from the database.

        :param name: The snapshot's name, or the backup's id.
        """

    @abstractmethod
    def restore_snapshot(self, name: str) -> None:
        """
        Replace the data of the index or collection with a snapshot's.

        :param name: The snapshot's name, or the backup's id.
        """

    def logs(self, tail: int = 200) -> Optional[str]:  # pylint: disable=unused-argument
        """
        Return the database server's recent logs, if Smarter runs the server.

        :param tail: The number of lines of each pod.
        :returns: The logs, or None, the default, for a managed service.
        """
        return None


__all__ = [
    "DEFAULT_MMR_LAMBDA",
    "SEARCH_TYPES",
    "SearchResult",
    "json_dict",
    "json_dicts",
    "json_int",
    "mmr_fetch_k",
    "result_of",
    "select_mmr",
    "SmarterVectorstoreBackend",
    "SnapshotInfo",
    "VectorStoreBackendConnectionError",
    "VectorStoreBackendCredentialsError",
    "VectorStoreBackendError",
    "VectorStoreBackendRejectedError",
]
