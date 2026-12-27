"""
Provide a mixin that replaces the account app's Celery tasks, to its tests and to those of every app that charges.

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

    Tests of prompts, charges and data exports use it, because these queue tasks that a worker of the test stack would
    otherwise run. From ``setUpClass`` to ``tearDownClass`` it patches ``delay`` and ``apply_async`` of every task in
    :mod:`smarter.apps.core.account.tasks.queue`, e.g. ``create_charge``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`account_tasks` maps each task's function name
    to its mock, which :meth:`setUp` resets before each test:

    .. code-block:: python

        self.account_tasks["create_charge"].delay.assert_called_once()

    :meth:`account_calls` returns the arguments with which a task was queued. List the mixin last among a test class's
    bases, so that it comes just before :class:`SmarterTestBase`.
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
        """Discard the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_account_tasks()

    def forget_account_tasks(self) -> None:
        """Discard every recorded call, e.g. those that a test's own fixture queued before the code under test runs."""
        self._account_tasks_patcher.forget()

    def account_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each call that queued a task, whether with ``delay`` or ``apply_async``.

        :param name: The name of the task's function, e.g. ``create_charge``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.account_tasks[name])
        return calls


__all__ = ["TestAccountQueuedTasksMixin"]
