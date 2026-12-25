"""Test :mod:`smarter.apps.backoffice.orchestrator.tasks.report`: how a conversation hears of the run that it started."""

from unittest.mock import patch

from smarter.apps.backoffice.orchestrator.const import REPORT_SOURCE
from smarter.apps.backoffice.orchestrator.models import OrchestrationRun, Orchestrator
from smarter.apps.backoffice.orchestrator.models.orchestration_run import (
    OrchestrationRunStatus,
)
from smarter.apps.backoffice.orchestrator.runtime import finish
from smarter.apps.backoffice.orchestrator.supervisor import ask_person
from smarter.apps.backoffice.orchestrator.tasks import report
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.turns import answering
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient import prompting
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .base_classes import TestOrchestratorQueuedTasksMixin

STATUS = OrchestrationRunStatus
TASK = "report_orchestration_run"


class TestReport(TestAccountMixin, TestAccountQueuedTasksMixin, TestOrchestratorQueuedTasksMixin):
    """A run that a conversation started."""

    llmclient: LLMClient
    orchestrator: Orchestrator

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        name = f"test_report_{cls.hash_suffix}"
        cls.llmclient = LLMClient.objects.create(name=name, user_profile=cls.user_profile, deployed=False)
        cls.orchestrator = Orchestrator.objects.create(name=name, user_profile=cls.user_profile)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.orchestrator.delete()
            cls.llmclient.delete()
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.session = prompting.new_session(self.llmclient, "https://example.com/", "test")
        self.addCleanup(Prompt.objects.filter(pk=self.session.pk).delete)
        self.orchestration_run = self.new_run()
        patcher = patch.object(prompting, "send_message")
        self.send = patcher.start()
        self.addCleanup(patcher.stop)

    def new_run(self) -> OrchestrationRun:
        """Return a run that the conversation started, and that a worker has begun."""
        return OrchestrationRun.objects.create(
            orchestrator=self.orchestrator,
            objective="Build it.",
            started_by=self.non_admin_user_profile,
            prompt=self.session,
            status=STATUS.RUNNING,
        )

    def last_arguments(self) -> list:
        """Return the arguments of the last report that was queued."""
        call = self.orchestrator_tasks[TASK].apply_async.call_args
        return list(call.kwargs["args"])

    def test_the_end_of_a_run(self):
        """The LLMClient reports it once no other prompt runs, as Smarter's message, at the person's expense."""
        finish(self.orchestration_run, STATUS.SUCCEEDED, result="Three files.")
        first = self.last_arguments()
        self.assertEqual(first, [self.orchestration_run.pk, STATUS.SUCCEEDED, 1])
        with answering(self.session.pk):
            self.assertFalse(report.report_orchestration_run(*first))
        self.send.assert_not_called()
        second = self.last_arguments()
        self.assertEqual(second[2], 2)
        self.assertGreater(self.orchestrator_tasks[TASK].apply_async.call_args.kwargs["countdown"], 0)

        self.assertTrue(report.report_orchestration_run(*second))
        session, message = self.send.call_args.args
        self.assertEqual(session, self.session)
        self.assertTrue(message.startswith(report.NOT_THE_PERSON))
        self.assertIn("Its result: Three files.", message)
        self.assertEqual(self.send.call_args.kwargs["prompting_user_profile"], self.non_admin_user_profile)
        self.assertEqual(self.send.call_args.kwargs["source"], REPORT_SOURCE)

        self.send.side_effect = prompting.SmarterLLMClientPromptError("no")
        self.assertFalse(report.report_orchestration_run(*first))

    def test_a_question(self):
        ask_person(self.orchestration_run.pk, "Which price?")
        self.assertTrue(report.report_orchestration_run(*self.last_arguments()))
        self.assertIn("Which price?", self.send.call_args.args[1])

    def test_a_failure(self):
        """The message says why the run ended."""
        self.orchestration_run.status = STATUS.FAILED
        self.orchestration_run.error_message = "The provider refused."
        message = report.report_message(self.orchestration_run)
        self.assertIn("It gave no result.", message)
        self.assertIn("Why it ended: The provider refused.", message)

    def test_what_is_not_reported(self):
        """A run that has gone on, one whose person is gone, one that a later run replaced, and one whose conversation is gone."""
        run_id = self.orchestration_run.pk
        self.assertFalse(report.report_orchestration_run(run_id, STATUS.WAITING))
        runs = OrchestrationRun.objects.filter(pk=run_id)
        runs.update(started_by=None)
        self.assertFalse(report.report_orchestration_run(run_id, STATUS.RUNNING))
        runs.update(started_by=self.non_admin_user_profile)
        self.new_run()
        self.assertFalse(report.report_orchestration_run(run_id, STATUS.RUNNING))
        self.session.delete()
        self.assertFalse(report.report_orchestration_run(run_id, STATUS.RUNNING))
        self.send.assert_not_called()
