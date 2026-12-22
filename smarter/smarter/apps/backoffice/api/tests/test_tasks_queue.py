"""Test smarter.apps.backoffice.api.tasks.queue, the one place that queues the app's Celery tasks (#1098)."""

from smarter.apps.backoffice.api import tasks
from smarter.apps.backoffice.api.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.api.tasks import queue
from smarter.apps.backoffice.api.tests.base_classes import (
    TestApiQueuedTasksMixin,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "apply_repository": f"{PREFIX}apply_repository",
}
"""The Celery name of each task that queue.py queues."""


class TestApiQueue(TestAccountMixin, TestApiQueuedTasksMixin, QueueConventionTests):
    """Every API task is queued by queue.py, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued: frozenset[str] = frozenset()

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.api_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.api_tasks[name].delay)
                self.assertIs(task.apply_async, self.api_tasks[name].apply_async)
