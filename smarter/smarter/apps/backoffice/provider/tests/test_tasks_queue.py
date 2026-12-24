"""Test smarter.apps.backoffice.provider.tasks.queue, the one place that queues the provider app's Celery tasks (#1098)."""

from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.provider import tasks
from smarter.apps.backoffice.provider.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.provider.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import TestProviderQueuedTasksMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "save_learned_context_window": f"{PREFIX}save_learned_context_window",
    "verify_provider": f"{PREFIX}verify_provider",
    "verify_provider_model": f"{PREFIX}verify_provider_model",
}
"""The Celery name of each task that queue.py queues: the names that tasks.py gave them, kept in the package."""


def run_on_commit_now():
    """
    Patch the queue module's ``transaction.on_commit`` to run its function at once.

    :returns: The patcher.
    """
    return patch.object(queue.transaction, "on_commit", side_effect=lambda func: func())


class TestProviderQueue(TestProviderQueuedTasksMixin, QueueConventionTests):
    """Every provider task is queued by queue.py, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.provider_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.provider_tasks[name].delay)
                self.assertIs(task.apply_async, self.provider_tasks[name].apply_async)

    def test_verify_provider(self):
        with run_on_commit_now() as on_commit:
            queue.queue_verify_provider(MagicMock(pk=7))
        on_commit.assert_called_once()
        self.provider_tasks["verify_provider"].delay.assert_called_once_with(provider_id=7)

    def test_verify_provider_model(self):
        with run_on_commit_now() as on_commit:
            queue.queue_verify_provider_model(MagicMock(pk=9))
        on_commit.assert_called_once()
        self.provider_tasks["verify_provider_model"].delay.assert_called_once_with(provider_model_id=9)

    def test_save_learned_context_window(self):
        with run_on_commit_now() as on_commit:
            queue.queue_save_learned_context_window(7, "gpt-9", 128000)
        on_commit.assert_called_once()
        self.provider_tasks["save_learned_context_window"].delay.assert_called_once_with(
            provider_id=7, model="gpt-9", context_window=128000
        )
