"""
Base classes for the visitor app's tests.

:class:`TestVisitorQueuedTasksMixin` keeps every visitor task from reaching a worker, for a whole test class.
"""

from unittest.mock import MagicMock

from smarter.apps.backoffice.visitor.tasks import queue
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher


class TestVisitorQueuedTasksMixin(SmarterTestBase):
    """
    Keep every visitor task from reaching a worker, for a whole test class (ADR-030, rule 10).

    A vote of a session that names a visitor queues the count of their profile. Celery isn't eager in tests:
    unpatched, it runs in a live worker, which reads rows that the test is deleting. This mixin patches ``delay`` and
    ``apply_async`` on every task that :mod:`smarter.apps.backoffice.visitor.tasks.queue` holds, from ``setUpClass`` to
    ``tearDownClass``, with :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`visitor_tasks`
    holds a stand-in for each task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    visitor_tasks: dict[str, MagicMock]
    _visitor_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._visitor_tasks_patcher = QueuedTasksPatcher(queue)
        cls.visitor_tasks = cls._visitor_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._visitor_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self._visitor_tasks_patcher.forget()


__all__ = ["TestVisitorQueuedTasksMixin"]
