"""Test smarter.apps.backoffice.storage.tasks: the one place that queues the storage app's tasks."""

from smarter.apps.backoffice.storage import tasks
from smarter.apps.backoffice.storage.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.storage.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests

from .base_classes import TestStorageQueuedTasksMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED = (
    "backup_database",
    "delete_storage_data",
    "email_database_backup",
    "measure_storage",
    "provision_database",
    "record_storage_use",
    "remove_database",
    "remove_files",
    "run_database_scripts",
)


class TestStorageQueue(QueueConventionTests, TestStorageQueuedTasksMixin):
    """Every storage task is queued by queue.py, or sent by Celery Beat, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = {name: f"{PREFIX}{name}" for name in QUEUED}
    not_queued = frozenset({"backup_databases", "check_storage_lifecycles"})

    def test_the_mixin_patches_every_queued_task(self):
        self.assertEqual(set(self.storage_tasks), set(QUEUED))
