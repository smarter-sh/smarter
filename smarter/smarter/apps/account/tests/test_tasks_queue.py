"""Test smarter.apps.account.tasks.queue, the one place that queues the account app's Celery tasks (#1098)."""

from smarter.apps.account import tasks
from smarter.apps.account.tasks import queue
from smarter.apps.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

PREFIX = "smarter.apps.account.tasks."

QUEUED_TASKS = {
    "apply_repository": f"{PREFIX}apply_repository",
    "create_charge": f"{PREFIX}create_charge",
    "create_data_export": f"{PREFIX}create_data_export",
}
"""The Celery name of each task that queue.py queues: the names that tasks.py gave them, kept in the package."""

BEAT_TASKS = (
    "aggregate_records",
    "check_llm_prices",
    "delete_expired_data_exports",
    "evaluate_budget_constraints",
    "send_slack_invitation_emails",
)
"""The tasks that only Celery Beat sends, by their names, which its schedule names."""


class TestAccountQueue(TestAccountMixin, TestAccountQueuedTasksMixin, QueueConventionTests):
    """Every account task is queued by queue.py, or sent by Celery Beat, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued = frozenset(BEAT_TASKS)

    def test_beat_tasks_keep_their_names(self):
        """Celery Beat's schedule names these tasks, so their names are kept too."""
        # pylint: disable=import-outside-toplevel
        from smarter.workers.celery import app

        for name in BEAT_TASKS:
            with self.subTest(task=name):
                self.assertIn(f"{PREFIX}{name}", app.tasks)

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.account_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.account_tasks[name].delay)
                self.assertIs(task.apply_async, self.account_tasks[name].apply_async)

    def test_create_charge(self):
        """A charge is queued with every value the task records."""
        queue.queue_create_charge("test://charge", "prompt_completion", 10, 5, 15, provider="openai", model="gpt-4o")
        self.assertEqual(
            self.account_calls("create_charge"),
            [
                {
                    "resource_locator": "test://charge",
                    "charge_type": "prompt_completion",
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_tokens": 15,
                    "provider": "openai",
                    "model": "gpt-4o",
                }
            ],
        )
