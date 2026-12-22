"""Test smarter.apps.backoffice.visitor.tasks.queue, the one place that queues the visitor app's Celery tasks (#1098)."""

from unittest.mock import patch

from smarter.apps.backoffice.visitor import tasks
from smarter.apps.backoffice.visitor.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.visitor.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import TestVisitorQueuedTasksMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "count_visitor_profile": f"{PREFIX}count_visitor_profile",
}
"""The Celery name of each task that queue.py queues."""


def run_on_commit_now():
    """
    Patch the queue module's ``transaction.on_commit`` to run its function at once.

    :returns: The patcher.
    """
    return patch.object(queue.transaction, "on_commit", side_effect=lambda func: func())


class TestVisitorQueue(TestVisitorQueuedTasksMixin, QueueConventionTests):
    """Every visitor task is queued by queue.py, or sent by Celery Beat, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    # Celery Beat sends it, by its name.
    not_queued = frozenset({"purge_visitor_profiles"})

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.visitor_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.visitor_tasks[name].delay)
                self.assertIs(task.apply_async, self.visitor_tasks[name].apply_async)

    def test_count_visitor_profile(self):
        with run_on_commit_now():
            queue.queue_count_visitor_profile(5)
        self.visitor_tasks["count_visitor_profile"].delay.assert_called_once_with(5)

    def test_a_vote_without_a_visitor_counts_no_profile(self):
        with run_on_commit_now() as on_commit:
            queue.queue_count_visitor_profile(None)
        on_commit.assert_not_called()
        self.visitor_tasks["count_visitor_profile"].delay.assert_not_called()
