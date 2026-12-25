"""Test :mod:`smarter.apps.backoffice.orchestrator.receivers`, the receivers of the orchestrator app's signals."""

import logging
from unittest.mock import MagicMock

from smarter.apps.backoffice.orchestrator import receivers
from smarter.apps.backoffice.orchestrator.models import OrchestrationStep
from smarter.apps.backoffice.orchestrator.signals import (
    orchestration_run_finished,
    orchestration_run_queued,
    orchestration_run_started,
    orchestration_run_waiting,
    orchestration_step_failed,
    orchestration_step_started,
    orchestration_step_succeeded,
    orchestrator_called,
)
from smarter.lib.unittest.log_capture import WrappedLoggerCapture
from smarter.lib.unittest.receivers import ReceiversTestMixin

from .base_classes import TestOrchestratorQueuedTasksMixin


class TestOrchestratorReceiversArguments(ReceiversTestMixin, TestOrchestratorQueuedTasksMixin):
    """Call each receiver of the orchestrator app with mock arguments."""

    receivers_module = receivers


class TestOrchestratorReceivers(TestOrchestratorQueuedTasksMixin):
    """Test that each signal of a run's lifecycle is logged once, at its level, without the run's objective."""

    def setUp(self):
        super().setUp()
        self.capture = WrappedLoggerCapture(self, receivers.logger)
        self.orchestrator = MagicMock(pk=7, strategy="sequential", __str__=lambda self: "board-pack")
        self.orchestration_run = MagicMock(
            pk=42,
            orchestrator=self.orchestrator,
            orchestrator_id=7,
            prompt_id=None,
            objective="a private objective",
            status="succeeded",
            iteration_count=3,
        )

    def step(self, status: str) -> MagicMock:
        """A recorded step of the run, whose harness's LLMClient is ``writer``."""
        step = MagicMock(sequence=2, status=status, error_message="the provider said something")
        step.harness.llmclient.name = "writer"
        return step

    def test_called(self):
        orchestrator_called.send(sender=self.__class__, orchestrator=self.orchestrator, request=None, data={})
        self.assertIn("called board-pack (id 7)", self.capture.text(logging.DEBUG))

    def test_queued_and_started(self):
        orchestration_run_queued.send(sender=self.__class__, run=self.orchestration_run)
        orchestration_run_started.send(sender=self.__class__, run=self.orchestration_run)
        info = self.capture.text(logging.INFO)
        self.assertIn("queued run 42 of orchestrator 7", info)
        self.assertIn("started run 42 of orchestrator 7, strategy sequential", info)
        self.assertNotIn("a private objective", self.capture.text())

    def test_a_steps_start_and_success(self):
        step = self.step(OrchestrationStep.StepStatus.RUNNING)
        orchestration_step_started.send(sender=self.__class__, run=self.orchestration_run, step=step)
        orchestration_step_succeeded.send(sender=self.__class__, run=self.orchestration_run, step=step)
        info = self.capture.text(logging.INFO)
        self.assertIn("step 2 of run 42 started, llmclient writer", info)
        self.assertIn("step 2 of run 42 succeeded, llmclient writer", info)

    def test_step_failed_is_a_warning_without_its_error(self):
        step = self.step(OrchestrationStep.StepStatus.FAILED)
        orchestration_step_failed.send(sender=self.__class__, run=self.orchestration_run, step=step)
        self.assertIn("step 2 of run 42 failed, llmclient writer", self.capture.text(logging.WARNING))
        self.assertNotIn("the provider said something", self.capture.text())

    def test_finished(self):
        orchestration_run_finished.send(sender=self.__class__, run=self.orchestration_run)
        self.assertIn("run 42 succeeded after 3 steps", self.capture.text(logging.INFO))
        self.assertEqual(self.orchestrator_calls("report_orchestration_run"), [])

    def test_a_conversations_run_is_reported(self):
        """The person hears of it in their chat when it asks something or ends, but not when they cancelled it."""
        self.orchestration_run.prompt_id = 5
        for signal, status, expected in (
            (orchestration_run_waiting, "waiting", 1),
            (orchestration_run_finished, "failed", 1),
            (orchestration_run_finished, "cancelled", 0),
        ):
            with self.subTest(status=status):
                self.forget_orchestrator_tasks()
                self.orchestration_run.status = status
                signal.send(sender=self.__class__, run=self.orchestration_run)
                self.assertEqual(len(self.orchestrator_calls("report_orchestration_run")), expected)
