"""
The operations of the vector databases, and their execution in this process or in the tool worker.

A managed vectorstore's database is a service at a host that its owner chooses: a Qdrant Cloud cluster at its
ApiConnection's url, or Pinecone. The app and the worker hold the platform's credentials and reach its private network,
so if they connected to it, a manifest could point them at any address. Instead, the app, which has the database and the
Smarter Secrets, resolves each operation into a :class:`VectorstoreToolCall`: the url, the api key, the index's name,
the operation and its parameters, with every vector already embedded. The tool runner executes it with
:func:`execute_vectorstore_call`, in the tool worker, which holds none of the platform's credentials and reaches no
private address (ADR-038, issue #1081).

A self-hosted Qdrant server, which Smarter runs in the cluster, is reached from this process, because the tool worker
can't reach the cluster's private network. :func:`run_vectorstore_operation` takes its ``client``, or one that a test
injects.

Both paths run the same functions, :data:`QDRANT_OPERATIONS` and :data:`PINECONE_OPERATIONS`. Each takes the vendor's
client, the name of the collection or index, and the operation's parameters. The parameters and the result are JSON, and
none of the functions reads Smarter's database.

.. warning::

    A resolved call holds the api key. It is excluded from ``repr()``. Never log the call's ``model_dump()``.

The functions that use ``qdrant_client`` import it, rather than this module, which every Smarter process imports: with
numpy, which it imports, it takes about 90 MiB of each process's memory (issue #1118).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Final, Literal

from pinecone import Pinecone
from pinecone.db_control.models import ServerlessSpec
from pinecone.exceptions import (
    ForbiddenException,
    PineconeApiException,
    UnauthorizedException,
)
from pydantic import Field, JsonValue

from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.apps.backoffice.llmtool.runner import (
    ToolCall,
    ToolCallResult,
    get_tool_runner,
)
from smarter.lib.typing import SmarterDictType

from .backends.base import (
    VectorStoreBackendConnectionError,
    VectorStoreBackendCredentialsError,
    VectorStoreBackendError,
    VectorStoreBackendRejectedError,
)

if TYPE_CHECKING:
    from qdrant_client import QdrantClient, models

VECTORSTORE_TOOL_CALL_KIND: Final = "vectorstore"
"""The ``kind`` of a managed vector database's operation, which selects :func:`execute_vectorstore_call`."""

QDRANT: Final = "qdrant"
"""The name of the Qdrant backend, in a call and in :data:`OPERATIONS`."""

PINECONE: Final = "pinecone"
"""The name of the Pinecone backend, in a call and in :data:`OPERATIONS`."""

DEFAULT_TIMEOUT_SECONDS = 30.0
"""The timeout, in seconds, of an operation that names none of its own."""

CREDENTIALS_STATUS = 401
"""The ``status_code`` of a failure because the database refused the api key."""

REJECTED_STATUS = 422
"""The ``status_code`` of a failure because the database refused the request, and would refuse it again."""

CONNECTION_STATUS = 503
"""The ``status_code`` of any other failure, e.g. a database that can't be reached.

Retrying may succeed.
"""

QDRANT_TIMEOUT = 30
"""The timeout, in seconds, of each request of a Qdrant client, unless its operation takes longer."""

QDRANT_DISTANCES = {
    "cosine": "Cosine",
    "euclidean": "Euclid",
    "dotproduct": "Dot",
}
"""Qdrant's distance for each metric: the values of ``qdrant_client.models.Distance``, which is a string enum."""
QDRANT_CONTENT_KEY = "page_content"
"""The payload key of a Qdrant point's text, as LangChain's QdrantVectorStore stores it."""

QDRANT_METADATA_KEY = "metadata"
"""The payload key of a Qdrant point's metadata, as LangChain's QdrantVectorStore stores it."""

QDRANT_DOCUMENT_ID_KEY = "metadata.document_id"
"""The payload path of the primary key of a chunk's document, which is indexed."""

QDRANT_REFUSED_KEY_STATUSES = (401, 403)
"""The HTTP statuses with which Qdrant refuses an api key."""

PINECONE_TEXT_KEY = "text"
"""The metadata key of a Pinecone vector's text, as LangChain's PineconeVectorStore stores it."""

PINECONE_DONT_WAIT = -1
"""The ``timeout`` that makes Pinecone's create_index and delete_index return at once, rather than wait."""

PINECONE_REJECTED_STATUSES = (400, 403, 422)
"""Pinecone's HTTP statuses for a request that it would refuse again, e.g. an invalid dimension or a full quota."""


class VectorstoreToolCall(ToolCall):
    """
    A managed vector database's operation, resolved for execution.

    :ivar backend: ``qdrant`` or ``pinecone``.
    :ivar url: The Qdrant Cloud cluster's url, from the vectorstore's ApiConnection. Pinecone's is its own.
    :ivar api_key: The database's api key, from the ApiConnection's Secret.
    :ivar index_name: The collection's or the index's name.
    :ivar operation: The operation, a key of :data:`QDRANT_OPERATIONS` or :data:`PINECONE_OPERATIONS`.
    :ivar params: The operation's parameters, as JSON, e.g. the vectors to upsert, already embedded.
    :ivar timeout: Seconds that the operation may take.
    """

    kind: Literal["vectorstore"] = VECTORSTORE_TOOL_CALL_KIND
    backend: Literal["qdrant", "pinecone"]
    url: str = ""
    api_key: str = Field(default="", repr=False)
    index_name: str
    operation: str
    params: dict[str, JsonValue] = Field(default_factory=dict)
    timeout: float = DEFAULT_TIMEOUT_SECONDS


# --- Qdrant --------------------------------------------------------------------------------------------------------
def qdrant_filter(metadata_filter: SmarterDictType | None) -> models.Filter | None:
    """
    Create a Qdrant filter that matches the chunks whose metadata has every one of the given values.

    :param metadata_filter: The values, by metadata key, e.g. ``{"source": "faq"}``, or None.
    :returns: The filter, or None if there are no values.
    """
    from qdrant_client import models  # pylint: disable=import-outside-toplevel

    if not metadata_filter:
        return None
    conditions: list[models.Condition] = []
    for key, value in metadata_filter.items():
        conditions.append(
            models.FieldCondition(key=f"{QDRANT_METADATA_KEY}.{key}", match=models.MatchValue(value=value))
        )
    return models.Filter(must=conditions)


def qdrant_exists(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Return whether the collection exists.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: Not used.
    :returns: True if it exists.
    """
    exists = client.collection_exists(name)
    return bool(exists)


def qdrant_create(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Create the collection, with a payload index on the id of each chunk's document.

    The index finds a document's chunks when the document is deleted.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: ``dimension``, the size of its vectors, and ``metric``, a key of :data:`QDRANT_DISTANCES`.
    :returns: None.
    """
    from qdrant_client import models  # pylint: disable=import-outside-toplevel

    distance = models.Distance(QDRANT_DISTANCES[str(params["metric"])])
    vectors_config = models.VectorParams(size=int(params["dimension"]), distance=distance)
    client.create_collection(collection_name=name, vectors_config=vectors_config)
    # chunks are found by document when a document is deleted, or loaded again.
    client.create_payload_index(
        collection_name=name,
        field_name=QDRANT_DOCUMENT_ID_KEY,
        field_schema=models.PayloadSchemaType.INTEGER,
    )
    return None


def qdrant_drop(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Delete the collection and its data, if it exists.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: Not used.
    :returns: None.
    """
    if client.collection_exists(name):
        client.delete_collection(name)
    return None


def qdrant_stats(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Return the collection's statistics.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: Not used.
    :returns: Its exact ``vector_count``, ``status``, ``segments_count`` and ``indexed_vectors_count``.
    """
    info = client.get_collection(name)
    count = client.count(name, exact=True).count
    stats: SmarterDictType = {
        "vector_count": count,
        "status": str(getattr(info.status, "value", info.status)),
        "segments_count": info.segments_count,
        "indexed_vectors_count": info.indexed_vectors_count,
    }
    return stats


def qdrant_upsert(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Insert chunks, replacing those with the same ids.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: ``ids``, ``vectors``, ``texts`` and ``metadatas``, four lists of the same length.
    :returns: None.
    """
    from qdrant_client import models  # pylint: disable=import-outside-toplevel

    points: list[models.PointStruct] = []
    for point_id, vector, text, metadata in zip(params["ids"], params["vectors"], params["texts"], params["metadatas"]):
        payload = {QDRANT_CONTENT_KEY: text, QDRANT_METADATA_KEY: metadata}
        points.append(models.PointStruct(id=point_id, vector=vector, payload=payload))
    if points:
        client.upsert(collection_name=name, points=points)
    return None


def qdrant_delete(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Delete chunks by id, ignoring the ids that do not exist.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: ``ids``.
    :returns: None.
    """
    from qdrant_client import models  # pylint: disable=import-outside-toplevel

    # PointIdsList.points is an invariant List[ExtendedPointId], which a list[str] does not match.
    points: list[models.ExtendedPointId] = list(params["ids"])
    if points:
        client.delete(name, points_selector=models.PointIdsList(points=points))
    return None


def qdrant_delete_document(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Delete every chunk of a document, found by the document's id in the chunks' metadata.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: ``document_id``, the document's primary key.
    :returns: None.
    """
    from qdrant_client import models  # pylint: disable=import-outside-toplevel

    condition = models.FieldCondition(key=QDRANT_DOCUMENT_ID_KEY, match=models.MatchValue(value=params["document_id"]))
    selector = models.FilterSelector(filter=models.Filter(must=[condition]))
    client.delete(name, points_selector=selector)
    return None


def qdrant_query(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Find the chunks whose vectors are closest to a vector.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: ``vector`` and ``limit``, and optionally ``filter``, the metadata values that every match must have,
        ``score_threshold``, the lowest score of a match, and ``with_vectors``, whether to return the matches' vectors.
    :returns: The matches, best first, each with its ``id``, ``score``, ``text`` and ``metadata``, and its ``vector`` if
        requested.
    """
    response = client.query_points(
        collection_name=name,
        query=params["vector"],
        limit=int(params["limit"]),
        query_filter=qdrant_filter(params.get("filter")),
        score_threshold=params.get("score_threshold"),
        with_payload=True,
        with_vectors=bool(params.get("with_vectors")),
    )
    matches: list[JsonValue] = []
    for point in response.points:
        payload = dict(point.payload or {})
        match: SmarterDictType = {
            "id": str(point.id),
            "score": point.score,
            "text": payload.get(QDRANT_CONTENT_KEY, ""),
            "metadata": dict(payload.get(QDRANT_METADATA_KEY) or {}),
        }
        if params.get("with_vectors"):
            match["vector"] = point.vector
        matches.append(match)
    return matches


def qdrant_create_snapshot(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Take a snapshot of the collection, and wait for it.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: Not used.
    :returns: The snapshot's ``name`` and ``size_bytes``, or None if Qdrant did not create it.
    """
    description = client.create_snapshot(name, wait=True)
    if description is None:
        return None
    snapshot: SmarterDictType = {"name": description.name, "size_bytes": description.size}
    return snapshot


def qdrant_delete_snapshot(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Delete a snapshot of the collection, and wait for it.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: ``name``, the snapshot's name.
    :returns: None.
    """
    client.delete_snapshot(name, str(params["name"]), wait=True)
    return None


def qdrant_restore_snapshot(client: QdrantClient, name: str, params: SmarterDictType) -> JsonValue:
    """
    Recover the collection from a snapshot on the self-hosted server's volume, and wait for it.

    :param client: The Qdrant client.
    :param name: The collection's name.
    :param params: ``location``, the snapshot's ``file://`` url on the server.
    :returns: None.
    """
    client.recover_snapshot(name, location=str(params["location"]), wait=True)
    return None


QDRANT_OPERATIONS: dict[str, Callable[[Any, str, SmarterDictType], JsonValue]] = {
    "exists": qdrant_exists,
    "create": qdrant_create,
    "drop": qdrant_drop,
    "stats": qdrant_stats,
    "upsert": qdrant_upsert,
    "delete": qdrant_delete,
    "delete_document": qdrant_delete_document,
    "query": qdrant_query,
    "create_snapshot": qdrant_create_snapshot,
    "delete_snapshot": qdrant_delete_snapshot,
    "restore_snapshot": qdrant_restore_snapshot,
}
"""The function of each Qdrant operation, by name.

See the module's description for their arguments.
"""


def qdrant_error(operation: str, error: Exception) -> VectorStoreBackendError:
    """
    Convert an exception from Qdrant to a backend error.

    :param operation: The name of the operation that failed.
    :param error: The exception.
    :returns: The exception itself if it is already a backend error, a credentials error if Qdrant refused the api key,
        or a connection error for anything else.
    """
    from qdrant_client.http.exceptions import (  # pylint: disable=import-outside-toplevel
        UnexpectedResponse,
    )

    if isinstance(error, VectorStoreBackendError):
        return error
    if isinstance(error, UnexpectedResponse) and error.status_code in QDRANT_REFUSED_KEY_STATUSES:
        return VectorStoreBackendCredentialsError(f"Qdrant refused the api key: {error}")
    return VectorStoreBackendConnectionError(f"Qdrant could not {operation}: {error}")


# --- Pinecone ------------------------------------------------------------------------------------------------------
def pinecone_exists(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Return whether the index exists.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: Not used.
    :returns: True if it exists.
    """
    exists = client.has_index(name)
    return bool(exists)


def pinecone_index_ready(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Return whether the index, which must exist, is ready.

    Pinecone takes a minute or two to initialize a new index.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: Not used.
    :returns: True if it is ready.
    """
    status = client.describe_index(name).status
    if isinstance(status, dict):
        ready = status.get("ready")
    else:
        ready = getattr(status, "ready", True)
    return bool(ready)


def pinecone_create(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Create a serverless index, without waiting for Pinecone to initialize it.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: ``dimension`` and ``metric``, and optionally ``cloud``, by default ``aws``, ``region``, by default
        ``us-east-1``, ``deletion_protection``, ``enabled`` or, by default, ``disabled``, and ``tags``.
    :returns: None.
    """
    spec = ServerlessSpec(cloud=str(params.get("cloud") or "aws"), region=str(params.get("region") or "us-east-1"))
    client.create_index(
        name=name,
        spec=spec,
        dimension=int(params["dimension"]),
        metric=str(params["metric"]),
        deletion_protection=str(params.get("deletion_protection") or "disabled"),
        tags=dict(params.get("tags") or {}),
        timeout=PINECONE_DONT_WAIT,
    )
    return None


def pinecone_drop(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Delete the index and its data, if it exists, without waiting for Pinecone to finish.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: Not used.
    :returns: None.
    """
    if client.has_index(name):
        client.delete_index(name, timeout=PINECONE_DONT_WAIT)
    return None


def pinecone_stats(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Return the index's statistics.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: Not used.
    :returns: Its ``vector_count``, ``dimension`` and ``index_fullness``.
    """
    response = client.Index(name=name).describe_index_stats()
    stats: SmarterDictType = response if isinstance(response, dict) else response.to_dict()
    retval: SmarterDictType = {
        "vector_count": stats.get("total_vector_count", 0),
        "dimension": stats.get("dimension"),
        "index_fullness": stats.get("index_fullness"),
    }
    return retval


def pinecone_upsert(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Insert chunks, replacing those with the same ids, with each chunk's text in its metadata.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: ``ids``, ``vectors``, ``texts`` and ``metadatas``, four lists of the same length.
    :returns: None.
    """
    records = []
    for chunk_id, vector, text, metadata in zip(params["ids"], params["vectors"], params["texts"], params["metadatas"]):
        record_metadata = {**dict(metadata or {}), PINECONE_TEXT_KEY: text}
        records.append({"id": chunk_id, "values": vector, "metadata": record_metadata})
    if records:
        client.Index(name=name).upsert(vectors=records)
    return None


def pinecone_delete(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Delete chunks by id, ignoring the ids that do not exist.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: ``ids``.
    :returns: None.
    """
    ids = list(params["ids"])
    if ids:
        client.Index(name=name).delete(ids=ids)
    return None


def pinecone_query(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Find the chunks whose vectors are closest to a vector.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: ``vector`` and ``limit``, and optionally ``filter``, a Pinecone metadata filter, and
        ``with_vectors``, whether to return the matches' vectors.
    :returns: The matches, best first, each with its ``id``, ``score``, ``text`` and ``metadata``, and its ``vector`` if
        requested. A vector without text, e.g. one that something other than Smarter wrote, is left out.
    """
    with_vectors = bool(params.get("with_vectors"))
    response = client.Index(name=name).query(
        vector=params["vector"],
        top_k=int(params["limit"]),
        include_values=with_vectors,
        include_metadata=True,
        filter=params.get("filter"),
    )
    data = response.to_dict() if hasattr(response, "to_dict") else response
    matches: list[JsonValue] = []
    for raw in list(data.get("matches") or []):
        metadata = dict(raw.get("metadata") or {})
        if PINECONE_TEXT_KEY not in metadata:
            continue
        text = metadata.pop(PINECONE_TEXT_KEY)
        match: SmarterDictType = {"id": raw.get("id"), "score": raw.get("score"), "text": text, "metadata": metadata}
        if with_vectors:
            match["vector"] = raw.get("values")
        matches.append(match)
    return matches


def pinecone_create_backup(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Create a backup of the index.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: ``name`` and ``description``.
    :returns: The backup's id, as ``name``, its ``size_bytes`` and its ``status``.
    """
    backup = client.create_backup(
        index_name=name, backup_name=str(params["name"]), description=str(params["description"])
    )
    data = backup.to_dict() if hasattr(backup, "to_dict") else {}
    snapshot: SmarterDictType = {
        "name": data.get("backup_id") or params["name"],
        "size_bytes": data.get("size_bytes"),
        "status": str(data.get("status", "Ready")),
    }
    return snapshot


def pinecone_describe_backup(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Return the state of a backup, which Pinecone creates in the background.

    :param client: The Pinecone client.
    :param name: The index's name. Not used.
    :param params: ``name``, the backup's id.
    :returns: The backup's id, as ``name``, its ``size_bytes`` and its ``status``, or None if Pinecone has no such
        backup.
    """
    try:
        backup = client.describe_backup(backup_id=str(params["name"]))
    except PineconeApiException as e:
        # 404 is an unknown id, and 400 a malformed one, e.g. the name of a backup that was never created.
        if e.status_code in (400, 404):
            return None
        raise
    snapshot: SmarterDictType = {
        "name": backup.backup_id,
        "size_bytes": backup.size_bytes,
        "status": str(backup.status),
    }
    return snapshot


def pinecone_delete_backup(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Delete a backup.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: ``name``, the backup's id.
    :returns: None.
    """
    client.delete_backup(backup_id=str(params["name"]))
    return None


def pinecone_restore_backup(client: Pinecone, name: str, params: SmarterDictType) -> JsonValue:
    """
    Replace the index with a new one, created from a backup.

    Pinecone requires that the index is deleted first, so this waits until it is.

    :param client: The Pinecone client.
    :param name: The index's name.
    :param params: ``name``, the backup's id, and optionally ``deletion_protection``, ``enabled`` or, by default,
        ``disabled``.
    :returns: None.
    """
    if client.has_index(name):
        client.delete_index(name)
    client.create_index_from_backup(
        name=name,
        backup_id=str(params["name"]),
        deletion_protection=str(params.get("deletion_protection") or "disabled"),
    )
    return None


PINECONE_OPERATIONS: dict[str, Callable[[Any, str, SmarterDictType], JsonValue]] = {
    "exists": pinecone_exists,
    "index_ready": pinecone_index_ready,
    "create": pinecone_create,
    "drop": pinecone_drop,
    "stats": pinecone_stats,
    "upsert": pinecone_upsert,
    "delete": pinecone_delete,
    "query": pinecone_query,
    "create_snapshot": pinecone_create_backup,
    "describe_snapshot": pinecone_describe_backup,
    "delete_snapshot": pinecone_delete_backup,
    "restore_snapshot": pinecone_restore_backup,
}
"""The function of each Pinecone operation, by name.

See the module's description for their arguments.
"""


def pinecone_error(operation: str, error: Exception) -> VectorStoreBackendError:
    """
    Convert an exception from Pinecone to a backend error, by whether retrying could help.

    :param operation: The name of the operation that failed.
    :param error: The exception.
    :returns: The exception itself if it is already a backend error, a credentials error if Pinecone refused the api
        key, a rejected error for another request that Pinecone would refuse again, or a connection error for anything
        else, e.g. a timeout or a 5xx, after which retrying may succeed.
    """
    if isinstance(error, VectorStoreBackendError):
        return error
    message = f"Pinecone could not {operation}: {error}"
    if isinstance(error, UnauthorizedException):
        return VectorStoreBackendCredentialsError(f"Pinecone refused the api key: {error}")
    if isinstance(error, ForbiddenException):
        return VectorStoreBackendRejectedError(message)
    if isinstance(error, PineconeApiException) and error.status_code in PINECONE_REJECTED_STATUSES:
        return VectorStoreBackendRejectedError(message)
    return VectorStoreBackendConnectionError(message)


# --- running an operation ------------------------------------------------------------------------------------------
OPERATIONS = {QDRANT: QDRANT_OPERATIONS, PINECONE: PINECONE_OPERATIONS}
"""The operations of each backend."""

ERRORS = {QDRANT: qdrant_error, PINECONE: pinecone_error}
"""The function that converts each backend's exceptions to backend errors."""


def run_in_process(backend: str, client: Any, index_name: str, operation: str, params: SmarterDictType) -> JsonValue:
    """
    Run an operation on a client in this process, converting the client's exceptions to backend errors.

    :param backend: ``qdrant`` or ``pinecone``.
    :param client: The vendor's client.
    :param index_name: The collection's or the index's name.
    :param operation: The operation's name.
    :param params: The operation's parameters.
    :returns: The operation's result.
    :raises VectorStoreBackendError: If the operation is unknown, or fails. The subclass is chosen by :data:`ERRORS`.
    """
    function = OPERATIONS[backend].get(operation)
    if function is None:
        raise VectorStoreBackendError(f"{backend} has no operation {operation!r}.")
    try:
        value = function(client, index_name, params)
    except Exception as e:  # pylint: disable=broad-exception-caught
        raise ERRORS[backend](operation, e) from e
    return value


def status_of(error: VectorStoreBackendError) -> int:
    """
    Return the ``status_code`` that stands for a backend error in the tool worker's result.

    :func:`error_of` converts it back, in the app.

    :param error: The error.
    :returns: :data:`CREDENTIALS_STATUS`, :data:`REJECTED_STATUS` or :data:`CONNECTION_STATUS`.
    """
    if isinstance(error, VectorStoreBackendCredentialsError):
        return CREDENTIALS_STATUS
    if isinstance(error, VectorStoreBackendRejectedError):
        return REJECTED_STATUS
    return CONNECTION_STATUS


def error_of(status_code: int | None, message: str) -> VectorStoreBackendError:
    """
    Create the backend error that a failure from the tool worker stands for.

    :param status_code: The result's ``status_code``, from :func:`status_of`, or None if it has none.
    :param message: The result's failure.
    :returns: A credentials or a rejected error for their status codes, or a connection error for any other.
    """
    if status_code == CREDENTIALS_STATUS:
        return VectorStoreBackendCredentialsError(message)
    if status_code == REJECTED_STATUS:
        return VectorStoreBackendRejectedError(message)
    return VectorStoreBackendConnectionError(message)


def client_for(call: VectorstoreToolCall) -> Any:
    """
    Create the vendor's client for a call.

    A Qdrant Cloud url may use any port, but must resolve only to public addresses: the vectorstore's owner chooses it,
    and it must not lead into the platform's own network. Creating the client sends no request to the database.

    :param call: The call.
    :returns: A Pinecone client or a QdrantClient.
    :raises VectorStoreBackendCredentialsError: If a Pinecone call has no api key.
    :raises VectorStoreBackendRejectedError: If the Qdrant Cloud url is not permitted.
    """
    if call.backend == PINECONE:
        if not call.api_key:
            raise VectorStoreBackendCredentialsError("There is no Pinecone API key.")
        return Pinecone(api_key=call.api_key)
    try:
        safe_http.validate_destination_url(call.url, require_https=False)
    except safe_http.SafeHttpError as e:
        raise VectorStoreBackendRejectedError(f"The Qdrant Cloud url is not permitted: {e}") from e
    from qdrant_client import QdrantClient  # pylint: disable=import-outside-toplevel

    # a snapshot takes longer than the client's usual timeout.
    timeout = max(QDRANT_TIMEOUT, int(call.timeout))
    return QdrantClient(url=call.url, api_key=call.api_key or None, timeout=timeout)


def execute_vectorstore_call(call: ToolCall) -> ToolCallResult:
    """
    Execute a resolved operation of a managed vector database, in the tool worker.

    The tool runner calls it for the calls whose ``kind`` is :data:`VECTORSTORE_TOOL_CALL_KIND`.

    :param call: The call, a :class:`VectorstoreToolCall`.
    :returns: A result with the operation's result as its ``value``, or with a ``failure``, whose ``status_code`` says
        whether the database refused the api key (401), refused the request (422), or couldn't be reached or failed
        (503).
    :raises TypeError: If the call isn't a :class:`VectorstoreToolCall`.
    """
    if not isinstance(call, VectorstoreToolCall):
        raise TypeError(f"execute_vectorstore_call() needs a VectorstoreToolCall, not a {type(call).__name__}.")
    try:
        client = client_for(call)
        value = run_in_process(call.backend, client, call.index_name, call.operation, call.params)
    except VectorStoreBackendError as e:
        return ToolCallResult(failure=str(e), status_code=status_of(e))
    result = ToolCallResult(value=value)
    return result


# pylint: disable=too-many-arguments
def run_vectorstore_operation(
    backend: str,
    operation: str,
    params: SmarterDictType | None = None,
    *,
    index_name: str,
    client: Any = None,
    url: str = "",
    api_key: str = "",
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> JsonValue:
    """
    Run a vector database's operation: in this process on a client, or through the tool runner without one.

    :param backend: ``qdrant`` or ``pinecone``.
    :param operation: The operation's name.
    :param params: The operation's parameters, as JSON.
    :param index_name: The collection's or the index's name.
    :param client: The client to run it on in this process: a self-hosted Qdrant server's, or one that a test injects.
        None sends the operation, with ``url`` and ``api_key``, to the tool runner.
    :param url: The Qdrant Cloud cluster's url.
    :param api_key: The managed database's api key.
    :param timeout: The seconds that the operation may take, when the tool runner runs it.
    :returns: The operation's result.
    :raises VectorStoreBackendError: If the operation fails. The subclass says whether the database refused the api key,
        refused the request, or couldn't be reached.
    """
    params = params or {}
    if client is not None:
        return run_in_process(backend, client, index_name, operation, params)
    call = VectorstoreToolCall(
        backend=backend,  # type: ignore[arg-type]
        url=url,
        api_key=api_key,
        index_name=index_name,
        operation=operation,
        params=params,
        timeout=timeout,
    )
    result = get_tool_runner().run(call)
    if result.failure is not None:
        raise error_of(result.status_code, result.failure)
    return result.value


__all__ = [
    "PINECONE",
    "PINECONE_OPERATIONS",
    "QDRANT",
    "QDRANT_OPERATIONS",
    "VECTORSTORE_TOOL_CALL_KIND",
    "VectorstoreToolCall",
    "error_of",
    "execute_vectorstore_call",
    "pinecone_error",
    "qdrant_error",
    "qdrant_filter",
    "run_in_process",
    "run_vectorstore_operation",
    "status_of",
]
