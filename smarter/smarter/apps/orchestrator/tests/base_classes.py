"""
Base classes for the orchestrator app's tests.

:class:`TestOrchestratorQueuedTasksMixin` keeps every orchestrator task from reaching a worker, for a whole test class.
"""

from unittest.mock import MagicMock

from smarter.apps.orchestrator.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls


class TestOrchestratorQueuedTasksMixin(SmarterTestBase):
    """
    Keep every orchestrator task from reaching a worker, for a whole test class (ADR-030, rule 10).

    Starting a run queues ``execute_orchestration_run``. Celery isn't eager in tests: unpatched, it runs in a live
    worker, which calls LLMs, and charges for them. A test that executes a run calls ``execute_run`` itself. This mixin
    patches ``delay`` and ``apply_async`` on every task that
    :mod:`smarter.apps.orchestrator.tasks.queue` holds, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`orchestrator_tasks` holds a stand-in for
    each task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    orchestrator_tasks: dict[str, MagicMock]
    _orchestrator_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._orchestrator_tasks_patcher = QueuedTasksPatcher(queue)
        cls.orchestrator_tasks = cls._orchestrator_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._orchestrator_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_orchestrator_tasks()

    def forget_orchestrator_tasks(self) -> None:
        """Forget every call recorded so far."""
        self._orchestrator_tasks_patcher.forget()

    def orchestrator_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``execute_orchestration_run``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.orchestrator_tasks[name])
        return calls


__all__ = ["TestOrchestratorQueuedTasksMixin"]
