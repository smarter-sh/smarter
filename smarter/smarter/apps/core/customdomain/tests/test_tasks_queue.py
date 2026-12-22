"""Test smarter.apps.core.customdomain.tasks.queue, the one place that queues the customdomain app's Celery tasks (#1098)."""

from unittest.mock import patch

from smarter.apps.core.customdomain import tasks
from smarter.apps.core.customdomain.const import TASK_NAME_PREFIX
from smarter.apps.core.customdomain.tasks import queue
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
    queued_customdomain_tasks,
)
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueueConventionTests

TASK_PREFIX = f"{TASK_NAME_PREFIX}."
"""The start of the Celery name of every customdomain task."""

QUEUED_TASKS = {
    "create_custom_domain_dns_record": (
        f"{TASK_PREFIX}create_custom_domain_dns_record.create_custom_domain_dns_record"
    ),
    "delete_cluster_issuer": f"{TASK_PREFIX}delete_cluster_issuer.delete_cluster_issuer",
    "register_custom_domain": f"{TASK_PREFIX}register_custom_domain.register_custom_domain",
    "verify_custom_domain": f"{TASK_PREFIX}verify_custom_domain.verify_custom_domain",
}
"""The Celery name of each task that the queue module queues, which messages already waiting in Redis use."""


def run_on_commit_now():
    """
    Patch the queue module's ``transaction.on_commit`` to run its function at once, and record that it was called.

    :returns: The patcher, whose mock is the ``on_commit``.
    """
    return patch.object(queue.transaction, "on_commit", side_effect=lambda func: func())


class TestQueue(SmarterTestBase):
    """Each queue_* function queues its task, with its arguments, once the transaction commits."""

    def test_register_custom_domain(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "register_custom_domain") as task:
            queue.queue_register_custom_domain(7, "example.com")
        on_commit.assert_called_once()
        task.apply_async.assert_called_once_with(kwargs={"account_id": 7, "domain_name": "example.com"})

    def test_delete_cluster_issuer(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "delete_cluster_issuer") as task:
            queue.queue_delete_cluster_issuer("example.com")
        on_commit.assert_called_once()
        task.apply_async.assert_called_once_with(kwargs={"domain_name": "example.com"})

    def test_verify_custom_domain(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "verify_custom_domain") as task:
            queue.queue_verify_custom_domain("ZTESTQUEUE", sleep_interval=1800, max_attempts=48)
        on_commit.assert_called_once()
        expected = {
            "hosted_zone_id": "ZTESTQUEUE",
            "sleep_interval": 1800,
            "max_attempts": 48,
            "attempt": 0,
            "task_id": None,
        }
        task.apply_async.assert_called_once_with(kwargs=expected, countdown=0)

    def test_create_custom_domain_dns_record(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "create_custom_domain_dns_record") as task:
            queue.queue_create_custom_domain_dns_record(3, "www", "CNAME", "example.com", 600, attempt=2, countdown=10)
        on_commit.assert_called_once()
        expected = {
            "custom_domain_id": 3,
            "record_name": "www",
            "record_type": "CNAME",
            "record_value": "example.com",
            "record_ttl": 600,
            "attempt": 2,
        }
        task.apply_async.assert_called_once_with(kwargs=expected, countdown=10)

    def test_nothing_is_queued_before_the_commit(self):
        """A transaction that never commits queues nothing."""
        with (
            patch.object(queue.transaction, "on_commit") as on_commit,
            patch.object(queue, "register_custom_domain") as task,
        ):
            queue.queue_register_custom_domain(7, "example.com")
        on_commit.assert_called_once()
        task.apply_async.assert_not_called()


class TestQueueConvention(SmarterTestBase, QueueConventionTests):
    """Every customdomain task is queued by queue.py, and nothing else; the tasks keep their Celery names."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = TASK_PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued: frozenset[str] = frozenset()


class TestQueuedTasksMixinBehavior(TestCustomDomainQueuedTasksMixin):
    """The mixin keeps every task that queue.py queues from a worker, wherever it is queued from."""

    def test_every_queued_task_is_patched(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.customdomain_tasks), set(QUEUED_TASKS))
        for name, task in queued_customdomain_tasks().items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.customdomain_tasks[name].delay)
                self.assertIs(task.apply_async, self.customdomain_tasks[name].apply_async)

    def test_a_queue_function_is_recorded_not_sent(self):
        """A queue_* function's call is recorded, with its arguments, and sent nowhere."""
        queue.queue_register_custom_domain(7, "example.com")
        self.assertEqual(
            self.customdomain_calls("register_custom_domain"),
            [{"account_id": 7, "domain_name": "example.com"}],
        )

    def test_forget_customdomain_tasks(self):
        queue.queue_register_custom_domain(7, "example.com")
        self.forget_customdomain_tasks()
        self.assertEqual(self.customdomain_calls("register_custom_domain"), [])
