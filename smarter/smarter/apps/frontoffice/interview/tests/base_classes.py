"""
Base classes for the interview app's tests.

:class:`TestInterviewQueuedTasksMixin` keeps every interview task from reaching a worker, for a whole test class.
"""

from unittest.mock import MagicMock

from smarter.apps.frontoffice.interview.tasks import queue
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher


class TestInterviewQueuedTasksMixin(SmarterTestBase):
    """
    Keep every interview task from reaching a worker, for a whole test class (ADR-030, rule 10).

    A prompt that starts or changes an Interview run queues its save when the prompt ends. Celery isn't eager in
    tests: unpatched, the task runs in a live worker, which writes rows that refer to the prompt while the test deletes
    it. This mixin patches ``delay`` and ``apply_async`` on every task that
    :mod:`smarter.apps.frontoffice.interview.tasks.queue` holds, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`interview_tasks` holds a stand-in for each
    task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    interview_tasks: dict[str, MagicMock]
    _interview_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._interview_tasks_patcher = QueuedTasksPatcher(queue)
        cls.interview_tasks = cls._interview_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._interview_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self._interview_tasks_patcher.forget()

    def save_interview_sessions(self) -> int:
        """
        Save the Interview runs that the code under test queued, as the worker would.

        :returns: How many saves ran.
        """
        count = self._interview_tasks_patcher.run("save_interview_session")
        return count


__all__ = ["TestInterviewQueuedTasksMixin"]
