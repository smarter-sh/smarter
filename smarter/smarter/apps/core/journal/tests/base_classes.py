"""
Base classes for the Smarter Journal's tests.

:class:`TestJournalQueuedTasksMixin` keeps every journal task from reaching a worker, for a whole test class.
"""

from unittest.mock import MagicMock

from smarter.apps.core.journal.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls


class TestJournalQueuedTasksMixin(SmarterTestBase):
    """
    Keep every journal task from reaching a worker, for a whole test class (ADR-030, rule 10).

    It patches ``delay`` and ``apply_async`` on every task that :mod:`smarter.apps.core.journal.tasks.queue` holds, i.e.
    ``create_journal_entry``, which a journaled response queues, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`journal_tasks` holds a stand-in for each
    task, by its function's name, which :meth:`setUp` resets:

    .. code-block:: python

        self.journal_tasks["create_journal_entry"].delay.assert_called_once()

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    journal_tasks: dict[str, MagicMock]
    _journal_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._journal_tasks_patcher = QueuedTasksPatcher(queue)
        cls.journal_tasks = cls._journal_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._journal_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_journal_tasks()

    def forget_journal_tasks(self) -> None:
        """Forget every call recorded so far, e.g. those that a test's own fixture queued, before what it tests."""
        self._journal_tasks_patcher.forget()

    def journal_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``create_journal_entry``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.journal_tasks[name])
        return calls


__all__ = ["TestJournalQueuedTasksMixin"]
