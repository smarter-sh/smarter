"""
Celery tasks that load and delete a vectorstore's documents.

- :func:`load_vectorstore_document`: split, embed and load a document.
- :func:`delete_vectorstore_document`: remove a document's chunks, then the document.

Each is queued by a function of :mod:`smarter.apps.backoffice.vectorstore.tasks.queue`, never with ``.delay()`` (ADR-030,
rule 10).
"""

from typing import Optional

from smarter.apps.backoffice.vectorstore.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.vectorstore.models import VectorstoreDocument
from smarter.apps.backoffice.vectorstore.service import VectorstoreService
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.VECTORSTORE_LOGGING]
)
QUEUE = smarter_settings.app_llmclient_tasks_celery_task_queue


@app.task(name=f"{TASK_NAME_PREFIX}.load_vectorstore_document", queue=QUEUE)
def load_vectorstore_document(document_id: int) -> Optional[int]:
    """
    Split, embed and load a document.

    :returns: the number of chunks, or None if the document does not exist or failed to load.
    """
    document = VectorstoreDocument.objects.select_related("vectorstore").filter(pk=document_id).first()
    if document is None:
        return None
    try:
        return VectorstoreService(document.vectorstore).load_document(document)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.warning("%s: %s", document, e)
        return None


@app.task(name=f"{TASK_NAME_PREFIX}.delete_vectorstore_document", queue=QUEUE)
def delete_vectorstore_document(document_id: int) -> bool:
    """Remove a document's chunks from its vectorstore, then the document."""
    document = VectorstoreDocument.objects.select_related("vectorstore").filter(pk=document_id).first()
    if document is None:
        return False
    VectorstoreService(document.vectorstore).delete_document(document)
    return True


__all__ = ["delete_vectorstore_document", "load_vectorstore_document"]
