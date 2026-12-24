"""
Base classes for the API app's tests.

:class:`TestApiQueuedTasksMixin` keeps every API task from reaching a worker, for a whole test
class.
"""

from unittest.mock import MagicMock

from smarter.apps.backoffice.api.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls


class TestApiQueuedTasksMixin(SmarterTestBase):
    """
    Keep every API task from reaching a worker, for a whole test class (ADR-030, rule 10).

    It patches ``delay`` and ``apply_async`` on every task that :mod:`smarter.apps.backoffice.api.tasks.queue` holds,
    e.g. ``apply_repository``, which the Apply page queues, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`api_tasks` holds a stand-in for each
    task, by its function's name, which :meth:`setUp` resets:

    .. code-block:: python

        self.api_tasks["apply_repository"].delay.assert_called_once()

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    api_tasks: dict[str, MagicMock]
    _api_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._api_tasks_patcher = QueuedTasksPatcher(queue)
        cls.api_tasks = cls._api_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._api_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_api_tasks()

    def forget_api_tasks(self) -> None:
        """Forget every call recorded so far, e.g. those that a test's own fixture queued, before what it tests."""
        self._api_tasks_patcher.forget()

    def platform_admin_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``apply_repository``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.api_tasks[name])
        return calls


__all__ = ["TestApiQueuedTasksMixin"]
