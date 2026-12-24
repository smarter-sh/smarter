"""Test smarter.apps.backoffice.mcpclient.tasks.queue, the one place that queues the mcpclient app's Celery tasks (#1098)."""

from unittest.mock import patch

from smarter.apps.backoffice.mcpclient import tasks
from smarter.apps.backoffice.mcpclient.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.mcpclient.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import MCPClientTestBase

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {"refresh_mcpclient": f"{PREFIX}refresh_mcpclient"}
"""The Celery name of each task that queue.py queues, which waiting messages use."""


class TestMCPClientQueue(MCPClientTestBase, QueueConventionTests):
    """Every mcpclient task is queued by queue.py, or sent by Celery Beat, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    # Celery Beat sends it, by its name.
    not_queued = frozenset({"refresh_mcpclients"})

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.mcpclient_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.mcpclient_tasks[name].delay)

    def test_beat_task_keeps_its_name(self):
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.mcpclient.tasks.refresh import refresh_mcpclients

        self.assertEqual(refresh_mcpclients.name, f"{PREFIX}refresh_mcpclients")

    def test_only_an_active_mcpclient_with_an_endpoint_is_refreshed(self):
        """An inactive MCPClient, or one without an endpoint, has nothing to connect to: nothing is queued, and why is logged."""
        inactive = self.new_mcpclient("test_mcpclient_queue_inactive", is_active=False)
        no_endpoint = self.new_mcpclient("test_mcpclient_queue_no_endpoint")
        no_endpoint.endpoint_url = ""
        self.forget_mcpclient_tasks()
        for mcpclient in (inactive, no_endpoint):
            with self.subTest(mcpclient=mcpclient.name), patch.object(queue, "logger") as logger:
                self.assertFalse(queue.queue_refresh_mcpclient(mcpclient))
                logger.debug.assert_called_once()
        self.mcpclient_tasks["refresh_mcpclient"].delay.assert_not_called()

    def test_an_active_mcpclient_is_refreshed(self):
        mcpclient = self.new_mcpclient("test_mcpclient_queue_active")
        self.forget_mcpclient_tasks()
        self.assertTrue(queue.queue_refresh_mcpclient(mcpclient))
        self.mcpclient_tasks["refresh_mcpclient"].delay.assert_called_once_with(mcpclient.pk)
