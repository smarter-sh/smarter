"""
Provide the mixin that keeps the customdomain app's Celery tasks from running during tests.

:class:`TestCustomDomainQueuedTasksMixin` is used by the tests of this app and of any app whose code registers, verifies
or deletes a custom domain, e.g. those of an LLMClient's deployment. :func:`queued_customdomain_tasks` returns the tasks
that it must cover.
"""

from unittest.mock import MagicMock

from celery import Task

from smarter.apps.core.customdomain.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import (
    QueuedTasksPatcher,
    queued_calls,
    queued_tasks_of,
)


def queued_customdomain_tasks() -> dict[str, Task]:
    """
    Return every Celery task that :mod:`smarter.apps.core.customdomain.tasks.queue` queues, by its function's name.

    Only ``queue.py`` may queue a customdomain task (ADR-030, rule 10), so its tasks are all that can be queued.

    :returns: The tasks, e.g. ``{"verify_custom_domain": verify_custom_domain, ...}``.
    """
    tasks = queued_tasks_of(queue)
    return tasks


class TestCustomDomainQueuedTasksMixin(SmarterTestBase):
    """
    Keep every customdomain task from reaching a worker, for a whole test class (ADR-030, rule 10).

    The app's tasks register, verify and clean up domains, and so change real DNS zones and a real cluster. Celery isn't
    eager in tests: a task that the code under test queues goes to a real worker, which holds real credentials. Even
    deleting a test's own CustomDomain queues a task, if the domain has a DNS zone.

    From ``setUpClass`` to ``tearDownClass`` the mixin therefore patches ``delay`` and ``apply_async`` of every task in
    :mod:`smarter.apps.core.customdomain.tasks.queue`, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`, so that a call is recorded and not sent.
    :attr:`customdomain_tasks` maps each task's function name to its mock, which :meth:`setUp` resets before each test.

    :meth:`customdomain_calls` returns the arguments with which a task was queued:

    .. code-block:: python

        self.customdomain_calls("register_custom_domain")  # [{"account_id": 7, "domain_name": "example.com"}]

    To run a task, a test calls its function, which runs in the test's process.

    List the mixin last among a test class's bases, e.g. ``class Test(TestAccountMixin,
    TestCustomDomainQueuedTasksMixin)``, so that it comes just before :class:`SmarterTestBase`. It is then set up before
    any fixture is created, and torn down after every fixture is deleted.
    """

    customdomain_tasks: dict[str, MagicMock]
    _customdomain_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._customdomain_tasks_patcher = QueuedTasksPatcher(queue)
        cls.customdomain_tasks = cls._customdomain_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._customdomain_tasks_patcher.stop()

    def setUp(self):
        """Discard the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_customdomain_tasks()

    def forget_customdomain_tasks(self) -> None:
        """Discard every recorded call, e.g. those that a test's own fixture queued before the code under test runs."""
        self._customdomain_tasks_patcher.forget()

    def customdomain_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each call that queued a task, whether with ``delay`` or ``apply_async``.

        :param name: The name of the task's function, e.g. ``verify_custom_domain``.
        :returns: The arguments of each call, in order, e.g. ``[{"hosted_zone_id": "Z1", ...}]``.
        """
        calls = queued_calls(self.customdomain_tasks[name])
        return calls


__all__ = ["TestCustomDomainQueuedTasksMixin", "queued_customdomain_tasks"]
