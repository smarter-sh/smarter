"""
Base classes for the llmclient app's tests.

:class:`TestLLMClientQueuedTasksMixin` keeps every llmclient task from reaching a worker, for a whole test class.
"""

from unittest.mock import MagicMock

from celery import Task

from smarter.apps.frontoffice.llmclient.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import (
    QueuedTasksPatcher,
    queued_calls,
    queued_tasks_of,
)


def queued_llmclient_tasks() -> dict[str, Task]:
    """
    Return every Celery task that :mod:`smarter.apps.frontoffice.llmclient.tasks.queue` queues, by its function's name.

    ``queue.py`` is the one place that queues an llmclient task (ADR-030, rule 10), so the tasks it holds are every
    task that anything queues.

    :returns: The tasks, e.g. ``{"deploy_default_api": deploy_default_api, ...}``.
    """
    tasks = queued_tasks_of(queue)
    return tasks


class TestLLMClientQueuedTasksMixin(SmarterTestBase):
    """
    Keep every llmclient task from reaching a worker, for a whole test class (ADR-030, rule 10).

    Celery isn't eager in tests: ``.delay()`` or ``.apply_async()`` sends a task to a real worker, which holds real
    credentials. This mixin patches both, on every task that :mod:`smarter.apps.frontoffice.llmclient.tasks.queue` holds, from
    ``setUpClass`` to ``tearDownClass``, with :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`, so
    whatever the code under test queues, including in a fixture that a class creates or deletes, e.g. an LLMClient
    whose save or deletion queues a task, is recorded rather than sent.

    :attr:`llmclient_tasks` holds a stand-in for each task, by its function's name, whose ``delay`` and
    ``apply_async`` record the calls, and which :meth:`setUp` resets before each test:

    .. code-block:: python

        self.llmclient_tasks["deploy_default_api"].delay.assert_called_once_with(llmclient_id=llmclient.pk)

    A test that wants a task to run calls the task's function, which runs it in the test's process.

    List it last among a test class's bases, e.g. ``class Test(TestAccountMixin, TestLLMClientQueuedTasksMixin)``, so
    that it comes just before :class:`SmarterTestBase`: it is set up before any fixture is created, and torn down
    after every fixture is deleted.
    """

    llmclient_tasks: dict[str, MagicMock]
    _llmclient_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._llmclient_tasks_patcher = QueuedTasksPatcher(queue)
        cls.llmclient_tasks = cls._llmclient_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._llmclient_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_llmclient_tasks()

    def forget_llmclient_tasks(self) -> None:
        """Forget every call recorded so far, e.g. those that a test's own fixture queued, before what it tests."""
        self._llmclient_tasks_patcher.forget()

    def llmclient_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``verify_custom_domain``.
        :returns: The arguments of each call, in order, e.g. ``[{"hosted_zone_id": "Z1", ...}]``.
        """
        calls = queued_calls(self.llmclient_tasks[name])
        return calls


__all__ = ["TestLLMClientQueuedTasksMixin", "queued_llmclient_tasks"]
