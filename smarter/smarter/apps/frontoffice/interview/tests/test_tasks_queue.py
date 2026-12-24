"""Test smarter.apps.frontoffice.interview.tasks.queue, the one place that queues the interview app's Celery tasks (#1098)."""

from unittest.mock import patch

from smarter.apps.frontoffice.interview import tasks
from smarter.apps.frontoffice.interview.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import TestInterviewQueuedTasksMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "save_interview_session": f"{PREFIX}save_interview_session",
}
"""The Celery name of each task that queue.py queues."""


def run_on_commit_now():
    """
    Patch the queue module's ``transaction.on_commit`` to run its function at once.

    :returns: The patcher.
    """
    return patch.object(queue.transaction, "on_commit", side_effect=lambda func: func())


class TestInterviewQueue(TestInterviewQueuedTasksMixin, QueueConventionTests):
    """Every interview task is queued by queue.py, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued: frozenset[str] = frozenset()

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.interview_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.interview_tasks[name].delay)
                self.assertIs(task.apply_async, self.interview_tasks[name].apply_async)

    def test_interview_session(self):
        """A run is queued by its chat session and its Interview, with its state, never as a model instance."""
        run = InterviewSession(prompt_id=7, interview_id=3, attempt=2, current_step="name")
        with run_on_commit_now() as on_commit:
            queue.queue_save_interview_session(run)
        on_commit.assert_called_once()
        self.interview_tasks["save_interview_session"].delay.assert_called_once_with(7, 3, run.state())
