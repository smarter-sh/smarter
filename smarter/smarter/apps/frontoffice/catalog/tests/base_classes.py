"""Base classes of the catalog app's tests."""

from unittest.mock import MagicMock

from smarter.apps.frontoffice.catalog.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls


class TestCatalogQueuedTasksMixin(SmarterTestBase):
    """
    Keep every catalog task from reaching a worker, for a whole test class (ADR-030, rule 10).

    Applying a Catalog with a source queues ``load_catalog_task``. Celery isn't eager in tests: unpatched, it runs in a
    live worker, which reads the source while the test deletes the Catalog. This mixin patches ``delay`` and
    ``apply_async`` on every task that :mod:`smarter.apps.frontoffice.catalog.tasks.queue` holds, from ``setUpClass``
    to ``tearDownClass``, with :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`catalog_tasks`
    holds a stand-in for each task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    catalog_tasks: dict[str, MagicMock]
    _catalog_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._catalog_tasks_patcher = QueuedTasksPatcher(queue)
        cls.catalog_tasks = cls._catalog_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._catalog_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_catalog_tasks()

    def forget_catalog_tasks(self) -> None:
        """Forget every call recorded so far."""
        self._catalog_tasks_patcher.forget()

    def catalog_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``load_catalog_task``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.catalog_tasks[name])
        return calls
