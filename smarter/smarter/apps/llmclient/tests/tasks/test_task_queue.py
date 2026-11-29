"""Test smarter.apps.llmclient.tasks.queue, the one place that queues the llmclient app's Celery tasks (#1098)."""

import re
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

from smarter.apps.llmclient import tasks
from smarter.apps.llmclient.tasks import queue
from smarter.common.conf import smarter_settings
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.workers.celery import app

LLMCLIENT_APP = Path(queue.__file__).resolve().parent.parent
"""The llmclient app's directory."""

SMARTER_PACKAGE = LLMCLIENT_APP.parent.parent
"""The ``smarter`` package's directory, which holds every app."""

QUEUE_MODULE = LLMCLIENT_APP / "tasks" / "queue.py"
"""The one module that may queue an llmclient task."""

TASK_PREFIX = "smarter.apps.llmclient.tasks."
"""The start of the Celery name of every llmclient task."""

QUEUE_CALL = re.compile(r"\w\.(delay|apply_async)\(")
"""A call that queues a Celery task, e.g. ``task.delay(``, but not the words ``.delay()`` in a docstring."""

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
        with run_on_commit_now() as on_commit, patch.object(queue, "deploy_custom_api") as task:
            queue.queue_deploy_custom_api(self.llmclient())
        on_commit.assert_called_once()
        task.delay.assert_called_once_with(llmclient_id=42)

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
            queue.queue_llmclient_request(self.llmclient(), data)
        on_commit.assert_called_once()
        task.delay.assert_called_once_with(42, data)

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


class TestQueueConvention(SmarterTestBase):
    """Every llmclient task is queued by queue.py, and nothing else; the tasks keep their Celery names."""

    def llmclient_task_names(self) -> list[str]:
        """
        Return the function name of every llmclient task that Celery registered.

        :returns: The names, e.g. ``deploy_default_api``.
        """
        names = []
        for registered_name in app.tasks:
            if registered_name.startswith(TASK_PREFIX):
                function_name = registered_name.rsplit(".", 1)[-1]
                names.append(function_name)
        return sorted(names)

    def python_files(self, directory: Path) -> list[Path]:
        """
        Return the Python modules under a directory, other than queue.py, the tests and the migrations.

        :param directory: The directory.
        :returns: The modules.
        """
        files = []
        for path in sorted(directory.rglob("*.py")):
            if path == QUEUE_MODULE:
                continue
            parts = path.relative_to(directory).parts
            if "tests" in parts or "migrations" in parts:
                continue
            files.append(path)
        return files

    def offenders(self, directory: Path, pattern: re.Pattern) -> list[str]:
        """
        Return each line, under a directory, outside queue.py and the tests, that matches a pattern.

        :param directory: The directory.
        :param pattern: The pattern of a call that queues a task.
        :returns: ``path:line`` of each match.
        """
        found = []
        for path in self.python_files(directory):
            relative = path.relative_to(SMARTER_PACKAGE)
            text = path.read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines(), start=1):
                if pattern.search(line):
                    found.append(f"{relative}:{number}")
        return found

    def test_task_names_are_kept(self):
        """Each queued task keeps the name that messages already waiting in Redis use."""
        for attribute, name in QUEUED_TASKS.items():
            with self.subTest(task=attribute):
                task = getattr(queue, attribute)
                self.assertEqual(task.name, name)

    def test_every_queued_task_has_a_queue_function(self):
        """Each llmclient task that Celery registered is queued by queue.py, except the one that Celery Beat runs."""
        not_queued = {"delete_orphan_dns_records"}
        registered = set(self.llmclient_task_names())
        self.assertEqual(registered - not_queued, set(QUEUED_TASKS))

    def test_nothing_in_the_app_queues_outside_queue_py(self):
        """No module of the app, its tasks included, calls .delay() or .apply_async(), except queue.py."""
        offenders = self.offenders(LLMCLIENT_APP, QUEUE_CALL)
        self.assertEqual(offenders, [], "Queue the task with a function of smarter.apps.llmclient.tasks.queue.")

    def test_no_other_app_queues_an_llmclient_task(self):
        """No module of another app calls .delay() or .apply_async() on an llmclient task."""
        task_names = [re.escape(name) for name in self.llmclient_task_names()]
        self.assertGreaterEqual(len(task_names), 10)
        queue_call = re.compile(r"\b(" + "|".join(task_names) + r")\.(delay|apply_async)\(")
        offenders = self.offenders(SMARTER_PACKAGE, queue_call)
        self.assertEqual(offenders, [], "Queue the task with a function of smarter.apps.llmclient.tasks.queue.")

    def test_the_package_exports_no_task(self):
        """The tasks package exports the queue functions, never a task, so that nothing is tempted to call .delay()."""
        task_names = set(self.llmclient_task_names())
        exported = set(tasks.__all__)
        self.assertEqual(exported & task_names, set())
        for name in queue.__all__:
            with self.subTest(function=name):
                self.assertIn(name, exported)
