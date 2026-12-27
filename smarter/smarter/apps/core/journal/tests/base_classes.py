"""
The base class of tests whose code queues journal entries.

:class:`TestJournalQueuedTasksMixin` replaces the journal's Celery tasks for a whole test class, so that no entry
reaches a real worker.
"""

from unittest.mock import MagicMock

from smarter.apps.core.journal.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls


class TestJournalQueuedTasksMixin(SmarterTestBase):
    """
    Keeps the journal's Celery tasks from reaching a real worker while a test class runs, and records what was queued.

    A test that queues a task sends it to a real worker, which holds real credentials. This mixin replaces the tasks
    that :mod:`smarter.apps.core.journal.tasks.queue` queues, i.e. ``create_journal_entry``, from ``setUpClass()`` to
    ``tearDownClass()`` (ADR-030, rule 10). The tests of the journal use it, and so do those of other apps whose code
    journals its work, such as the Guardrail app.

    A test then checks what was queued:

    .. code-block:: python

        self.journal_tasks["create_journal_entry"].delay.assert_called_once()
        self.journal_calls("create_journal_entry")  # the keyword arguments of each call

    - :attr:`journal_tasks` contains a stand-in for each task, by the name of its function.
      :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher` creates them.
    - :meth:`setUp` discards the calls of earlier tests, and :meth:`forget_journal_tasks` those of a test's own
      preparations.

    Nothing is saved unless the test does it itself. List the mixin last among a test class's bases, directly before
    :class:`~smarter.lib.unittest.base_classes.SmarterTestBase`.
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
        """Discard the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_journal_tasks()

    def forget_journal_tasks(self) -> None:
        """Discard the calls recorded so far, e.g. those of a test's own fixtures, before the code under test runs."""
        self._journal_tasks_patcher.forget()

    def journal_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each call that queued a task, whether with ``delay`` or ``apply_async``.

        :param name: The name of the task's function, e.g. ``create_journal_entry``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.journal_tasks[name])
        return calls


__all__ = ["TestJournalQueuedTasksMixin"]
