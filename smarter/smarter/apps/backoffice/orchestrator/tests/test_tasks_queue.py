"""Test smarter.apps.backoffice.orchestrator.tasks.queue, the one place that queues the orchestrator app's Celery tasks (#1098)."""

from smarter.apps.backoffice.orchestrator import tasks
from smarter.apps.backoffice.orchestrator.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.orchestrator.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import TestOrchestratorQueuedTasksMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "carry_out_plan_step": f"{PREFIX}carry_out_plan_step",
    "continue_orchestration_run": f"{PREFIX}continue_orchestration_run",
    "execute_orchestration_run": f"{PREFIX}execute_orchestration_run",
    "report_orchestration_run": f"{PREFIX}report_orchestration_run",
}
"""The Celery name of each task that queue.py queues, which waiting messages use."""


class TestOrchestratorQueue(TestOrchestratorQueuedTasksMixin, QueueConventionTests):
    """Every orchestrator task is queued by queue.py, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued = frozenset({"fail_lost_orchestration_runs"})

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.orchestrator_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.orchestrator_tasks[name].delay)
