"""
Base classes for the account app's tests, and for the tests of other apps that charge for what they do.

:class:`TestAccountQueuedTasksMixin` keeps every account task from reaching a worker, for a whole test class.
"""

from unittest.mock import MagicMock

from smarter.apps.core.account.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls


class TestAccountQueuedTasksMixin(SmarterTestBase):
    """
    Keep every account task from reaching a worker, for a whole test class (ADR-030, rule 10).

    It patches ``delay`` and ``apply_async`` on every task that :mod:`smarter.apps.core.account.tasks.queue` holds, e.g.
    ``create_charge``, which a prompt queues, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`account_tasks` holds a stand-in for each
    task, by its function's name, which :meth:`setUp` resets:

    .. code-block:: python

        self.account_tasks["create_charge"].delay.assert_called_once()

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    account_tasks: dict[str, MagicMock]
    _account_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._account_tasks_patcher = QueuedTasksPatcher(queue)
        cls.account_tasks = cls._account_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._account_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_account_tasks()

    def forget_account_tasks(self) -> None:
        """Forget every call recorded so far, e.g. those that a test's own fixture queued, before what it tests."""
        self._account_tasks_patcher.forget()

    def account_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``create_charge``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.account_tasks[name])
        return calls


__all__ = ["TestAccountQueuedTasksMixin"]
