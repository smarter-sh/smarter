"""
Celery tasks that deploy, change, check and maintain vectorstores.

- :func:`deploy_vectorstore` creates a vectorstore's database, and checks it until it is ready. Each run checks once,
  and queues the next one, rather than wait.
- :func:`provision_vectorstore`, :func:`undeploy_vectorstore` and :func:`delete_vectorstore` apply a self-hosted
  server's changed spec, stop serving, and destroy the database, then delete the vectorstore. The web server only reads
  the cluster, and the infrastructure worker makes every change (ADR-038, phase 3, issue #1080).
- :func:`snapshot_vectorstore` takes the snapshot, or backup, that a person requested.
- :func:`reconcile_vectorstores`, which Celery Beat runs every few minutes, checks the deployed vectorstores, records
  their status, conditions and statistics, and takes over a deploy whose task was lost.
- :func:`maintain_vectorstores`, which Celery Beat runs hourly, takes snapshots on each manifest's schedule, deletes
  those beyond its retention, and queues again the documents whose task was lost.

The first five are queued by the functions of :mod:`smarter.apps.backoffice.vectorstore.tasks.queue`, never with
``.delay()`` (ADR-030, rule 10).
"""

from typing import Optional

from smarter.apps.backoffice.vectorstore.const import TASK_NAME_PREFIX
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
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.VECTORSTORE_LOGGING]
)

# snapshots and reconciliation manage vector databases, which can take minutes, so they run
# in the infrastructure queue, and never block the operational tasks.
INFRASTRUCTURE_QUEUE = smarter_settings.app_infrastructure_tasks_celery_task_queue
"""
The Celery queue of these tasks, which the infrastructure worker processes.

They manage vector databases, which can take minutes, so they never hold a worker of the operational tasks.
"""


@app.task(name=f"{TASK_NAME_PREFIX}.deploy_vectorstore", queue=INFRASTRUCTURE_QUEUE)
def deploy_vectorstore(vectorstore_id: int, deployment_id: str) -> Optional[str]:
    """
    Make one check of a vectorstore's deploy, and queue the next one, until the deploy ends.

    The first check creates the database's infrastructure, e.g. a self-hosted server. Each check records the deploy's
    conditions, and creates the index once the infrastructure is ready. The next one is a few seconds later while the
    deploy waits, and later after each error in a row. A check never waits, so a deploy that takes many minutes never
    holds a worker. See :meth:`smarter.apps.backoffice.vectorstore.service.VectorstoreService.deployment_step`.

    :param vectorstore_id: The vectorstore's primary key.
    :param deployment_id: The deploy's id. The checks of a deploy that another deploy replaced stop.
    :returns: The vectorstore's status after the check, or None if it does not exist.
    """
    vectorstore = queued_vectorstore(vectorstore_id)
    if vectorstore is None:
        return None
    service = VectorstoreService(vectorstore)
    countdown = service.deployment_step(deployment_id)
    if countdown is not None:
        from . import queue  # pylint: disable=import-outside-toplevel

        queue.queue_deploy_vectorstore_check(vectorstore_id, deployment_id, countdown)
    return service.vectorstore.status


def queued_vectorstore(vectorstore_id: int) -> Optional[VectorstoreMeta]:
    """
    Return the vectorstore that a task was queued for, with the related objects that its backend needs.

    :param vectorstore_id: The vectorstore's primary key.
    :returns: The vectorstore, or None, with a logged warning, if it no longer exists.
    """
    vectorstore = (
        VectorstoreMeta.objects.select_related("user_profile", "connection", "api_key_secret")
        .filter(pk=vectorstore_id)
        .first()
    )
    if vectorstore is None:
        logger.warning("vectorstore %s does not exist.", vectorstore_id)
    return vectorstore


def record_task_failure(service: VectorstoreService, action: str, error: Exception) -> None:
    """
    Record that a queued change to a vectorstore failed, as its status message, without changing its status.

    Whoever queued the change has already been answered, so they see the failure in the output of ``describe``, or in
    the web console. :meth:`~smarter.apps.backoffice.vectorstore.service.VectorstoreService.destroy` records its own
    failure, with the status deleting.

    :param service: The vectorstore's service.
    :param action: The change that failed, e.g. ``Undeploy``.
    :param error: The error.
    """
    message = f"{action} failed: {error}"
    logger.error("%s of %s failed: %s", action, service.vectorstore, type(error).__name__)
    service.set_status(service.vectorstore.status, message)


@app.task(name=f"{TASK_NAME_PREFIX}.provision_vectorstore", queue=INFRASTRUCTURE_QUEUE)
def provision_vectorstore(vectorstore_id: int) -> Optional[str]:
    """
    Apply the changed spec of a deployed self-hosted vectorstore to its server, e.g. its cpu or memory.

    Queued by :func:`~smarter.apps.backoffice.vectorstore.tasks.queue.queue_provision_vectorstore`, when the manifest
    broker applies a changed spec. A failure is recorded on the vectorstore, not raised.

    :param vectorstore_id: The vectorstore's id.
    :returns: The vectorstore's status, or None if it does not exist.
    """
    vectorstore = queued_vectorstore(vectorstore_id)
    if vectorstore is None:
        return None
    service = VectorstoreService(vectorstore)
    try:
        service.backend.provision()
    except Exception as e:  # pylint: disable=broad-exception-caught
        record_task_failure(service, "Provisioning", e)
        return service.vectorstore.status
    service.set_status(service.vectorstore.status, "")
    return service.vectorstore.status


@app.task(name=f"{TASK_NAME_PREFIX}.undeploy_vectorstore", queue=INFRASTRUCTURE_QUEUE)
def undeploy_vectorstore(vectorstore_id: int) -> Optional[str]:
    """
    Stop serving a vectorstore: delete a self-hosted server, keeping its volume and data.

    :func:`~smarter.apps.backoffice.vectorstore.tasks.queue.queue_undeploy_vectorstore` queues it. A failure is recorded
    on the vectorstore, not raised.

    :param vectorstore_id: The vectorstore's primary key.
    :returns: The vectorstore's status, or None if it does not exist.
    """
    vectorstore = queued_vectorstore(vectorstore_id)
    if vectorstore is None:
        return None
    service = VectorstoreService(vectorstore)
    try:
        service.undeploy()
    except Exception as e:  # pylint: disable=broad-exception-caught
        record_task_failure(service, "Undeploy", e)
    return service.vectorstore.status


@app.task(name=f"{TASK_NAME_PREFIX}.delete_vectorstore", queue=INFRASTRUCTURE_QUEUE)
def delete_vectorstore(vectorstore_id: int) -> bool:
    """
    Destroy a vectorstore's database and data, then delete the vectorstore and its api key's Secret.

    :func:`~smarter.apps.backoffice.vectorstore.tasks.queue.queue_delete_vectorstore` queues it. After a failure the
    vectorstore is kept, with the reason as its status message, so that it can be deleted again.

    :param vectorstore_id: The vectorstore's primary key.
    :returns: True if the vectorstore was deleted.
    """
    vectorstore = queued_vectorstore(vectorstore_id)
    if vectorstore is None:
        return False
    service = VectorstoreService(vectorstore)
    try:
        service.delete()
    except VectorstoreServiceError as e:
        # e.g. deletionProtection, enabled since the deletion was queued.
        record_task_failure(service, "Delete", e)
        return False
    except Exception as e:  # pylint: disable=broad-exception-caught
        # destroy() has recorded the failure, as the status message.
        logger.error("could not delete %s: %s", service.vectorstore, type(e).__name__)
        return False
    logger.info("deleted vectorstore %s", vectorstore_id)
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.snapshot_vectorstore", queue=INFRASTRUCTURE_QUEUE)
def snapshot_vectorstore(snapshot_id: int) -> Optional[str]:
    """
    Take a snapshot, or backup, that was requested, then delete those beyond the vectorstore's retention.

    :func:`~smarter.apps.backoffice.vectorstore.tasks.queue.queue_snapshot_vectorstore` queues it. A failure is recorded
    on the snapshot, not raised, and the snapshot's record is kept until the next maintenance.

    :param snapshot_id: The primary key of the snapshot's record.
    :returns: The snapshot's status, or None if its record does not exist.
    """
    snapshot = (
        VectorstoreSnapshot.objects.select_related(
            "vectorstore__user_profile", "vectorstore__connection", "vectorstore__api_key_secret"
        )
        .filter(pk=snapshot_id)
        .first()
    )
    if snapshot is None:
        logger.warning("snapshot %s does not exist.", snapshot_id)
        return None
    service = VectorstoreService(snapshot.vectorstore)
    try:
        service.take_snapshot(snapshot)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.error("the snapshot of %s failed: %s", snapshot.vectorstore, type(e).__name__)
        return snapshot.status
    service.prune_snapshots()
    return snapshot.status


@app.task(name=f"{TASK_NAME_PREFIX}.reconcile_vectorstores", queue=INFRASTRUCTURE_QUEUE)
def reconcile_vectorstores() -> dict[str, str]:
    """
    Check every vectorstore that is deployed or being deployed, and record its status.

    Celery Beat runs it every few minutes. See
    :meth:`smarter.apps.backoffice.vectorstore.service.VectorstoreService.reconcile`.

    :returns: The status of each vectorstore, by its string form.
    """
    vectorstores = VectorstoreMeta.objects.filter(
        status__in=[VectorstoreStatus.PROVISIONING, VectorstoreStatus.READY, VectorstoreStatus.FAILED],
        deployed_at__isnull=False,
    ).select_related("user_profile", "connection", "api_key_secret")
    return {str(vectorstore): VectorstoreService(vectorstore).reconcile() for vectorstore in vectorstores}


def _requeue(document_ids: list[int]) -> None:
    """
    Queue again the deletion, or the load, of the documents whose task was lost.

    :param document_ids: The documents' ids.
    """
    from . import queue  # pylint: disable=import-outside-toplevel

    for document in VectorstoreDocument.objects.filter(pk__in=document_ids):
        if document.status == VectorstoreDocumentStatus.DELETING:
            queue.queue_delete_vectorstore_document(document)
        else:
            queue.queue_load_vectorstore_document(document)


@app.task(name=f"{TASK_NAME_PREFIX}.maintain_vectorstores", queue=INFRASTRUCTURE_QUEUE)
def maintain_vectorstores() -> SmarterDictType:
    """
    Run the scheduled maintenance of every vectorstore that is ready and active.

    Celery Beat runs it hourly. The failure of one vectorstore's maintenance is logged, and does not stop the others'.
    See :meth:`smarter.apps.backoffice.vectorstore.service.VectorstoreService.maintain`.

    :returns: What was done for each vectorstore, by its string form, or its ``error``.
    """
    results: SmarterDictType = {}
    vectorstores = VectorstoreMeta.objects.filter(status=VectorstoreStatus.READY, is_active=True).select_related(
        "user_profile", "connection", "api_key_secret"
    )
    for vectorstore in vectorstores:
        try:
            result = VectorstoreService(vectorstore).maintain()
            _requeue(result["retry"])
            results[str(vectorstore)] = result
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error("the maintenance of %s failed: %s", vectorstore, type(e).__name__)
            results[str(vectorstore)] = {"error": str(e)}
    return results


__all__ = [
    "delete_vectorstore",
    "deploy_vectorstore",
    "maintain_vectorstores",
    "provision_vectorstore",
    "queued_vectorstore",
    "reconcile_vectorstores",
    "record_task_failure",
    "snapshot_vectorstore",
    "undeploy_vectorstore",
]
