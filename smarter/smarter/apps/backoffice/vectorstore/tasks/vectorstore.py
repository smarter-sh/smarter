"""
Celery tasks that deploy, change, check and maintain vectorstores.

- :func:`deploy_vectorstore`: create a vectorstore's database, and check it until it is ready. Each run checks once,
  and queues itself again, rather than waiting.
- :func:`provision_vectorstore`, :func:`undeploy_vectorstore` and :func:`delete_vectorstore`: apply a self-hosted
  server's changed spec, stop serving, and destroy the database, then delete the vectorstore. The web server only
  reads the cluster, and the infrastructure worker makes every change (ADR-038, phase 3, issue #1080).
- :func:`snapshot_vectorstore`: take a snapshot, or backup, on request.
- :func:`reconcile_vectorstores`: Celery Beat, every few minutes. Check deployed vectorstores, record their status,
  conditions and statistics, and take over a deploy whose task was lost.
- :func:`maintain_vectorstores`: Celery Beat, hourly. Take snapshots on each manifest's schedule, prune them to its
  retention, and queue documents whose task was lost again.

Each is queued by a function of :mod:`smarter.apps.backoffice.vectorstore.tasks.queue`, never with ``.delay()`` (ADR-030,
rule 10).
"""

from typing import Optional

from smarter.apps.backoffice.vectorstore.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.vectorstore.models import (
    VectorstoreDocument,
    VectorstoreDocumentStatus,
    VectorstoreMeta,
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


@app.task(name=f"{TASK_NAME_PREFIX}.deploy_vectorstore", queue=INFRASTRUCTURE_QUEUE)
def deploy_vectorstore(vectorstore_id: int, deployment_id: str) -> Optional[str]:
    """
    Make one check of a vectorstore's deploy, and queue the next one, until the deploy ends.

    The first check creates the database's infrastructure, e.g. a self-hosted server, and each
    check records the deploy's conditions, creates the index once the infrastructure is ready, and
    says when to check again: every few seconds while it waits, and later after each error in a
    row. A check never waits, so a deploy that takes many minutes never holds a worker. See
    :meth:`smarter.apps.backoffice.vectorstore.service.VectorstoreService.deployment_step`.

    :param vectorstore_id: The vectorstore's id.
    :param deployment_id: The deploy's id. A deploy that another deploy replaced stops.
    :returns: The vectorstore's status after the check, or None if it does not exist.
    """
    vectorstore = queued_vectorstore(vectorstore_id)
    if vectorstore is None:
        return None
    service = VectorstoreService(vectorstore)
    countdown = service.deployment_step(deployment_id)
    if countdown is not None:
        from smarter.apps.backoffice.vectorstore.tasks import (
            queue,  # pylint: disable=import-outside-toplevel
        )

        queue.queue_deploy_vectorstore_check(vectorstore_id, deployment_id, countdown)
    return service.vectorstore.status


def queued_vectorstore(vectorstore_id: int) -> Optional[VectorstoreMeta]:
    """
    Read a vectorstore that a task was queued for, with what its backend needs.

    :param vectorstore_id: The vectorstore's id.
    :returns: The vectorstore, or None, logged, if it no longer exists.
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
    Record that a queued change to a vectorstore failed, as its status message, keeping its status.

    Whoever queued the change has already been answered, so this is where they see why: describe, and the
    console. :meth:`~smarter.apps.backoffice.vectorstore.service.VectorstoreService.destroy` records its own failure, failed.

    :param service: The vectorstore's service.
    :param action: What failed, e.g. ``Undeploy``.
    :param error: Why.
    """
    message = f"{action} failed: {error}"
    logger.error("%s of %s", message, service.vectorstore)
    service.set_status(service.vectorstore.status, message)


@app.task(name=f"{TASK_NAME_PREFIX}.provision_vectorstore", queue=INFRASTRUCTURE_QUEUE)
def provision_vectorstore(vectorstore_id: int) -> Optional[str]:
    """
    Apply a deployed self-hosted vectorstore's changed server, e.g. its cpu or memory.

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
    Stop serving a vectorstore: a self-hosted server is deleted, and its volume and data kept.

    Queued by :func:`~smarter.apps.backoffice.vectorstore.tasks.queue.queue_undeploy_vectorstore`. A failure is recorded
    on the vectorstore, not raised.

    :param vectorstore_id: The vectorstore's id.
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
    Destroy a vectorstore's database and data, then delete the vectorstore and its api key Secret.

    Queued by :func:`~smarter.apps.backoffice.vectorstore.tasks.queue.queue_delete_vectorstore`. A failure keeps the
    vectorstore, with why, so that it can be deleted again.

    :param vectorstore_id: The vectorstore's id.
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
        # destroy() has recorded the failure, failed.
        logger.error("could not delete %s: %s", service.vectorstore, e)
        return False
    logger.info("deleted vectorstore %s", vectorstore_id)
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.snapshot_vectorstore", queue=INFRASTRUCTURE_QUEUE)
def snapshot_vectorstore(vectorstore_id: int) -> Optional[str]:
    """Take a snapshot, or backup, of a vectorstore.

    :returns: its name.
    """
    vectorstore = VectorstoreMeta.objects.filter(pk=vectorstore_id).first()
    if vectorstore is None:
        return None
    service = VectorstoreService(vectorstore)
    snapshot = service.snapshot(scheduled=False)
    service.prune_snapshots()
    return snapshot.name


@app.task(name=f"{TASK_NAME_PREFIX}.reconcile_vectorstores", queue=INFRASTRUCTURE_QUEUE)
def reconcile_vectorstores() -> dict[str, str]:
    """Bring every deployed vectorstore to ready, and record its status.

    :returns: each one's status, by name.
    """
    vectorstores = VectorstoreMeta.objects.filter(
        status__in=[VectorstoreStatus.PROVISIONING, VectorstoreStatus.READY, VectorstoreStatus.FAILED],
        deployed_at__isnull=False,
    ).select_related("user_profile", "connection", "api_key_secret")
    return {str(vectorstore): VectorstoreService(vectorstore).reconcile() for vectorstore in vectorstores}


def _requeue(document_ids: list[int]) -> None:
    """
    Queue again the documents whose task was lost: a deletion, or a load.

    :param document_ids: The documents' ids.
    """
    from smarter.apps.backoffice.vectorstore.tasks import (
        queue,  # pylint: disable=import-outside-toplevel
    )

    for document in VectorstoreDocument.objects.filter(pk__in=document_ids):
        if document.status == VectorstoreDocumentStatus.DELETING:
            queue.queue_delete_vectorstore_document(document)
        else:
            queue.queue_load_vectorstore_document(document)


@app.task(name=f"{TASK_NAME_PREFIX}.maintain_vectorstores", queue=INFRASTRUCTURE_QUEUE)
def maintain_vectorstores() -> SmarterDictType:
    """The scheduled maintenance of every ready vectorstore.

    :returns: what was done, by name.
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
            logger.error("%s: %s", vectorstore, e)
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
