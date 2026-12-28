"""
The service layer of vectorstores: their lifecycle, documents, search, snapshots and maintenance.

:class:`VectorstoreService` binds a :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreMeta` to its backend
and embeddings model. The manifest broker, the REST API, the Celery tasks and the management commands all go through it.

**Lifecycle**

- :func:`~smarter.apps.backoffice.vectorstore.tasks.queue.queue_deploy_vectorstore` checks the api key, with
  :meth:`~VectorstoreService.start_deployment`, and queues the deploy task, which creates the database. A Pinecone index
  takes a minute or two to initialize, and a self-hosted Qdrant server needs a volume and a pod, so the task checks
  again every few seconds, with :meth:`~VectorstoreService.deployment_step`. It records each condition, retries after
  errors, and fails the deploy after an error that retrying can't fix, or too many checks. See
  :mod:`smarter.apps.backoffice.vectorstore.deployment`.
- :meth:`~VectorstoreService.reconcile`, which Celery Beat runs every few minutes, checks the deployed databases,
  creates a missing index or collection, records the status and statistics, and takes over a deploy whose task was lost.
- :meth:`~VectorstoreService.undeploy` stops serving. A self-hosted server's volume, and so its data, is kept, and a
  managed index is left as it is.
- :meth:`~VectorstoreService.destroy` deletes the database and its data, unless ``deletionProtection`` is enabled.

**Documents** are added with :meth:`~VectorstoreService.add_document`, which extracts and stores their text, and loaded
by :meth:`~VectorstoreService.load_document`, normally in a Celery task.

**Maintenance** is :meth:`~VectorstoreService.maintain`, which Celery Beat runs hourly. It takes snapshots on the
manifest's schedule, deletes those beyond its retention, and finds the documents whose task was lost.
"""

import hashlib
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from django.db import transaction
from django.utils import timezone
from langchain_core.embeddings import Embeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterException, SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .backends import (
    SEARCH_TYPES,
    SearchResult,
    SmarterVectorstoreBackend,
    VectorStoreBackendCredentialsError,
    VectorStoreBackendRejectedError,
    get_backend,
)
from .deployment import (
    CREDENTIALS,
    FALSE,
    INDEX,
    TRUE,
    UNKNOWN,
    VectorstoreDeploymentState,
)
from .embeddings import get_embeddings
from .extract import extract_text
from .manifest.models.vectorstore.const import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_SNAPSHOT_INTERVAL_HOURS,
    DEFAULT_SNAPSHOT_RETENTION,
)
from .models import (
    VectorstoreDocument,
    VectorstoreDocumentSource,
    VectorstoreDocumentStatus,
    VectorstoreMeta,
    VectorstoreSnapshot,
    VectorstoreSnapshotStatus,
    VectorstoreStatus,
)
from .signals import (
    document_load_failed,
    document_loaded,
    vectorstore_deployed,
    vectorstore_destroyed,
    vectorstore_status_changed,
)
from .sources import DocumentSource

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.VECTORSTORE_LOGGING])

API_KEY_SECRET_NAME = "vectorstore_{name}_api_key"
"""The name of the Secret that holds a self-hosted database's generated api key."""

API_KEY_BYTES = 32
"""The number of random bytes in a generated api key."""

STUCK_AFTER = timedelta(minutes=30)
"""How long a document may wait, or be loaded or deleted.

After that its Celery task is lost, and it is queued again.
"""


class VectorstoreServiceError(SmarterException):
    """An operation is not possible in the vectorstore's state, e.g. destroying a protected database."""


@dataclass(frozen=True)
class DocumentsAdded:
    """
    The result of :meth:`VectorstoreService.add_documents`.

    :ivar added: The new documents.
    :ivar duplicates: The vectorstore's existing documents with the same text as one of the request's.
    :ivar queued: Whether the new documents were queued to be loaded, because the vectorstore is ready.
    """

    added: list[VectorstoreDocument]
    duplicates: list[VectorstoreDocument]
    queued: bool


NOT_RETRYABLE = (VectorStoreBackendRejectedError, VectorstoreServiceError)
"""The errors that fail a deploy at once, because retrying would not help, e.g. a refused api key."""


class VectorstoreService:  # pylint: disable=too-many-public-methods
    """
    The operations of one vectorstore.

    :param vectorstore: The vectorstore.
    :param backend: Its backend, e.g. one with an in-memory Qdrant client in tests. By default,
        :func:`~smarter.apps.backoffice.vectorstore.backends.get_backend` creates it when it is first used.
    :param embeddings: Its embeddings model, e.g. a deterministic fake in tests. By default,
        :func:`~smarter.apps.backoffice.vectorstore.embeddings.get_embeddings` creates it when it is first used.
    """

    def __init__(
        self,
        vectorstore: VectorstoreMeta,
        backend: Optional[SmarterVectorstoreBackend] = None,
        embeddings: Optional[Embeddings] = None,
    ):
        self.vectorstore = vectorstore
        self._embeddings = embeddings
        self._backend = backend
        self._deployment: Optional[VectorstoreDeploymentState] = None

    def __repr__(self) -> str:
        """Return the class's name and the vectorstore's name, for debugging."""
        return f"<{self.__class__.__name__} vectorstore={self.vectorstore.name}>"

    @property
    def backend(self) -> SmarterVectorstoreBackend:
        """The vectorstore's backend, created when it is first used."""
        if self._backend is None:
            self._backend = get_backend(self.vectorstore)
        return self._backend

    @property
    def embeddings(self) -> Embeddings:
        """The vectorstore's embeddings model, created when it is first used."""
        if self._embeddings is None:
            self._embeddings = get_embeddings(self.vectorstore)
        return self._embeddings

    def use_auth_secret(self, secret: Optional[Secret]) -> None:
        """
        Connect to the database with another api key than the vectorstore's own.

        A Vectorsearch may name a Secret of its own, e.g. with a read-only api key. Call this method before the
        service's first operation, because a self-hosted server's client is created once.

        :param secret: The Secret that holds the api key, or None for the vectorstore's own.
        """
        self.backend.auth_secret = secret

    def _with_embeddings(self) -> SmarterVectorstoreBackend:
        """
        Return the backend, after giving it the vectorstore's embeddings model if it has none.

        Loading and searching need the model. The other operations don't, so they work without a Provider.

        :returns: The backend.
        :raises smarter.common.exceptions.SmarterConfigurationError: If the vectorstore has no embeddings Provider,
            model or api key.
        """
        backend = self.backend
        if backend._embeddings is None:  # pylint: disable=protected-access
            backend._embeddings = self.embeddings  # pylint: disable=protected-access
        return backend

    # -------------------------------------------------------------------------
    # state
    # -------------------------------------------------------------------------
    def set_status(self, status: str, message: str = "") -> None:
        """
        Save the vectorstore's status and message, and send ``vectorstore_status_changed`` if the status changed.

        :param status: The new status.
        :param message: The reason, or an empty string.
        """
        vectorstore = self.vectorstore
        previous = vectorstore.status
        vectorstore.status = status
        vectorstore.status_message = message
        vectorstore.save(update_fields=["status", "status_message", "updated_at"])
        if previous != status:
            vectorstore_status_changed.send(
                sender=self.__class__, vectorstore=vectorstore, previous=previous, status=status, message=message
            )

    def ensure_api_key(self) -> Secret:
        """
        Return the Secret that holds a self-hosted database's api key, creating it if there is none.

        A new key is random. The Secret belongs to the vectorstore's owner, and is named by :data:`API_KEY_SECRET_NAME`.
        If the owner already has a Secret with that name, it is used.

        :returns: The Secret.
        """
        vectorstore = self.vectorstore
        if vectorstore.api_key_secret:
            return vectorstore.api_key_secret
        name = API_KEY_SECRET_NAME.format(name=vectorstore.name)
        secret = Secret.objects.filter(user_profile=vectorstore.user_profile, name=name).first()
        if secret is None:
            secret = Secret(
                name=name,
                user_profile=vectorstore.user_profile,
                description=f"The API key of self-hosted Vectorstore {vectorstore.name}. Generated by Smarter.",
                encrypted_value=Secret.encrypt(secrets.token_urlsafe(API_KEY_BYTES)),
            )
            secret.save()
        vectorstore.api_key_secret = secret
        vectorstore.save(update_fields=["api_key_secret", "updated_at"])
        return secret

    # -------------------------------------------------------------------------
    # lifecycle
    # -------------------------------------------------------------------------
    @property
    def deployment(self) -> VectorstoreDeploymentState:
        """The progress of the vectorstore's last deploy, read when it is first used."""
        if self._deployment is None:
            self._deployment = VectorstoreDeploymentState.of(self.vectorstore)
        return self._deployment

    def save_deployment(self) -> None:
        """Save the progress of the vectorstore's deploy."""
        self.deployment.save_to(self.vectorstore)

    def start_deployment(self) -> VectorstoreDeploymentState:
        """
        Start a deploy: check what can be checked at once, and record the new deploy, with the status provisioning.

        It creates nothing in the database, which :meth:`deployment_step` does, in the deploy task. It checks that the
        vectorstore is active, and that its database accepts its api key, so that a refused key is an error now, rather
        than a deploy that fails minutes later. A database that can't be reached is not an error yet, because the deploy
        task tries again.

        :returns: The new deploy's state.
        :raises VectorstoreServiceError: If the vectorstore is inactive.
        :raises VectorStoreBackendRejectedError: If the database refuses the api key. The deploy is then recorded as
            failed.
        """
        vectorstore = self.vectorstore
        if not vectorstore.is_active:
            raise VectorstoreServiceError(f"Vectorstore {vectorstore.name} is not active.")
        if not vectorstore.index_name:
            vectorstore.index_name = vectorstore.default_index_name()
        if vectorstore.is_self_hosted:
            self.ensure_api_key()
        state = VectorstoreDeploymentState.start()
        self._deployment = state
        try:
            message = self.backend.check_credentials()
        except NOT_RETRYABLE as e:
            self.record_error(e)
            self.fail_deployment(f"Deploy failed: {e}")
            raise
        except Exception as e:  # pylint: disable=broad-exception-caught
            # e.g. a timeout: the deploy task checks again.
            state.set_condition(CREDENTIALS, UNKNOWN, "Unreachable", str(e))
            state.lastError = str(e)
        else:
            state.set_condition(CREDENTIALS, TRUE, "Accepted", message)
        state.set_condition(INDEX, UNKNOWN, "Pending", "The index is created once the database is ready.")
        vectorstore.deployed_at = timezone.now()
        vectorstore.save(update_fields=["index_name", "deployed_at", "updated_at"])
        self.save_deployment()
        self.set_status(VectorstoreStatus.PROVISIONING, "Deploying.")
        return state

    def record_error(self, error: Exception) -> None:
        """
        Record an error of the vectorstore's deploy or check, and count it.

        An error that shows that the api key was refused also sets the ``Credentials`` condition.

        :param error: The error.
        """
        state = self.deployment
        state.lastError = str(error)
        state.consecutiveErrors += 1
        if isinstance(error, VectorStoreBackendCredentialsError):
            state.set_condition(CREDENTIALS, FALSE, "Refused", str(error))
        self.save_deployment()

    def fail_deployment(self, message: str) -> None:
        """
        End the vectorstore's deploy, and set its status to failed.

        :param message: The reason, for a person.
        """
        state = self.deployment
        state.finishedAt = timezone.now()
        state.nextRetryAt = None
        self.save_deployment()
        self.set_status(VectorstoreStatus.FAILED, message)

    def finish_deployment(self) -> None:
        """End the vectorstore's deploy without changing its status, e.g. when it is ready, or is undeployed."""
        state = self.deployment
        if not state.in_progress:
            return
        state.finishedAt = timezone.now()
        state.nextRetryAt = None
        self.save_deployment()

    def advance_deployment(self, provision: bool = False) -> str:
        """
        Bring the database one step closer to ready, and record its conditions.

        It creates the infrastructure, if ``provision``, observes it, creates the index or collection once the
        infrastructure is ready, and checks whether the index is ready. It never waits: it records what isn't ready yet,
        and the next call checks again.

        :param provision: Whether to create the infrastructure that Smarter runs, e.g. a self-hosted server.
        :returns: The vectorstore's status: provisioning, or ready.
        :raises Exception: Whatever the backend raises, e.g. because the database can't be reached.
        """
        vectorstore = self.vectorstore
        state = self.deployment
        if provision:
            self.provision()
        infrastructure = self.backend.infrastructure_conditions()
        for condition in infrastructure:
            state.set_condition(condition.type, condition.status, condition.reason, condition.message)
        for condition in infrastructure:
            if condition.status != TRUE:
                self.save_deployment()
                self.set_status(VectorstoreStatus.PROVISIONING, condition.message)
                return vectorstore.status
        exists = self.backend.exists()
        credentials = state.condition(CREDENTIALS)
        if credentials is None or credentials.status != TRUE:
            state.set_condition(CREDENTIALS, TRUE, "Accepted", "The database accepted the api key.")
        if not exists:
            self.backend.create()
            logger.info("created %s of %s", vectorstore.index_name, vectorstore)
        ready, message = self.backend.index_ready()
        if not ready:
            state.set_condition(INDEX, FALSE, "Initializing", message)
            self.save_deployment()
            self.set_status(VectorstoreStatus.PROVISIONING, message)
            return vectorstore.status
        state.set_condition(INDEX, TRUE, "Ready", f"{vectorstore.index_name} is ready.")
        state.consecutiveErrors = 0
        self.save_deployment()
        self.refresh_stats()
        self.set_status(VectorstoreStatus.READY, "")
        return vectorstore.status

    def provision(self) -> None:
        """
        Create the database's infrastructure, without waiting for it, and record its url.

        It sends ``vectorstore_deployed``. A managed service has no infrastructure to create, and its url is its
        ApiConnection's.
        """
        vectorstore = self.vectorstore
        self.backend.provision()
        if vectorstore.is_self_hosted:
            vectorstore.endpoint_url = self.backend.kubernetes.endpoint  # type: ignore[attr-defined]
        elif vectorstore.connection:
            vectorstore.endpoint_url = vectorstore.connection.base_url or ""
        vectorstore.save(update_fields=["endpoint_url", "updated_at"])
        self.deployment.provisioned = True
        self.save_deployment()
        vectorstore_deployed.send(sender=self.__class__, vectorstore=vectorstore)

    def deployment_step(self, deployment_id: str) -> Optional[int]:
        """
        Make one check of a deploy, as the deploy task does, and schedule the next one.

        A deploy that another deploy replaced, or that was undeployed, is left alone. An error that retrying can't fix,
        e.g. a refused api key, fails the deploy at once. Any other error is recorded, and the database is checked again
        after a wait that doubles with each error in a row. The deploy fails after
        :data:`~smarter.apps.backoffice.vectorstore.deployment.DEPLOY_MAX_ATTEMPTS` checks. When the database is ready,
        the documents that wait are queued to be loaded.

        :param deployment_id: The id of the deploy that the task runs.
        :returns: The seconds until the next check, or None if the deploy has ended.
        """
        vectorstore = self.vectorstore
        state = self.deployment
        if state.id != deployment_id or not state.in_progress:
            logger.info("%s: deploy %s was replaced, or has ended.", vectorstore, deployment_id)
            return None
        if vectorstore.status != VectorstoreStatus.PROVISIONING:
            logger.info("%s is %s: deploy %s has ended.", vectorstore, vectorstore.status, deployment_id)
            self.finish_deployment()
            return None
        state.attempt += 1
        # this check is due now: if its worker dies, the deploy stalls, and reconcile takes it over.
        state.nextRetryAt = timezone.now()
        try:
            status = self.advance_deployment(provision=not state.provisioned)
        except NOT_RETRYABLE as e:
            self.record_error(e)
            self.fail_deployment(f"Deploy failed: {e}")
            return None
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning(
                "%s: check %s of %s failed: %s", vectorstore, state.attempt, state.maxAttempts, type(e).__name__
            )
            self.record_error(e)
            return self.check_again(str(e))
        if status == VectorstoreStatus.READY:
            self.finish_deployment()
            from .tasks import queue  # pylint: disable=import-outside-toplevel

            queue.queue_pending_documents(self.vectorstore)
            return None
        return self.check_again(vectorstore.status_message)

    def check_again(self, reason: str) -> Optional[int]:
        """
        Schedule the deploy's next check, or fail the deploy if it has made all of its checks.

        :param reason: What the deploy is waiting for, or its last error.
        :returns: The seconds until the next check, or None if the deploy failed.
        """
        state = self.deployment
        if state.attempt >= state.maxAttempts:
            self.fail_deployment(f"Deploy failed after {state.attempt} checks: {reason}")
            return None
        seconds = state.backoff()
        state.nextRetryAt = timezone.now() + timedelta(seconds=seconds)
        self.save_deployment()
        if state.consecutiveErrors:
            message = f"Retrying in {seconds}s, after check {state.attempt} of {state.maxAttempts}: {reason}"
            self.set_status(VectorstoreStatus.PROVISIONING, message)
        return seconds

    def reconcile(self, take_over: bool = True) -> str:
        """
        Check a deployed database, and record its status, conditions and statistics.

        Celery Beat runs it every few minutes. It creates a missing index or collection. It leaves a deploy in progress
        to the deploy task, unless that task was lost, and then takes the deploy over. It also checks the snapshots that
        a ready database is still creating. An error sets the status to
        failed, until a later check succeeds, and is not raised. A vectorstore that is pending, stopped or being deleted
        is not checked.

        :param take_over: Whether it may create the infrastructure of a deploy that it takes over. True for Beat's
            check, which runs on the infrastructure worker. The REST API's status view passes False, because the app's
            Kubernetes Role is read-only (ADR-038, phase 3), and leaves that to Beat's next check.
        :returns: The vectorstore's status.
        """
        vectorstore = self.vectorstore
        if vectorstore.status not in (
            VectorstoreStatus.PROVISIONING,
            VectorstoreStatus.READY,
            VectorstoreStatus.FAILED,
        ):
            return vectorstore.status
        if vectorstore.status == VectorstoreStatus.FAILED and not vectorstore.deployed_at:
            return vectorstore.status
        state = self.deployment
        if state.in_progress and not state.is_stalled():
            return vectorstore.status
        try:
            provision = take_over and state.in_progress and not state.provisioned
            status = self.advance_deployment(provision=provision)
            if status == VectorstoreStatus.READY and state.in_progress:
                self.finish_deployment()
                from .tasks import queue  # pylint: disable=import-outside-toplevel

                queue.queue_pending_documents(self.vectorstore)
            if status == VectorstoreStatus.READY:
                self.refresh_snapshots()
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("the check of %s failed: %s", vectorstore, type(e).__name__)
            self.record_error(e)
            self.set_status(VectorstoreStatus.FAILED, str(e))
        finally:
            vectorstore.last_checked_at = timezone.now()
            vectorstore.save(update_fields=["last_checked_at", "updated_at"])
        return vectorstore.status

    def refresh_stats(self) -> SmarterDictType:
        """
        Read the database's statistics, and save them, and the vector count, on the vectorstore.

        :returns: The statistics.
        """
        stats = self.backend.stats()
        self.vectorstore.stats = stats
        self.vectorstore.vector_count = int(stats.get("vector_count") or 0)
        self.vectorstore.save(update_fields=["stats", "vector_count", "updated_at"])
        return stats

    def delete(self) -> None:
        """
        Delete the vectorstore and its generated api key's Secret, after destroying its database if it was deployed.

        The :func:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore.delete_vectorstore` task calls it, and so does
        :func:`~smarter.apps.backoffice.vectorstore.tasks.queue.queue_delete_vectorstore` for a vectorstore that was
        never deployed.

        :raises VectorstoreServiceError: If the vectorstore was deployed, and ``deletionProtection`` is enabled.
        :raises Exception: Whatever the backend raises when it destroys the database. :meth:`destroy` records it in
            the status message, and the vectorstore is kept.
        """
        vectorstore = self.vectorstore
        if vectorstore.deployed_at:
            self.destroy()
        secret = vectorstore.api_key_secret
        vectorstore.delete()
        if secret is not None:
            secret.delete()

    def undeploy(self) -> None:
        """
        Stop serving the vectorstore, and set its status to stopped.

        A self-hosted server is deleted, and its volume and data are kept. A managed index is left as it is. The
        :func:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore.undeploy_vectorstore` task calls it.

        :raises Exception: Whatever the backend raises, e.g. because the Kubernetes cluster is not available.
        """
        self.backend.stop()
        self.finish_deployment()
        self.set_status(VectorstoreStatus.STOPPED, "Undeployed. Its data is kept. Deploy it again to resume.")

    def destroy(self) -> None:
        """
        Delete the vectorstore's database and all of its data, and send ``vectorstore_destroyed``.

        The vectorstore is kept, pending, and so are its documents, which are loaded again if it is deployed again. The
        records of its snapshots are deleted, and so are the documents that waited to be deleted.

        :raises VectorstoreServiceError: If ``deletionProtection`` is enabled.
        :raises Exception: Whatever the backend raises. The status is then still deleting, with the error as its
            message, so that :meth:`reconcile` doesn't create again what was destroyed.
        """
        vectorstore = self.vectorstore
        if vectorstore.deletion_protection:
            raise VectorstoreServiceError(
                f"Vectorstore {vectorstore.name} has deletionProtection. Disable it, and apply, to destroy it."
            )
        self.finish_deployment()
        self.set_status(VectorstoreStatus.DELETING, "Destroying the database.")
        try:
            self.backend.destroy()
        except Exception as e:
            self.set_status(VectorstoreStatus.DELETING, f"Destroy failed: {e} Delete it again to retry.")
            raise
        vectorstore.vector_count = 0
        vectorstore.stats = {}
        vectorstore.save(update_fields=["vector_count", "stats", "updated_at"])
        vectorstore.documents.filter(status=VectorstoreDocumentStatus.DELETING).delete()  # type: ignore[attr-defined]
        vectorstore.documents.update(  # type: ignore[attr-defined]
            status=VectorstoreDocumentStatus.PENDING, chunk_count=0, loaded_at=None
        )
        vectorstore.snapshots.all().delete()  # type: ignore[attr-defined]
        self.set_status(VectorstoreStatus.PENDING, "Destroyed. Deploy it again to create an empty database.")
        vectorstore_destroyed.send(sender=self.__class__, vectorstore=vectorstore)

    def require_ready(self) -> None:
        """
        Require that the vectorstore is ready and active.

        :raises VectorstoreServiceError: If it is not.
        """
        if self.vectorstore.status != VectorstoreStatus.READY or not self.vectorstore.is_active:
            raise VectorstoreServiceError(
                f"Vectorstore {self.vectorstore.name} is {self.vectorstore.status}, not ready. Deploy it first."
            )

    # -------------------------------------------------------------------------
    # documents
    # -------------------------------------------------------------------------
    def add_document(  # pylint: disable=too-many-positional-arguments,too-many-arguments
        self,
        name: str,
        data: Optional[bytes] = None,
        text: Optional[str] = None,
        content_type: Optional[str] = None,
        source: str = VectorstoreDocumentSource.UPLOAD,
        metadata: Optional[SmarterDictType] = None,
    ) -> tuple[VectorstoreDocument, bool]:
        """
        Extract a document's text, and store it, to be loaded later by :meth:`load_document`.

        A document whose text the vectorstore already has is not added again, unless it waits to be deleted: it is then
        kept, with the new name, source and metadata, and counts as new.

        :param name: The document's name, e.g. its file name or url, shortened to 255 characters.
        :param data: The file's bytes, e.g. a PDF. Not used if there is ``text``.
        :param text: The document's text, instead of ``data``.
        :param content_type: The document's media type, or None to determine it from the name.
        :param source: How the document was added, a
            :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreDocumentSource`.
        :param metadata: The metadata to store with each of its chunks.
        :returns: The document, new or existing, and True if it is new.
        :raises SmarterValueError: If there is neither ``data`` nor ``text``.
        :raises smarter.apps.backoffice.vectorstore.extract.VectorstoreExtractionError: If the text can't be extracted.
        """
        if text is None:
            if data is None:
                raise SmarterValueError("A document requires data or text.")
            text, content_type = extract_text(name, data, content_type)
            size = len(data)
        else:
            content_type = content_type or "text/plain"
            size = len(text.encode("utf-8"))
        sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
        existing = VectorstoreDocument.objects.filter(vectorstore=self.vectorstore, sha256=sha256).first()
        if existing and existing.status != VectorstoreDocumentStatus.DELETING:
            return existing, False
        if existing:
            existing.name = name[:255]
            existing.source = source
            existing.metadata = metadata or {}
            existing.status = VectorstoreDocumentStatus.PENDING
            existing.save(update_fields=["name", "source", "metadata", "status", "updated_at"])
            return existing, True
        document = VectorstoreDocument.objects.create(
            vectorstore=self.vectorstore,
            name=name[:255],
            source=source,
            content_type=content_type or "",
            content=text,
            sha256=sha256,
            size_bytes=size,
            metadata=metadata or {},
        )
        return document, True

    def text_splitter(self) -> RecursiveCharacterTextSplitter:
        """
        Create the text splitter of the vectorstore's chunks.

        :returns: A splitter with the spec's ``chunkSize`` and ``chunkOverlap``, or the default of one that is missing.
            An overlap of 0 is none.
        """
        spec = self.vectorstore.spec or {}
        embeddings_spec = spec.get("embeddings") or {}
        chunk_overlap = embeddings_spec.get("chunkOverlap")
        if chunk_overlap is None:
            chunk_overlap = DEFAULT_CHUNK_OVERLAP
        return RecursiveCharacterTextSplitter(
            chunk_size=embeddings_spec.get("chunkSize") or DEFAULT_CHUNK_SIZE,
            chunk_overlap=chunk_overlap,
        )

    def chunks(self, document: VectorstoreDocument) -> tuple[list[str], list[SmarterDictType]]:
        """
        Split a document into chunks, page by page.

        Each chunk's metadata is the document's, with the document's id, name and source, the chunk's number, and, if
        the document has several pages, the page's.

        :param document: The document.
        :returns: The chunks' texts, and their metadata, in the same order.
        """
        splitter = self.text_splitter()
        texts: list[str] = []
        metadatas: list[SmarterDictType] = []
        pages = document.pages
        for page_number, page in enumerate(pages, start=1):
            for text in splitter.split_text(page):
                metadata = {
                    **(document.metadata or {}),
                    "document_id": document.pk,
                    "document": document.name,
                    "source": document.source,
                    "chunk": len(texts),
                }
                if len(pages) > 1:
                    metadata["page"] = page_number
                texts.append(text)
                metadatas.append(metadata)
        return texts, metadatas

    def load_document(self, document: VectorstoreDocument) -> int:
        """
        Split and embed a document, and load its chunks into the database, replacing those that it had.

        ``chunk_count`` is raised before the chunks are written, so that a load that fails partway leaves no chunk that
        :meth:`delete_document` doesn't know about. It records the document's status, and sends ``document_loaded`` or
        ``document_load_failed``.

        :param document: The document.
        :returns: The number of chunks.
        :raises VectorstoreServiceError: If the vectorstore isn't ready, or the document has no text.
        :raises Exception: Whatever the embeddings model or the backend raises. The document's status is then failed.
        """
        self.require_ready()
        document.status = VectorstoreDocumentStatus.LOADING
        document.status_message = ""
        document.save(update_fields=["status", "status_message", "updated_at"])
        try:
            texts, metadatas = self.chunks(document)
            if not texts:
                raise VectorstoreServiceError(f"{document.name} has no text to load.")
            backend = self._with_embeddings()
            spec = self.vectorstore.spec or {}
            embeddings_spec = spec.get("embeddings") or {}
            batch_size = embeddings_spec.get("batchSize") or 64
            ids = document.chunk_ids(len(texts))
            previous_count = document.chunk_count
            document.chunk_count = max(previous_count, len(texts))
            document.save(update_fields=["chunk_count", "updated_at"])
            backend.upsert(ids=ids, texts=texts, metadatas=metadatas, batch_size=batch_size)
            if previous_count > len(texts):
                # it had more chunks before, e.g. with a smaller chunkSize.
                backend.delete(document.chunk_ids(previous_count)[len(texts) :])
        except Exception as e:
            document.status = self.status_after_load(document, VectorstoreDocumentStatus.FAILED)
            document.status_message = str(e)
            document.save(update_fields=["status", "status_message", "updated_at"])
            document_load_failed.send(sender=self.__class__, document=document, error=str(e))
            raise
        document.status = self.status_after_load(document, VectorstoreDocumentStatus.LOADED)
        document.chunk_count = len(texts)
        document.loaded_at = timezone.now()
        document.save(update_fields=["status", "chunk_count", "loaded_at", "updated_at"])
        document_loaded.send(sender=self.__class__, document=document)
        return len(texts)

    @staticmethod
    def status_after_load(
        document: VectorstoreDocument, status: VectorstoreDocumentStatus
    ) -> VectorstoreDocumentStatus:
        """
        Return the status of a document whose load has ended, which is still deleting if it was deleted meanwhile.

        :param document: The document.
        :param status: The load's result: loaded, or failed.
        :returns: ``status``, or deleting, so that the queued deletion still applies.
        """
        deleting = VectorstoreDocument.objects.filter(pk=document.pk, status=VectorstoreDocumentStatus.DELETING)
        if deleting.exists():
            return VectorstoreDocumentStatus.DELETING
        return status

    def delete_document(self, document: VectorstoreDocument) -> bool:
        """
        Delete a document, after removing its chunks from the database.

        The chunks can be removed only while the vectorstore is ready. Until then the document is kept, because its
        chunks would otherwise stay searchable, with no record of them. A deploy that ends, and maintenance, queue its
        deletion again. A pending vectorstore has no database, so its documents have no chunks.

        :param document: The document.
        :returns: True if the document was deleted, or False if it waits for the vectorstore.
        :raises Exception: Whatever the backend raises. The document is then kept.
        """
        status = self.vectorstore.status
        if document.chunk_count and status != VectorstoreStatus.PENDING:
            if status != VectorstoreStatus.READY:
                logger.info("document %s waits to be deleted: %s is %s.", document.pk, self.vectorstore, status)
                return False
            self.backend.delete(document.chunk_ids())
        document.delete()
        return True

    def add_documents(
        self, sources: Iterable[DocumentSource], metadata: Optional[SmarterDictType] = None
    ) -> DocumentsAdded:
        """
        Add documents, and queue the new ones to be loaded, if the vectorstore is ready.

        A document whose text the vectorstore already has is a duplicate, and is not added again. The documents of a
        vectorstore that isn't ready are loaded once its deploy is over.

        :param sources: The documents, e.g. from :func:`smarter.apps.backoffice.vectorstore.sources.request_sources`.
        :param metadata: The metadata to store with every chunk of every document.
        :returns: The new documents, the duplicates, and whether the new ones were queued.
        :raises smarter.apps.backoffice.vectorstore.extract.VectorstoreExtractionError: If a document's text can't be
            extracted. The documents before it have been added.
        """
        added: list[VectorstoreDocument] = []
        duplicates: list[VectorstoreDocument] = []
        for source in sources:
            document, created = self.add_document(
                name=source.name,
                data=source.data,
                text=source.text,
                content_type=source.content_type,
                source=source.source,
                metadata=metadata,
            )
            if created:
                added.append(document)
            else:
                duplicates.append(document)
        from .tasks import queue  # pylint: disable=import-outside-toplevel

        # each load is queued only while the vectorstore is ready, which queue_load_vectorstore_document checks.
        queued = self.vectorstore.status == VectorstoreStatus.READY
        queue.queue_load_vectorstore_documents(added)
        result = DocumentsAdded(added=added, duplicates=duplicates, queued=queued)
        return result

    def find_document(self, reference: str) -> VectorstoreDocument:
        """
        Find one of the vectorstore's documents, by its id or its name.

        :param reference: The document's id, or its name, e.g. a file name or url.
        :returns: The document.
        :raises VectorstoreServiceError: If no document, or more than one, has that name.
        """
        documents = self.vectorstore.documents.all()  # type: ignore[attr-defined]
        if reference.isdigit():
            document = documents.filter(pk=int(reference)).first()
            if document is not None:
                return document
        named = list(documents.filter(name=reference)[:2])
        if not named:
            raise VectorstoreServiceError(f"Vectorstore {self.vectorstore.name} has no document {reference}.")
        if len(named) > 1:
            raise VectorstoreServiceError(
                f"Vectorstore {self.vectorstore.name} has several documents named {reference}. Name one by its id."
            )
        return named[0]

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
        :param search_type: ``similarity``, ``similarity_score_threshold`` or ``mmr`` (maximal marginal relevance).
        :param score_threshold: The lowest score of a result. Required for ``similarity_score_threshold``.
        :param fetch_k: The number of candidates that ``mmr`` re-ranks. By default, four times ``k``, and at least 20.
        :param lambda_mult: The balance of ``mmr``, from 0, the most diverse, to 1, the most relevant. By default 0.5.
        :param metadata_filter: The metadata values that every result must have, e.g. ``{"source": "url"}``.
        :returns: The results, best first. Those of ``mmr`` have no score.
        :raises VectorstoreServiceError: If the vectorstore isn't ready.
        :raises SmarterValueError: If the query is empty, the search type is unknown, or a required ``score_threshold``
            is missing.
        :raises smarter.apps.backoffice.vectorstore.backends.VectorStoreBackendError: If the database fails.
        """
        self.require_ready()
        if not query or not query.strip():
            raise SmarterValueError("A search requires a query.")
        if search_type not in SEARCH_TYPES:
            raise SmarterValueError(f"search_type must be one of {SEARCH_TYPES}.")
        if search_type == "similarity_score_threshold" and score_threshold is None:
            raise SmarterValueError("score_threshold is required when search_type is similarity_score_threshold.")
        return self._with_embeddings().search(
            query,
            k=k,
            search_type=search_type,
            score_threshold=score_threshold,
            fetch_k=fetch_k,
            lambda_mult=lambda_mult,
            metadata_filter=metadata_filter,
        )

    # -------------------------------------------------------------------------
    # dumps
    # -------------------------------------------------------------------------
    def start_snapshot(self, scheduled: bool = False) -> VectorstoreSnapshot:
        """
        Record a new snapshot, creating, which :meth:`take_snapshot` then takes.

        :param scheduled: Whether maintenance takes it, rather than a person.
        :returns: The snapshot's record.
        :raises VectorstoreServiceError: If the vectorstore isn't ready.
        """
        self.require_ready()
        vectorstore = self.vectorstore
        name = f"{vectorstore.index_name}-{timezone.now():%Y%m%d-%H%M%S}"
        snapshot = VectorstoreSnapshot.objects.create(
            vectorstore=vectorstore, name=name, scheduled=scheduled, vector_count=vectorstore.vector_count
        )
        return snapshot

    def take_snapshot(self, snapshot: VectorstoreSnapshot) -> VectorstoreSnapshot:
        """
        Take a snapshot of the database now, a Qdrant snapshot or a Pinecone backup, for its record.

        It can take minutes, so it runs in a Celery task, never in a request.

        :param snapshot: The record, from :meth:`start_snapshot`.
        :returns: The record, ready, or creating if the database hasn't finished the snapshot. See
            :meth:`refresh_snapshots`.
        :raises VectorstoreServiceError: If the vectorstore isn't ready. The record is kept, failed.
        :raises Exception: Whatever the backend raises. The record is kept, failed.
        """
        vectorstore = self.vectorstore
        try:
            self.require_ready()
            info = self.backend.create_snapshot(snapshot.name)
        except Exception as e:
            snapshot.status = VectorstoreSnapshotStatus.FAILED
            snapshot.status_message = str(e)
            snapshot.save(update_fields=["status", "status_message", "updated_at"])
            raise
        snapshot.name = info.name
        snapshot.size_bytes = info.size_bytes
        snapshot.status = VectorstoreSnapshotStatus.READY if info.ready else VectorstoreSnapshotStatus.CREATING
        snapshot.save(update_fields=["name", "size_bytes", "status", "updated_at"])
        vectorstore.last_snapshot_at = timezone.now()
        vectorstore.save(update_fields=["last_snapshot_at", "updated_at"])
        return snapshot

    def refresh_snapshots(self) -> None:
        """
        Check the snapshots that are still being created, and record those that are ready, or failed.

        Pinecone creates a backup in the background. One that the database doesn't know :data:`STUCK_AFTER` after it was
        requested has lost its Celery task, and failed. An error of the database is logged, and the next call checks
        again.
        """
        snapshots = self.vectorstore.snapshots  # type: ignore[attr-defined]
        cutoff = timezone.now() - STUCK_AFTER
        lost = set(snapshots.filter(updated_at__lt=cutoff).values_list("pk", flat=True))
        for snapshot in snapshots.filter(status=VectorstoreSnapshotStatus.CREATING):
            try:
                info = self.backend.snapshot_info(snapshot.name)
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.warning("could not check %s: %s", snapshot, type(e).__name__)
                continue
            if info is None:
                if snapshot.pk not in lost:
                    continue
                snapshot.status = VectorstoreSnapshotStatus.FAILED
                snapshot.status_message = "The snapshot was not finished."
            elif info.failed:
                snapshot.status = VectorstoreSnapshotStatus.FAILED
                snapshot.status_message = "The database could not create the snapshot."
            elif info.ready:
                snapshot.status = VectorstoreSnapshotStatus.READY
                snapshot.size_bytes = info.size_bytes
            else:
                continue
            snapshot.save(update_fields=["status", "status_message", "size_bytes", "updated_at"])

    def prune_snapshots(self, retention: Optional[int] = None) -> int:
        """
        Delete the snapshots beyond the retention, oldest first, and the records of those that failed.

        A snapshot that the database can't delete is logged and kept, and the next call tries again.

        :param retention: The number to keep. By default, the manifest's ``snapshotRetention``, or 7.
        :returns: The number deleted.
        """
        if not retention:
            retention = self.vectorstore.maintenance.get("snapshotRetention")
        if not retention:
            retention = DEFAULT_SNAPSHOT_RETENTION
        snapshots = self.vectorstore.snapshots  # type: ignore[attr-defined]
        removed = 0
        for snapshot in snapshots.filter(status=VectorstoreSnapshotStatus.FAILED):
            snapshot.delete()
            removed += 1
        for snapshot in snapshots.exclude(status=VectorstoreSnapshotStatus.FAILED).order_by("-created_at")[retention:]:
            try:
                self.backend.delete_snapshot(snapshot.name)
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.warning("could not delete %s: %s", snapshot, type(e).__name__)
                continue
            snapshot.delete()
            removed += 1
        return removed

    def restore(self, snapshot: VectorstoreSnapshot) -> None:
        """
        Replace the database's data with a snapshot's, and refresh the vectorstore's statistics.

        The records of the documents are not changed, so those that were loaded after the snapshot are no longer in the
        database, although their status is loaded.

        :param snapshot: The snapshot.
        :raises VectorstoreServiceError: If the vectorstore or the snapshot isn't ready. Pinecone deletes the index
            before it restores a backup, so restoring an unfinished one would lose the data.
        :raises SmarterValueError: If the snapshot belongs to another vectorstore.
        :raises smarter.apps.backoffice.vectorstore.backends.VectorStoreBackendError: If the database can't restore it.
        """
        self.require_ready()
        if snapshot.vectorstore_id != self.vectorstore.pk:  # type: ignore[attr-defined]
            raise SmarterValueError("The snapshot is not one of this vectorstore's.")
        if snapshot.status != VectorstoreSnapshotStatus.READY:
            raise VectorstoreServiceError(f"Snapshot {snapshot.name} is {snapshot.status}, not ready.")
        self.backend.restore_snapshot(snapshot.name)
        self.refresh_stats()

    # -------------------------------------------------------------------------
    # maintenance
    # -------------------------------------------------------------------------
    def snapshot_due(self, now=None) -> bool:
        """
        Return whether a scheduled snapshot is due.

        :param now: The current time, by default ``timezone.now()``.
        :returns: True if the manifest enables snapshots, and none was taken within its ``snapshotIntervalHours``.
        """
        maintenance = self.vectorstore.maintenance
        if not maintenance.get("snapshots", True):
            return False
        last = self.vectorstore.last_snapshot_at
        hours = maintenance.get("snapshotIntervalHours") or DEFAULT_SNAPSHOT_INTERVAL_HOURS
        if last is None:
            return True
        if now is None:
            now = timezone.now()
        due = now - last >= timedelta(hours=hours)
        return due

    def stuck_documents(self, now=None):
        """
        Return the documents whose Celery task was lost.

        :param now: The current time, by default ``timezone.now()``.
        :returns: The queryset of the documents that are pending, loading or deleting, and haven't changed for
            :data:`STUCK_AFTER`.
        """
        cutoff = (now or timezone.now()) - STUCK_AFTER
        return self.vectorstore.documents.filter(  # type: ignore[attr-defined]
            status__in=[
                VectorstoreDocumentStatus.PENDING,
                VectorstoreDocumentStatus.LOADING,
                VectorstoreDocumentStatus.DELETING,
            ],
            updated_at__lt=cutoff,
        )

    def maintain(self, now=None) -> SmarterDictType:
        """
        Run the scheduled maintenance of the vectorstore.

        It checks the database, with :meth:`reconcile`. If the database is ready, and the vectorstore active, it takes a
        snapshot if one is due, deletes the old ones, and finds the documents whose task was lost. A snapshot that fails
        is logged, and does not stop the rest.

        :param now: The current time, by default ``timezone.now()``.
        :returns: The ``status``, the name of the ``snapshot`` taken, or None, the number of snapshots ``pruned``, and
            in ``retry`` the ids of the documents for the caller to queue again.
        """
        now = now or timezone.now()
        result: SmarterDictType = {"status": self.reconcile(), "snapshot": None, "pruned": 0, "retry": []}
        if result["status"] != VectorstoreStatus.READY or not self.vectorstore.is_active:
            return result
        if self.snapshot_due(now):
            try:
                snapshot = self.start_snapshot(scheduled=True)
                result["snapshot"] = self.take_snapshot(snapshot).name
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.warning("the snapshot of %s failed: %s", self.vectorstore, type(e).__name__)
        result["pruned"] = self.prune_snapshots()
        result["retry"] = list(self.stuck_documents(now).values_list("pk", flat=True))
        with transaction.atomic():
            self.vectorstore.last_maintenance_at = now
            self.vectorstore.save(update_fields=["last_maintenance_at", "updated_at"])
        return result


__all__ = ["API_KEY_SECRET_NAME", "VectorstoreService", "VectorstoreServiceError"]
