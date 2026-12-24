"""
Base classes for the prompt app's tests.

:class:`TestPromptQueuedTasksMixin` keeps every prompt task from reaching a worker, for a whole test class.
"""

from unittest.mock import MagicMock

from smarter.apps.backoffice.prompt.tasks import queue
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls


class TestPromptQueuedTasksMixin(SmarterTestBase):
    """
    Keep every prompt task from reaching a worker, for a whole test class (ADR-030, rule 10).

    Each message of a prompt's thread, and its tool calls and plugin uses, are recorded by tasks.
    Celery isn't eager in tests: unpatched, they run in a live worker, which writes rows that refer to the prompt while
    the test deletes it. This mixin patches ``delay`` and ``apply_async`` on every task that
    :mod:`smarter.apps.backoffice.prompt.tasks.queue` holds, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`prompt_tasks` holds a stand-in for
    each task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    prompt_tasks: dict[str, MagicMock]
    _prompt_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._prompt_tasks_patcher = QueuedTasksPatcher(queue)
        cls.prompt_tasks = cls._prompt_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._prompt_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_prompt_tasks()

    def forget_prompt_tasks(self) -> None:
        """Forget every call recorded so far."""
        self._prompt_tasks_patcher.forget()

    def prompt_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``create_prompt_tool_call_history``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.prompt_tasks[name])
        return calls

    def save_content_choices(self) -> int:
        """
        Save the questions and answers that the code under test queued, as the worker would.

        A test that reads the :class:`~smarter.apps.backoffice.prompt.models.ContentChoice` rows of a prompt calls it
        first: the harness queues them (see :mod:`smarter.apps.backoffice.prompt.tasks.content_choices`).

        :returns: How many rows the tasks saved.
        """
        count = self._prompt_tasks_patcher.run("save_content_choice", "save_content_choice_answer")
        return count


__all__ = ["TestPromptQueuedTasksMixin"]
