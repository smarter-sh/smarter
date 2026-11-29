"""
Base classes for the provider app's tests.

:class:`TestProviderQueuedTasksMixin` keeps every provider task from reaching a worker, for a whole test class.
"""

from unittest.mock import MagicMock

from smarter.apps.provider.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls


class TestProviderQueuedTasksMixin(SmarterTestBase):
    """
    Keep every provider task from reaching a worker, for a whole test class (ADR-030, rule 10).

    Creating a ProviderModel queues ``verify_provider_model``, and :meth:`Provider.verify` queues ``verify_provider``.
    Celery isn't eager in tests: unpatched, they run in a live worker, which writes verifications while the test
    deletes what it created. This mixin patches ``delay`` and ``apply_async`` on every task that
    :mod:`smarter.apps.provider.tasks.queue` holds, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`provider_tasks` holds a stand-in for
    each task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    provider_tasks: dict[str, MagicMock]
    _provider_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._provider_tasks_patcher = QueuedTasksPatcher(queue)
        cls.provider_tasks = cls._provider_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._provider_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_provider_tasks()

    def forget_provider_tasks(self) -> None:
        """Forget every call recorded so far."""
        self._provider_tasks_patcher.forget()

    def provider_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``verify_provider``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.provider_tasks[name])
        return calls


__all__ = ["TestProviderQueuedTasksMixin"]
