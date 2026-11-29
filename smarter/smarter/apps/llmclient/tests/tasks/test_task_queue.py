"""Test smarter.apps.llmclient.tasks.queue, the one place that queues the llmclient app's Celery tasks (#1098)."""

from typing import Optional
from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

from smarter.apps.llmclient import tasks
from smarter.apps.llmclient.tasks import queue
from smarter.apps.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
    queued_llmclient_tasks,
)
from smarter.common.conf import smarter_settings
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueueConventionTests

TASK_PREFIX = "smarter.apps.llmclient.tasks."
"""The start of the Celery name of every llmclient task."""

QUEUED_TASKS = {
    "continue_default_api_deployment": (
        "smarter.apps.llmclient.tasks.deploy_default_api.continue_default_api_deployment"
    ),
    "create_custom_domain_dns_record": (
        "smarter.apps.llmclient.tasks.create_custom_domain_dns_record.create_custom_domain_dns_record"
    ),
    "create_llmclient_request": "smarter.apps.llmclient.tasks.create_llmclient_request.create_llmclient_request",
    "delete_default_api": "smarter.apps.llmclient.tasks.delete_default_api.delete_default_api",
    "deploy_custom_api": "smarter.apps.llmclient.tasks.deploy_custom_api.deploy_custom_api",
    "deploy_default_api": "smarter.apps.llmclient.tasks.deploy_default_api.deploy_default_api",
    "destroy_domain_A_record": "smarter.apps.llmclient.tasks.destroy_domain_a_record.destroy_domain_A_record",
    "register_custom_domain": "smarter.apps.llmclient.tasks.register_custom_domain.register_custom_domain",
    "undeploy_default_api": "smarter.apps.llmclient.tasks.undeploy_default_api.undeploy_default_api",
    "verify_custom_domain": "smarter.apps.llmclient.tasks.verify_custom_domain.verify_custom_domain",
    "verify_domain": "smarter.apps.llmclient.tasks.verify_domain.verify_domain",
}
"""The Celery name of each task that the queue module queues, which messages already waiting in Redis use."""


def run_on_commit_now():
    """
    Patch the queue module's ``transaction.on_commit`` to run its function at once, and record that it was called.

    :returns: The patcher, whose mock is the ``on_commit``.
    """
    return patch.object(queue.transaction, "on_commit", side_effect=lambda func: func())


class TestQueue(SmarterTestBase):
    """Each queue_* function queues its task, with the arguments read now, once the transaction commits."""

    def llmclient(self) -> MagicMock:
        """
        Return a stand-in LLMClient, which is all the queue functions read.

        :returns: The mock.
        """
        llmclient = MagicMock()
        llmclient.pk = 42
        llmclient.name = "example"
        llmclient.default_host = urlparse("http://example.3141-5926-5359.api.localhost:9357/").netloc
        llmclient.user_profile.account.account_number = "3141-5926-5359"
        return llmclient

    def test_deploy_default_api(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "deploy_default_api") as task:
            queue.queue_deploy_default_api(self.llmclient())
        on_commit.assert_called_once()
        task.delay.assert_called_once_with(llmclient_id=42)

    def test_undeploy_default_api(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "undeploy_default_api") as task:
            queue.queue_undeploy_default_api(self.llmclient())
        on_commit.assert_called_once()
        task.delay.assert_called_once_with(llmclient_id=42)

    def test_delete_default_api_reads_the_account_now(self):
        """The account number and the default api's url are read before the LLMClient, and its account, are gone."""
        llmclient = self.llmclient()
        with (
            patch.object(queue.transaction, "on_commit") as on_commit,
            patch.object(queue, "delete_default_api") as task,
        ):
            queue.queue_delete_default_api(llmclient)
            # the account is deleted with the llmclient: the queued function must not read it again.
            llmclient.user_profile.account.account_number = "gone"
            queued = on_commit.call_args.args[0]
            # inside the patch: outside it, the queued function would send the real task to a worker.
            queued()
        api_url = SmarterValidator.urlify(llmclient.default_host, environment=smarter_settings.environment)
        task.delay.assert_called_once_with(name="example", account_number="3141-5926-5359", api_url=api_url)

    def test_deploy_custom_api(self):
        """A deployed LLMClient with a verified custom domain, which gives it a custom host, is served on it."""
        llmclient = self.llmclient()
        llmclient.deployed = True
        llmclient.custom_host = "example.example.com"
        with run_on_commit_now() as on_commit, patch.object(queue, "deploy_custom_api") as task:
            queued = queue.queue_deploy_custom_api(llmclient)
        self.assertTrue(queued)
        on_commit.assert_called_once()
        task.delay.assert_called_once_with(llmclient_id=42)

    def test_deploy_custom_api_needs_a_deployed_llmclient_with_a_verified_domain(self):
        """An LLMClient that isn't deployed, or has no verified custom domain, is not served on a custom host."""
        undeployed = self.llmclient()
        undeployed.deployed = False
        undeployed.custom_host = "example.example.com"
        unverified = self.llmclient()
        unverified.deployed = True
        unverified.custom_host = None
        for llmclient in (undeployed, unverified):
            with (
                run_on_commit_now() as on_commit,
                patch.object(queue, "deploy_custom_api") as task,
                patch.object(queue, "logger") as logger,
            ):
                queued = queue.queue_deploy_custom_api(llmclient)
            self.assertFalse(queued)
            on_commit.assert_not_called()
            task.delay.assert_not_called()
            logger.debug.assert_called_once()

    def test_register_custom_domain(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "register_custom_domain") as task:
            queue.queue_register_custom_domain(7, "example.com")
        on_commit.assert_called_once()
        task.apply_async.assert_called_once_with(
            kwargs={"account_id": 7, "domain_name": "example.com", "attempt": 1}, countdown=0
        )

    def test_register_custom_domain_again_later(self):
        """The task tries again later through the same function, with the next attempt and a countdown."""
        with run_on_commit_now(), patch.object(queue, "register_custom_domain") as task:
            queue.queue_register_custom_domain(7, "example.com", attempt=2, countdown=60)
        task.apply_async.assert_called_once_with(
            kwargs={"account_id": 7, "domain_name": "example.com", "attempt": 2}, countdown=60
        )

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

    def test_continue_default_api_deployment(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "continue_default_api_deployment") as task:
            queue.queue_continue_default_api_deployment(42, True, "task-1", "certificate", countdown=30, attempt=2)
        on_commit.assert_called_once()
        expected = {
            "llmclient_id": 42,
            "with_domain_verification": True,
            "task_id": "task-1",
            "stage": "certificate",
            "attempt": 2,
        }
        task.apply_async.assert_called_once_with(kwargs=expected, countdown=30)

    def test_create_custom_domain_dns_record(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "create_custom_domain_dns_record") as task:
            queue.queue_create_custom_domain_dns_record(3, "www", "CNAME", "example.com", 600, attempt=2, countdown=10)
        on_commit.assert_called_once()
        expected = {
            "llmclient_custom_domain_id": 3,
            "record_name": "www",
            "record_type": "CNAME",
            "record_value": "example.com",
            "record_ttl": 600,
            "attempt": 2,
        }
        task.apply_async.assert_called_once_with(kwargs=expected, countdown=10)

    def test_verify_domain(self):
        with run_on_commit_now() as on_commit, patch.object(queue, "verify_domain") as task:
            queue.queue_verify_domain("example.com", "A", 42, True, "ZTESTQUEUE", "task-1", attempt=3, countdown=20)
        on_commit.assert_called_once()
        expected = {
            "domain_name": "example.com",
            "record_type": "A",
            "llmclient_id": 42,
            "activate_llmclient": True,
            "hosted_zone_id": "ZTESTQUEUE",
            "task_id": "task-1",
            "attempt": 3,
        }
        task.apply_async.assert_called_once_with(kwargs=expected, countdown=20)

    def test_llmclient_request(self):
        data = {"messages": [{"role": "user", "content": "hello"}]}
        with run_on_commit_now() as on_commit, patch.object(queue, "create_llmclient_request") as task:
            queued = queue.queue_llmclient_request(self.llmclient(), data)
        self.assertTrue(queued)
        on_commit.assert_called_once()
        task.delay.assert_called_once_with(42, data)

    def test_llmclient_request_without_a_body_is_not_recorded(self):
        """A call without a body, e.g. a GET that the view answers with a 405, has nothing to record."""
        empty_bodies: tuple[Optional[SmarterDictType], ...] = (None, {})
        for data in empty_bodies:
            with (
                run_on_commit_now() as on_commit,
                patch.object(queue, "create_llmclient_request") as task,
                patch.object(queue, "logger") as logger,
            ):
                queued = queue.queue_llmclient_request(self.llmclient(), data)
            self.assertFalse(queued)
            on_commit.assert_not_called()
            task.delay.assert_not_called()
            logger.debug.assert_called_once()

    def test_destroy_domain_a_record(self):
        """The A record is destroyed in the environment's api domain."""
        with run_on_commit_now() as on_commit, patch.object(queue, "destroy_domain_A_record") as task:
            queue.queue_destroy_domain_A_record("llama.3141-5926-5359.api.example.com")
        on_commit.assert_called_once()
        task.delay.assert_called_once_with(
            hostname="llama.3141-5926-5359.api.example.com",
            api_host_domain=smarter_settings.environment_api_domain,
        )

    def test_nothing_is_queued_before_the_commit(self):
        """A transaction that never commits queues nothing."""
        with (
            patch.object(queue.transaction, "on_commit") as on_commit,
            patch.object(queue, "deploy_default_api") as task,
        ):
            queue.queue_deploy_default_api(self.llmclient())
        on_commit.assert_called_once()
        task.delay.assert_not_called()


class TestQueueConvention(SmarterTestBase, QueueConventionTests):
    """Every llmclient task is queued by queue.py, and nothing else; the tasks keep their Celery names."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = TASK_PREFIX
    queued_task_names = QUEUED_TASKS
    # Celery Beat sends it, by its name.
    not_queued = frozenset({"delete_orphan_dns_records"})


class TestQueuedTasksMixinBehavior(TestLLMClientQueuedTasksMixin):
    """The mixin keeps every task that queue.py queues from a worker, wherever it is queued from."""

    def test_every_queued_task_is_patched(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.llmclient_tasks), set(QUEUED_TASKS))
        for name, task in queued_llmclient_tasks().items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.llmclient_tasks[name].delay)
                self.assertIs(task.apply_async, self.llmclient_tasks[name].apply_async)

    def test_a_queue_function_is_recorded_not_sent(self):
        """A queue_* function's call is recorded, with its arguments, and sent nowhere."""
        queue.queue_register_custom_domain(7, "example.com")
        self.assertEqual(
            self.llmclient_calls("register_custom_domain"),
            [{"account_id": 7, "domain_name": "example.com", "attempt": 1}],
        )

    def test_forget_llmclient_tasks(self):
        queue.queue_destroy_domain_A_record("llama.example.com")
        self.forget_llmclient_tasks()
        self.assertEqual(self.llmclient_calls("destroy_domain_A_record"), [])
