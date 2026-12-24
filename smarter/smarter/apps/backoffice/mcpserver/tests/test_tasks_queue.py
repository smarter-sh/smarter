"""Test smarter.apps.backoffice.mcpserver.tasks.queue, the one place that queues the mcpserver app's Celery tasks (#1098)."""

from smarter.apps.backoffice.mcpserver import tasks
from smarter.apps.backoffice.mcpserver.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.mcpserver.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import MCPServerTestBase

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "index_blog": f"{PREFIX}index_blog",
    "index_repositories": f"{PREFIX}index_repositories",
    "index_repository": f"{PREFIX}index_repository",
}
"""The Celery name of each task that queue.py queues: the names that tasks.py gave them, kept in the package."""


class TestMCPServerQueue(MCPServerTestBase, QueueConventionTests):
    """Every mcpserver task is queued by queue.py, and nothing else; Celery Beat also sends index_repositories."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.mcpserver_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.mcpserver_tasks[name].delay)

    def test_queue_indexing_returns_whether_it_queued(self):
        """The first request queues the repository; the next, within the interval, doesn't."""
        self.assertTrue(queue.queue_indexing(self.unindexed_repository))
        self.assertFalse(queue.queue_indexing(self.unindexed_repository))
        self.mock_index_task.delay.assert_called_once_with(self.unindexed_repository.name, force=False)
