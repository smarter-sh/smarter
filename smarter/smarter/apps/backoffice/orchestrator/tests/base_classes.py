"""
Base classes for the orchestrator app's tests.

:class:`TestOrchestratorQueuedTasksMixin` keeps every orchestrator task from reaching a worker, for a whole test class.
:class:`FakeEmbedder` embeds texts for a ``semantic_router`` without an LLM provider.
"""

from collections.abc import Callable
from typing import Optional
from unittest.mock import MagicMock

from smarter.apps.backoffice.orchestrator import runtime
from smarter.apps.backoffice.orchestrator.tasks import queue
from smarter.apps.backoffice.provider.services.semantic import (
    ProviderEmbedder,
    SemanticError,
)
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls


class FakeEmbedder(ProviderEmbedder):
    """
    A :class:`~smarter.apps.backoffice.provider.services.semantic.ProviderEmbedder` that calls no LLM provider.

    A text's embedding is its topic: ``[1, 0, 0]`` if it starts with ``billing``, ``[0, 1, 0]`` if it starts with
    ``support``, and otherwise ``[0, 0, 1]``. Each text costs 5 tokens.

    :param fail_after: The number of calls after which a call fails, or None.
    """

    # pylint: disable=super-init-not-called
    def __init__(self, fail_after: Optional[int] = None):
        self.provider_name = "openai"
        self.locator = "provider-test-fake-embedder"
        self.prompt_tokens = 0
        self.total_tokens = 0
        self.fail_after = fail_after
        self.calls = 0
        self.texts: list[str] = []

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        """Return each text's topic, and record the texts."""
        if self.fail_after is not None and self.calls >= self.fail_after:
            raise SemanticError("The fake embeddings call failed.")
        self.calls += 1
        self.texts.extend(texts)
        self.prompt_tokens += 5 * len(texts)
        self.total_tokens += 5 * len(texts)
        vectors = []
        for text in texts:
            vector = [0.0, 0.0, 1.0]
            if text.startswith("billing"):
                vector = [1.0, 0.0, 0.0]
            elif text.startswith("support"):
                vector = [0.0, 1.0, 0.0]
            vectors.append(vector)
        return vectors


class TestOrchestratorQueuedTasksMixin(SmarterTestBase):
    """
    Keep every orchestrator task from reaching a worker, for a whole test class (ADR-030, rule 10).

    Starting a run queues ``execute_orchestration_run``. Celery isn't eager in tests: unpatched, it runs in a live
    worker, which calls LLMs, and charges for them. A test that executes a run calls ``execute_run`` itself. This mixin
    patches ``delay`` and ``apply_async`` on every task that
    :mod:`smarter.apps.backoffice.orchestrator.tasks.queue` holds, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`orchestrator_tasks` holds a stand-in for
    each task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    orchestrator_tasks: dict[str, MagicMock]
    _orchestrator_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._orchestrator_tasks_patcher = QueuedTasksPatcher(queue)
        cls.orchestrator_tasks = cls._orchestrator_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._orchestrator_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_orchestrator_tasks()

    def forget_orchestrator_tasks(self) -> None:
        """Forget every call recorded so far."""
        self._orchestrator_tasks_patcher.forget()

    def carry_out_queued_tasks(self) -> None:
        """Carry out what a run queued, as workers do, one task after another, until nothing is left."""
        work: dict[str, Callable[..., None]] = {
            "continue_orchestration_run": runtime.continue_run,
            "carry_out_plan_step": runtime.carry_out_plan_step,
        }
        has_work = True
        while has_work:
            has_work = False
            for name, function in work.items():
                stand_in = self.orchestrator_tasks[name].delay
                calls = list(stand_in.call_args_list)
                stand_in.reset_mock()
                for call in calls:
                    function(*call.args)
                    has_work = True

    def orchestrator_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``execute_orchestration_run``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.orchestrator_tasks[name])
        return calls


__all__ = ["FakeEmbedder", "TestOrchestratorQueuedTasksMixin"]
