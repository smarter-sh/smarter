"""Test smarter.apps.backoffice.proxy.tasks.queue, the one place that queues the proxy app's Celery tasks (#1098)."""

from unittest.mock import patch

from smarter.apps.backoffice.proxy import tasks
from smarter.apps.backoffice.proxy.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.proxy.tasks import queue
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import ProxyTestBase

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "deploy_custom_host": f"{PREFIX}deploy_custom_host",
    "delete_custom_host": f"{PREFIX}delete_custom_host",
}
"""The Celery name of each task that queue.py queues."""


def run_on_commit_now():
    """Patch the queue module's ``transaction.on_commit`` to run its function at once."""
    return patch.object(queue.transaction, "on_commit", side_effect=lambda func: func())


class TestQueueConvention(SmarterTestBase, QueueConventionTests):
    """Every proxy task is queued by queue.py, and nothing else; the tasks keep their Celery names."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued = frozenset({"send_month_end_reports"})


class TestQueue(ProxyTestBase):
    """Each queue_* function queues its task, with its arguments, once the transaction commits."""

    def test_the_mixin_patches_every_queued_task(self):
        self.assertEqual(set(self.proxy_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.proxy_tasks[name].delay)

    def test_deploy_custom_host(self):
        proxy = self.proxy("test_queue_proxy", custom_domain=self.custom_domain("llm.queue-test.example.org"))
        self.forget_proxy_tasks()
        with run_on_commit_now() as on_commit:
            self.assertTrue(queue.queue_deploy_custom_host(proxy))
        on_commit.assert_called_once()
        self.assertEqual(self.proxy_calls("deploy_custom_host"), [{"proxy_id": proxy.pk}])

    def test_no_verified_custom_domain(self):
        """A Proxy without a verified custom domain has no custom host to deploy."""
        proxy = self.proxy("test_queue_plain")
        with run_on_commit_now() as on_commit:
            self.assertFalse(queue.queue_deploy_custom_host(proxy))
        on_commit.assert_not_called()

    def test_delete_custom_host(self):
        with run_on_commit_now() as on_commit:
            queue.queue_delete_custom_host("a.llm.example.org", "ZQUEUE")
        on_commit.assert_called_once()
        self.assertEqual(
            self.proxy_calls("delete_custom_host"), [{"hostname": "a.llm.example.org", "zone_id": "ZQUEUE"}]
        )
