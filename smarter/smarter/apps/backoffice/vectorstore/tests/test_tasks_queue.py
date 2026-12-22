"""Test smarter.apps.backoffice.vectorstore.tasks.queue, the one place that queues the vectorstore app's Celery tasks (#1098)."""

from unittest.mock import patch

from smarter.apps.backoffice.vectorstore import tasks
from smarter.apps.backoffice.vectorstore.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.vectorstore.enum import VectorstoreQueuedMessage
from smarter.apps.backoffice.vectorstore.models import (
    VectorstoreDocument,
    VectorstoreDocumentStatus,
    VectorstoreStatus,
)
from smarter.apps.backoffice.vectorstore.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import VectorstoreTestBase

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "delete_vectorstore": f"{PREFIX}delete_vectorstore",
    "delete_vectorstore_document": f"{PREFIX}delete_vectorstore_document",
    "deploy_vectorstore": f"{PREFIX}deploy_vectorstore",
    "load_vectorstore_document": f"{PREFIX}load_vectorstore_document",
    "provision_vectorstore": f"{PREFIX}provision_vectorstore",
    "undeploy_vectorstore": f"{PREFIX}undeploy_vectorstore",
}
"""The Celery name of each task that queue.py queues: the names that tasks.py gave them, kept in the package."""


class TestVectorstoreQueue(VectorstoreTestBase, QueueConventionTests):
    """Every vectorstore task is queued by queue.py, and nothing else; each queue function checks first."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    # Celery Beat sends the first two, by their names; nothing queues snapshot_vectorstore yet.
    not_queued = frozenset({"maintain_vectorstores", "reconcile_vectorstores", "snapshot_vectorstore"})

    def test_beat_tasks_keep_their_names(self):
        """Celery Beat's schedule names these tasks, so their names are kept too."""
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.vectorstore.tasks.vectorstore import (
            maintain_vectorstores,
            reconcile_vectorstores,
        )

        self.assertEqual(reconcile_vectorstores.name, f"{PREFIX}reconcile_vectorstores")
        self.assertEqual(maintain_vectorstores.name, f"{PREFIX}maintain_vectorstores")

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.vectorstore_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.vectorstore_tasks[name].delay)
                self.assertIs(task.apply_async, self.vectorstore_tasks[name].apply_async)

    def test_deploy_check_is_queued_with_its_countdown(self):
        """A deploy's next check is queued with apply_async, after the countdown."""
        queue.queue_deploy_vectorstore_check(7, "deployment-1", 30)
        self.vectorstore_tasks["deploy_vectorstore"].apply_async.assert_called_once_with(
            kwargs={"vectorstore_id": 7, "deployment_id": "deployment-1"}, countdown=30
        )

    def test_a_document_waits_for_a_vectorstore_that_isnt_ready(self):
        """A document's load is queued only while its vectorstore is ready; otherwise it waits, and says why."""
        service = self.service(self.new_vectorstore("test_queue_document_waits"))
        document, _ = service.add_document(name="waits.txt", text="waits " * 50)
        self.forget_vectorstore_tasks()
        self.assertNotEqual(service.vectorstore.status, VectorstoreStatus.READY)
        with patch.object(queue, "logger") as logger:
            queued = queue.queue_load_vectorstore_document(document)
        self.assertFalse(queued)
        self.load_task.assert_not_called()
        logger.debug.assert_called_once()

    def test_documents_load_once_the_vectorstore_is_ready(self):
        """The documents that waited are queued when the deploy ends, ready."""
        service = self.ready_service("test_queue_pending_documents")
        document = VectorstoreDocument.objects.create(
            vectorstore=service.vectorstore,
            name="pending.txt",
            source="text",
            content="pending " * 50,
            sha256="c" * 64,
            status=VectorstoreDocumentStatus.PENDING,
        )
        self.addCleanup(VectorstoreDocument.objects.filter(pk=document.pk).delete)
        self.forget_vectorstore_tasks()
        self.assertEqual(queue.queue_pending_documents(service.vectorstore), 1)
        self.load_task.assert_called_once_with(document.pk)

    def test_a_document_already_deleting_is_queued_again(self):
        """A deletion whose task was lost is queued again, without saving the document again."""
        service = self.ready_service("test_queue_document_deleting")
        document, _ = service.add_document(name="deleting.txt", text="deleting " * 50)
        VectorstoreDocument.objects.filter(pk=document.pk).update(status=VectorstoreDocumentStatus.DELETING)
        document.refresh_from_db()
        updated_at = document.updated_at
        queue.queue_delete_vectorstore_document(document)
        document.refresh_from_db()
        self.assertEqual(document.updated_at, updated_at)
        self.delete_task.assert_called_once_with(document.pk)

    def test_never_deployed_vectorstore_is_deleted_now_and_says_so(self):
        """A vectorstore without a database is deleted at once, with a DEBUG line, and no task."""
        service = self.service(self.new_vectorstore("test_queue_delete_now"))
        with patch.object(queue, "logger") as logger:
            self.assertTrue(queue.queue_delete_vectorstore(service))
        logger.debug.assert_called_once()
        self.delete_vectorstore_task.assert_not_called()

    def test_provision_records_its_message(self):
        service = self.ready_service("test_queue_provision_message")
        queue.queue_provision_vectorstore(service)
        self.assertEqual(service.vectorstore.status_message, VectorstoreQueuedMessage.PROVISION.value)
        self.provision_task.assert_called_once_with(service.vectorstore.pk)
