# pylint: disable=W0613
"""
The REST API of vectorstores, at ``/api/v1/vectorstores/``.

Vectorstores are created and updated by applying manifests, with ``smarter apply``. These views read them, load and
search their documents, and maintain them:

- ``GET vectorstores/``: list the vectorstores that the user may read.
- ``GET vectorstores/<hashed_id>/``: return a vectorstore that the user may read.
- ``GET vectorstores/<hashed_id>/status/``: check its status and statistics, now.
- ``POST vectorstores/<hashed_id>/deploy/`` and ``POST vectorstores/<hashed_id>/undeploy/``: start and stop serving it.
- ``GET vectorstores/<hashed_id>/documents/``: list its documents.
- ``POST vectorstores/<hashed_id>/documents/``: add documents, and queue them to be loaded. The body is files, as
  multipart/form-data, or JSON, ``{"name": ..., "text": ...}`` or ``{"url": ...}``.
- ``DELETE vectorstores/<hashed_id>/documents/<document_id>/``: remove a document, and its chunks.
- ``POST vectorstores/<hashed_id>/search/``: search it, with the JSON body below.
- ``GET vectorstores/<hashed_id>/snapshots/``: list its snapshots, or backups.
- ``POST vectorstores/<hashed_id>/snapshots/``: take a snapshot now.
- ``POST vectorstores/<hashed_id>/snapshots/<snapshot_id>/restore/``: restore a snapshot.

Only ``query`` is required in the body of a search. The other values are the defaults:

.. code-block:: json

    {
        "query": "How do I reset the device?",
        "k": 4,
        "searchType": "similarity",
        "scoreThreshold": null,
        "fetchK": null,
        "lambdaMult": null,
        "filter": {}
    }

Reading and searching require permission to read the vectorstore. Everything else requires permission to manage it,
which its owner and its account's administrators have. Each vectorstore's url also accepts its primary key in place of
``hashed_id``.

The responses are built from the models of :mod:`smarter.apps.backoffice.vectorstore.contract.models`, which the Smarter
API's OpenAPI document publishes. Errors are Django REST framework's ``{"detail": ...}``.
"""

from collections.abc import Mapping
from http import HTTPStatus

from django.db.models import QuerySet
from django.http import Http404
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.llmtool.plugin.safe_http import SafeHttpError
from smarter.apps.backoffice.vectorstore.caching import (
    invalidate_all_cached_vectorstores_for_user_profile,
)
from smarter.apps.backoffice.vectorstore.contract.models import (
    VectorstoreApiDocument,
    VectorstoreApiDocumentDeleted,
    VectorstoreApiDocuments,
    VectorstoreApiDocumentsAdded,
    VectorstoreApiRestored,
    VectorstoreApiSearchResult,
    VectorstoreApiSearchResults,
    VectorstoreApiSnapshot,
    VectorstoreApiSnapshots,
    VectorstoreApiStatus,
    VectorstoreApiVectorstore,
)
from smarter.apps.backoffice.vectorstore.extract import VectorstoreExtractionError
from smarter.apps.backoffice.vectorstore.models import (
    VectorstoreMeta,
    VectorstoreSnapshot,
)
from smarter.apps.backoffice.vectorstore.serializers import VectorstoreSerializer
from smarter.apps.backoffice.vectorstore.service import VectorstoreService
from smarter.apps.backoffice.vectorstore.sources import (
    request_metadata,
    request_sources,
)
from smarter.apps.backoffice.vectorstore.tasks import queue
from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
    SmarterAuthenticatedListAPIView,
)
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.common.exceptions import SmarterException
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.VECTORSTORE_LOGGING])

MAX_SEARCH_RESULTS = 50
"""The maximum number of results of one search request.

A larger ``k`` is reduced to it.
"""


def error(message: str, status: int = HTTPStatus.BAD_REQUEST) -> Response:
    """
    Return an error response in Django REST framework's format, ``{"detail": ...}``, as the rest of the REST API does.

    :param message: The error's message.
    :param status: The HTTP status. By default 400 Bad Request.
    :returns: The response.
    """
    return Response({"detail": message}, status=status)


class VectorstoreViewBase(SmarterAuthenticatedAPIView):
    """
    Base class of the views of one vectorstore, identified by ``hashed_id`` or ``vectorstore_id``.

    :meth:`get_vectorstore` returns it only if the user may read it, or, with ``owner=True``,
    owns it. Otherwise it raises Http404, so that other accounts' vectorstores are not disclosed.
    """

    service_class = VectorstoreService

    def get_vectorstore(self, request: Request, owner: bool = False, **kwargs) -> VectorstoreMeta:
        """
        Return the vectorstore of the url, if the user may read it, or, with ``owner``, owns it.

        :param request: The request, whose user's permissions are checked.
        :param owner: Require that the user owns it, rather than only may read it.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The vectorstore.
        :raises Http404: If it does not exist, or the user may not read, or own, it.
        """
        hashed_id = kwargs.get("hashed_id")
        if hashed_id:
            vectorstore_id = VectorstoreMeta.id_from_hashed_id(hashed_id)
        else:
            vectorstore_id = kwargs.get("vectorstore_id")
        if not vectorstore_id:
            raise Http404("Vectorstore not found")
        if owner:
            queryset = VectorstoreMeta.objects.with_ownership_permission_for(user=request.user)  # type: ignore[attr-defined]
        else:
            queryset = VectorstoreMeta.objects.with_read_permission_for(user=request.user)  # type: ignore[attr-defined]
        queryset = queryset.select_related("user_profile__user", "user_profile__account")
        vectorstore = queryset.filter(pk=vectorstore_id).first()
        if vectorstore is None:
            raise Http404("Vectorstore not found")
        return vectorstore

    def get_service(self, vectorstore: VectorstoreMeta) -> VectorstoreService:
        """
        Return the service that operates a vectorstore, an instance of :attr:`service_class`.

        :param vectorstore: The vectorstore.
        :returns: Its service.
        """
        return self.service_class(vectorstore)


class VectorstoreListView(ContractListMixin, SmarterAuthenticatedListAPIView):
    """List the vectorstores that the user may read."""

    serializer_class = VectorstoreSerializer
    contract_model = VectorstoreApiVectorstore

    def item(self, row):
        """
        Return a vectorstore as the response's model, with ``canDelete`` computed for the requesting user.

        :param row: The vectorstore.
        :returns: The :class:`~smarter.apps.backoffice.vectorstore.contract.models.VectorstoreApiVectorstore`, as JSON.
        """
        return VectorstoreApiVectorstore.from_model(row, self.request.user).model_dump(mode="json")

    def get_queryset(self, *args, **kwargs) -> QuerySet[VectorstoreMeta]:
        """
        Return the vectorstores that the user may read, ordered by name.

        :param args: Not used.
        :param kwargs: Not used.
        :returns: The vectorstores.
        """
        return VectorstoreMeta.objects.with_read_permission_for(user=self.request.user).order_by("name")  # type: ignore[attr-defined]


class VectorstoreView(VectorstoreViewBase):
    """Return one vectorstore that the user may read."""

    serializer_class = VectorstoreSerializer

    def get(self, request: Request, *args, **kwargs):
        """
        Return the vectorstore, with ``canDelete`` for the requesting user.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The vectorstore.
        :raises Http404: If it does not exist, or the user may not read it.
        """
        vectorstore = self.get_vectorstore(request, **kwargs)
        return Response(VectorstoreApiVectorstore.from_model(vectorstore, request.user).model_dump(mode="json"))


class VectorstoreStatusView(VectorstoreViewBase):
    """Check a vectorstore's database now, and return its status and statistics."""

    def get(self, request: Request, *args, **kwargs):
        """
        Reconcile the vectorstore's status with its database, now, and return it with its statistics.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The status, message, vector count and statistics.
        :raises Http404: If it does not exist, or the user may not read it.
        """
        vectorstore = self.get_vectorstore(request, **kwargs)
        # the app's Kubernetes Role is read-only: a stalled deploy is provisioned by Beat's check, not here.
        status = self.get_service(vectorstore).reconcile(take_over=False)
        response = VectorstoreApiStatus(
            vectorstore=vectorstore.name,
            status=status,  # type: ignore[arg-type]
            message=vectorstore.status_message,
            vector_count=vectorstore.vector_count,
            stats=vectorstore.stats,
        )
        return Response(response.model_dump(mode="json"))


class VectorstoreDeployView(VectorstoreViewBase):
    """Create the database of a vectorstore that the user owns."""

    def post(self, request: Request, *args, **kwargs):
        """
        Deploy the vectorstore: create its database, and, if self-hosted, its server.

        It returns at once, provisioning, and a Celery task creates the database: follow its
        ``conditions``, ``attempt`` and ``lastError`` with the vectorstore's status. An inactive
        vectorstore, or an api key that the database refuses, is a 400 now. Invalidates the owner's
        cached vectorstores.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The vectorstore, 202 Accepted, or 400 Bad Request if it could not be deployed.
        :raises Http404: If it does not exist, or the user does not own it.
        """
        vectorstore = self.get_vectorstore(request, owner=True, **kwargs)
        try:
            queue.queue_deploy_vectorstore(self.get_service(vectorstore))
        except SmarterException as e:
            return error(str(e))
        vectorstore.refresh_from_db()
        invalidate_all_cached_vectorstores_for_user_profile(vectorstore.user_profile)
        return Response(
            VectorstoreApiVectorstore.from_model(vectorstore, request.user).model_dump(mode="json"),
            status=HTTPStatus.ACCEPTED,
        )


class VectorstoreUndeployView(VectorstoreViewBase):
    """Stop serving a vectorstore that the user owns.

    A self-hosted server's data is kept.
    """

    def post(self, request: Request, *args, **kwargs):
        """
        Queue the task that stops serving the vectorstore, keeping its data, and return at once.

        The infrastructure worker stops it (``undeploy_vectorstore``). Invalidates the owner's cached vectorstores.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The vectorstore, 202 Accepted, with the message ``Undeploy queued.``, or 400 Bad Request.
        :raises Http404: If it does not exist, or the user does not own it.
        """
        vectorstore = self.get_vectorstore(request, owner=True, **kwargs)
        try:
            queue.queue_undeploy_vectorstore(self.get_service(vectorstore))
        except SmarterException as e:
            return error(str(e))
        vectorstore.refresh_from_db()
        invalidate_all_cached_vectorstores_for_user_profile(vectorstore.user_profile)
        return Response(
            VectorstoreApiVectorstore.from_model(vectorstore, request.user).model_dump(mode="json"),
            status=HTTPStatus.ACCEPTED,
        )


class VectorstoreDocumentsView(VectorstoreViewBase):
    """List a vectorstore's documents, or add documents to one that the user owns."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the vectorstore's documents, newest first.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The documents.
        :raises Http404: If it does not exist, or the user may not read it.
        """
        vectorstore = self.get_vectorstore(request, **kwargs)
        documents = vectorstore.documents.order_by("-created_at")  # type: ignore[attr-defined]
        response = VectorstoreApiDocuments(documents=[VectorstoreApiDocument.from_model(row) for row in documents])
        return Response(response.model_dump(mode="json"))

    def post(self, request: Request, *args, **kwargs):
        """
        Add documents to the vectorstore, and queue the new ones to be loaded.

        The text of each file, sent as multipart/form-data, is extracted now, and the file itself is not kept. The
        optional ``metadata``, a JSON object, is stored with each chunk. See
        :mod:`smarter.apps.backoffice.vectorstore.sources`.

        :param request: The request, with files, ``text`` or ``url``.
        :param args: Not used.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The documents added and the duplicates, 202 Accepted, or 400 Bad Request if the request has no
            document, or one can't be read.
        :raises Http404: If the vectorstore does not exist, or the user does not own it.
        """
        vectorstore = self.get_vectorstore(request, owner=True, **kwargs)
        service = self.get_service(vectorstore)
        data = request.data if isinstance(request.data, Mapping) else {}
        try:
            metadata = request_metadata(data)
            result = service.add_documents(request_sources(request.FILES, data), metadata=metadata)
        except (VectorstoreExtractionError, SafeHttpError, ValueError) as e:
            return error(str(e))
        if not result.added and not result.duplicates:
            return error("Provide files, as multipart/form-data, or JSON with text or url.")
        response = VectorstoreApiDocumentsAdded.from_result(result)
        return Response(response.model_dump(mode="json"), status=HTTPStatus.ACCEPTED)


class VectorstoreDocumentView(VectorstoreViewBase):
    """Remove a document, and its chunks, from a vectorstore that the user owns."""

    def delete(self, request: Request, *args, **kwargs):
        """
        Set a document's status to deleting, and queue the Celery task that removes it and its chunks.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``, and ``document_id``.
        :returns: The document's name and status, 202 Accepted.
        :raises Http404: If the vectorstore or the document does not exist, or the user does not own it.
        """
        vectorstore = self.get_vectorstore(request, owner=True, **kwargs)
        document_id = kwargs.get("document_id")
        if document_id is None:
            raise Http404("Document not found")
        document = vectorstore.documents.filter(pk=document_id).first()  # type: ignore[attr-defined]
        if document is None:
            raise Http404("Document not found")
        document = queue.queue_delete_vectorstore_document(document)
        response = VectorstoreApiDocumentDeleted(document=document.name, status=document.status)  # type: ignore[arg-type]
        return Response(response.model_dump(mode="json"), status=HTTPStatus.ACCEPTED)


class VectorstoreSearchView(VectorstoreViewBase):
    """Search a vectorstore that the user may read."""

    def post(self, request: Request, *args, **kwargs):
        """
        Search the vectorstore with the JSON body's ``query``.

        The body may also have ``k``, at most :data:`MAX_SEARCH_RESULTS`, ``searchType``,
        ``scoreThreshold``, ``fetchK``, ``lambdaMult`` and ``filter``.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The results, or 400 Bad Request if the search failed.
        :raises Http404: If it does not exist, or the user may not read it.
        """
        vectorstore = self.get_vectorstore(request, **kwargs)
        data: SmarterDictType = request.data if isinstance(request.data, dict) else {}
        try:
            k = min(int(data.get("k", 4)), MAX_SEARCH_RESULTS)
            results = self.get_service(vectorstore).search(
                query=str(data.get("query") or ""),
                k=k,
                search_type=data.get("searchType", "similarity"),
                score_threshold=data.get("scoreThreshold"),
                fetch_k=data.get("fetchK"),
                lambda_mult=data.get("lambdaMult"),
                metadata_filter=data.get("filter") or None,
            )
        except (SmarterException, ValueError, TypeError) as e:
            return error(str(e))
        response = VectorstoreApiSearchResults(
            vectorstore=vectorstore.name, results=[VectorstoreApiSearchResult.from_result(result) for result in results]
        )
        return Response(response.model_dump(mode="json"))


class VectorstoreSnapshotsView(VectorstoreViewBase):
    """List a vectorstore's snapshots, or take one now."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the vectorstore's snapshots.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The snapshots.
        :raises Http404: If it does not exist, or the user may not read it.
        """
        vectorstore = self.get_vectorstore(request, **kwargs)
        snapshots = vectorstore.snapshots.all()  # type: ignore[attr-defined]
        response = VectorstoreApiSnapshots(snapshots=[VectorstoreApiSnapshot.from_model(row) for row in snapshots])
        return Response(response.model_dump(mode="json"))

    def post(self, request: Request, *args, **kwargs):
        """
        Queue the task that takes a snapshot of the vectorstore, which can take minutes, and return at once.

        The snapshot's status is creating until the task is over. Follow it in the list of snapshots.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``.
        :returns: The snapshot, 201 Created, or 400 Bad Request if the vectorstore isn't ready.
        :raises Http404: If it does not exist, or the user does not own it.
        """
        vectorstore = self.get_vectorstore(request, owner=True, **kwargs)
        try:
            snapshot = queue.queue_snapshot_vectorstore(self.get_service(vectorstore))
        except SmarterException as e:
            return error(str(e))
        return Response(VectorstoreApiSnapshot.from_model(snapshot).model_dump(mode="json"), status=HTTPStatus.CREATED)


class VectorstoreRestoreView(VectorstoreViewBase):
    """Replace a vectorstore's data with one of its snapshots."""

    def post(self, request: Request, *args, **kwargs):
        """
        Replace the vectorstore's data with the snapshot of the url.

        :param request: The request.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorstore_id``, and ``snapshot_id``.
        :returns: The vectorstore, the snapshot and the vector count, or 400 Bad Request if it could not be restored.
        :raises Http404: If the vectorstore or the snapshot does not exist, or the user does not own it.
        """
        vectorstore = self.get_vectorstore(request, owner=True, **kwargs)
        snapshot_id = kwargs.get("snapshot_id")
        if snapshot_id is None:
            raise Http404("Snapshot not found")
        snapshot = VectorstoreSnapshot.objects.filter(vectorstore=vectorstore, pk=snapshot_id).first()
        if snapshot is None:
            raise Http404("Snapshot not found")
        try:
            self.get_service(vectorstore).restore(snapshot)
        except SmarterException as e:
            return error(str(e))
        response = VectorstoreApiRestored(
            vectorstore=vectorstore.name, restored=snapshot.name, vector_count=vectorstore.vector_count
        )
        return Response(response.model_dump(mode="json"))
