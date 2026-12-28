"""
The functions that queue the vectorstore app's Celery tasks.

Every task of the app, other than those of Celery Beat's schedule, is queued by a function of this module, never by
``<task>.delay()`` or ``<task>.apply_async()`` anywhere else: not by the manifest broker, the REST API, the console, the
management commands or the service, and not by the tasks themselves, e.g. a deploy that checks again later (ADR-030,
rule 10, issue #1098). So this module shows what queues each task, and a test patches it alone to keep tasks from a real
worker, which holds real credentials.

Each function first checks what can be checked without changing the cluster, then records what it queued as the
vectorstore's status message, if there is one
(:class:`~smarter.apps.backoffice.vectorstore.enum.VectorstoreQueuedMessage`), and queues the task once the current
transaction commits. The web server only reads the cluster, and the infrastructure worker makes every change (ADR-038,
phase 3, issue #1080). :class:`~smarter.apps.backoffice.vectorstore.service.VectorstoreService` does the work, e.g.
:meth:`~smarter.apps.backoffice.vectorstore.service.VectorstoreService.start_deployment`.

The service and the task modules import this module inside the function that queues, because this module imports each of
them.
"""

from collections.abc import Iterable

from django.db import transaction

from smarter.apps.backoffice.vectorstore.deployment import VectorstoreDeploymentState
from smarter.apps.backoffice.vectorstore.enum import VectorstoreQueuedMessage
from smarter.apps.backoffice.vectorstore.models import (
    VectorstoreDocument,
    VectorstoreDocumentStatus,
    VectorstoreMeta,
    VectorstoreSnapshot,
    VectorstoreStatus,
)
from smarter.apps.backoffice.vectorstore.service import (
    VectorstoreService,
    VectorstoreServiceError,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .documents import delete_vectorstore_document, load_vectorstore_document
from .vectorstore import (
    delete_vectorstore,
    deploy_vectorstore,
    provision_vectorstore,
    snapshot_vectorstore,
    undeploy_vectorstore,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.VECTORSTORE_LOGGING]
)


def queue_deploy_vectorstore(service: VectorstoreService) -> VectorstoreDeploymentState:
    """
    Start a vectorstore's deploy, and queue the task that creates its database.

    It returns at once, with the vectorstore provisioning. The task,
    :func:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore.deploy_vectorstore`, checks the database until it is
    ready, or the deploy fails. Its progress is in
    :attr:`~smarter.apps.backoffice.vectorstore.service.VectorstoreService.deployment`, which the manifest's status
    shows. The manifest broker's ``deploy`` and the REST API's deploy view call this function.

    :param service: The vectorstore's service.
    :returns: The new deploy's state.
    :raises VectorstoreServiceError: If the vectorstore is inactive.
    :raises VectorStoreBackendRejectedError: If the database refuses its api key.
    """
    state = service.start_deployment()
    vectorstore_id = service.vectorstore.pk
    deployment_id = state.id
    transaction.on_commit(lambda: deploy_vectorstore.delay(vectorstore_id, deployment_id))
    return state


def queue_deploy_vectorstore_check(vectorstore_id: int, deployment_id: str, countdown: float) -> None:
    """
    Queue the next check of a deploy.

    The task, :func:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore.deploy_vectorstore`, calls it after each
    check, rather than wait for the database (ADR-030, rule 2).

    :param vectorstore_id: The vectorstore's primary key.
    :param deployment_id: The deploy's id.
    :param countdown: The seconds to wait before the check.
    """
    kwargs = {"vectorstore_id": vectorstore_id, "deployment_id": deployment_id}
    transaction.on_commit(lambda: deploy_vectorstore.apply_async(kwargs=kwargs, countdown=countdown))


def queue_provision_vectorstore(service: VectorstoreService) -> None:
    """
    Queue the task that applies a self-hosted server's changed spec, e.g. its cpu or memory.

    The manifest broker's ``apply`` calls it for a deployed self-hosted vectorstore, and the task is
    :func:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore.provision_vectorstore`. The status does not change,
    and the status message says what was queued.

    :param service: The vectorstore's service.
    """
    vectorstore = service.vectorstore
    vectorstore.status_message = VectorstoreQueuedMessage.PROVISION.value
    vectorstore.save(update_fields=["status_message", "updated_at"])
    vectorstore_id = vectorstore.pk
    transaction.on_commit(lambda: provision_vectorstore.delay(vectorstore_id))


def queue_undeploy_vectorstore(service: VectorstoreService) -> None:
    """
    End the deploy in progress, if any, and queue the task that stops serving a vectorstore.

    The task, :func:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore.undeploy_vectorstore`, deletes a self-hosted
    server, keeping its volume. The manifest broker's ``undeploy`` and the REST API's undeploy view call this function.

    :param service: The vectorstore's service.
    """
    service.finish_deployment()
    service.set_status(service.vectorstore.status, VectorstoreQueuedMessage.UNDEPLOY.value)
    vectorstore_id = service.vectorstore.pk
    transaction.on_commit(lambda: undeploy_vectorstore.delay(vectorstore_id))


def queue_delete_vectorstore(service: VectorstoreService) -> bool:
    """
    Delete a vectorstore now if it was never deployed, or else queue the task that deletes it.

    One that was never deployed has no database, and is deleted with its api key's Secret. A deployed one is kept, with
    the status deleting and the message :attr:`VectorstoreQueuedMessage.DELETE`, until the task,
    :func:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore.delete_vectorstore`, has destroyed its database, so
    that it can be deleted again after a failure. The manifest broker's ``delete`` and the console's delete call this
    function.

    :param service: The vectorstore's service.
    :returns: True if the vectorstore was deleted now, or False if its deletion was queued.
    :raises VectorstoreServiceError: If ``deletionProtection`` is enabled.
    """
    vectorstore = service.vectorstore
    if vectorstore.deletion_protection:
        raise VectorstoreServiceError(
            f"Vectorstore {vectorstore.name} has deletionProtection. Disable it, and apply, to destroy it."
        )
    if not vectorstore.deployed_at:
        logger.debug("vectorstore %s was never deployed: deleting it now, without a task.", vectorstore.name)
        service.delete()
        return True
    service.finish_deployment()
    service.set_status(VectorstoreStatus.DELETING, VectorstoreQueuedMessage.DELETE.value)
    vectorstore_id = vectorstore.pk
    transaction.on_commit(lambda: delete_vectorstore.delay(vectorstore_id))
    return False


def queue_snapshot_vectorstore(service: VectorstoreService) -> VectorstoreSnapshot:
    """
    Record a snapshot that a person requested, and queue the task that takes it.

    A snapshot can take minutes, so the task,
    :func:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore.snapshot_vectorstore`, takes it, rather than the
    request. The REST API's snapshots view calls this function.

    :param service: The vectorstore's service.
    :returns: The snapshot's record, with the status creating.
    :raises VectorstoreServiceError: If the vectorstore isn't ready.
    """
    snapshot = service.start_snapshot()
    snapshot_id = snapshot.pk
    transaction.on_commit(lambda: snapshot_vectorstore.delay(snapshot_id))
    return snapshot


def queue_load_vectorstore_document(document: VectorstoreDocument) -> bool:
    """
    Queue the task that loads a document, if its vectorstore is ready.

    The task is :func:`~smarter.apps.backoffice.vectorstore.tasks.documents.load_vectorstore_document`. While the
    vectorstore isn't ready the document waits, pending, and :func:`queue_pending_documents` queues it once the deploy
    is over.

    :param document: The document.
    :returns: True if the task was queued, or False if the vectorstore isn't ready.
    """
    vectorstore = document.vectorstore
    if vectorstore.status != VectorstoreStatus.READY:
        logger.debug(
            "document %s waits: vectorstore %s is %s, not ready.", document.pk, vectorstore.name, vectorstore.status
        )
        return False
    document_id = document.pk
    transaction.on_commit(lambda: load_vectorstore_document.delay(document_id))
    return True


def queue_load_vectorstore_documents(documents: Iterable[VectorstoreDocument]) -> int:
    """
    Queue the load of each document, with :func:`queue_load_vectorstore_document`.

    :param documents: The documents.
    :returns: The number queued.
    """
    count = 0
    for document in documents:
        queued = queue_load_vectorstore_document(document)
        if queued:
            count += 1
    return count


def queue_pending_documents(vectorstore: VectorstoreMeta) -> int:
    """
    Queue the documents that waited for a vectorstore to be ready: the load of the pending, and the deletion of others.

    Documents may be added, or deleted, while the vectorstore isn't ready. The service calls this function when a deploy
    ends with the vectorstore ready.

    :param vectorstore: The vectorstore.
    :returns: The number queued.
    """
    deleting = vectorstore.documents.filter(status=VectorstoreDocumentStatus.DELETING)  # type: ignore[attr-defined]
    pending = vectorstore.documents.filter(status=VectorstoreDocumentStatus.PENDING)  # type: ignore[attr-defined]
    count = queue_load_vectorstore_documents(pending)
    for document in deleting:
        queue_delete_vectorstore_document(document)
        count += 1
    if count:
        logger.info("%s: queued %s documents that waited.", vectorstore, count)
    return count


def queue_delete_vectorstore_document(document: VectorstoreDocument) -> VectorstoreDocument:
    """
    Set a document's status to deleting, and queue the task that deletes it and its chunks.

    The task is :func:`~smarter.apps.backoffice.vectorstore.tasks.documents.delete_vectorstore_document`. The manifest
    broker's ``documents`` command and the REST API's document view call this function, and so does
    :func:`~smarter.apps.backoffice.vectorstore.tasks.vectorstore.maintain_vectorstores`, for a document whose task was
    lost.

    :param document: The document.
    :returns: The same document.
    """
    if document.status != VectorstoreDocumentStatus.DELETING:
        document.status = VectorstoreDocumentStatus.DELETING
        document.save(update_fields=["status", "updated_at"])
    document_id = document.pk
    transaction.on_commit(lambda: delete_vectorstore_document.delay(document_id))
    return document


__all__ = [
    "queue_delete_vectorstore",
    "queue_delete_vectorstore_document",
    "queue_deploy_vectorstore",
    "queue_deploy_vectorstore_check",
    "queue_load_vectorstore_document",
    "queue_load_vectorstore_documents",
    "queue_pending_documents",
    "queue_provision_vectorstore",
    "queue_snapshot_vectorstore",
    "queue_undeploy_vectorstore",
]
