"""
Celery tasks that load and delete a vectorstore's documents.

- :func:`load_vectorstore_document` splits a document into chunks, embeds them, and loads them.
- :func:`delete_vectorstore_document` removes a document's chunks, then deletes the document.

Each is queued by a function of :mod:`smarter.apps.backoffice.vectorstore.tasks.queue`, never with ``.delay()``
(ADR-030, rule 10).
"""

from typing import Optional

from smarter.apps.backoffice.vectorstore.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.vectorstore.models import (
    VectorstoreDocument,
    VectorstoreDocumentStatus,
)
from smarter.apps.backoffice.vectorstore.service import VectorstoreService
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.VECTORSTORE_LOGGING]
)
QUEUE = smarter_settings.app_llmclient_tasks_celery_task_queue
"""The Celery queue of these tasks, which the worker for LLMClients' tasks processes."""


@app.task(name=f"{TASK_NAME_PREFIX}.load_vectorstore_document", queue=QUEUE)
def load_vectorstore_document(document_id: int) -> Optional[int]:
    """
    Split and embed a document, and load it into its vectorstore.

    A failure is logged, and recorded on the document, not raised. A document whose vectorstore isn't ready stays as it
    is.

    :param document_id: The document's primary key.
    :returns: The number of chunks, or None if the document does not exist, is being deleted, or could not be loaded.
    """
    document = VectorstoreDocument.objects.select_related("vectorstore").filter(pk=document_id).first()
    if document is None:
        return None
    if document.status == VectorstoreDocumentStatus.DELETING:
        logger.info("document %s is being deleted: it is not loaded.", document_id)
        return None
    try:
        return VectorstoreService(document.vectorstore).load_document(document)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.warning("document %s of %s failed to load: %s", document_id, document.vectorstore, type(e).__name__)
        return None


@app.task(name=f"{TASK_NAME_PREFIX}.delete_vectorstore_document", queue=QUEUE)
def delete_vectorstore_document(document_id: int) -> bool:
    """
    Remove a document's chunks from its vectorstore, then delete the document.

    A document that was added again since its deletion was queued is no longer deleting, and is kept.

    :param document_id: The document's primary key.
    :returns: True if the document was deleted, or False if it does not exist, is kept, or waits for its vectorstore to
        be ready.
    :raises Exception: Whatever the database raises. The document is then kept, and maintenance queues it again.
    """
    document = VectorstoreDocument.objects.select_related("vectorstore").filter(pk=document_id).first()
    if document is None:
        return False
    if document.status != VectorstoreDocumentStatus.DELETING:
        logger.info("document %s is %s, not deleting: it is kept.", document_id, document.status)
        return False
    return VectorstoreService(document.vectorstore).delete_document(document)


__all__ = ["delete_vectorstore_document", "load_vectorstore_document"]
